"""用内存中的 ROS 与 MQTT 替身验证消息处理，绝不连接设备。"""
import json
from queue import Queue
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, call
import sys

import pytest
from rclpy.node import Node
from arm_planning.planning_ping_node import PlanningPingNode
from arm_sdk import hqyj_mqtt


@pytest.fixture
def ros(monkeypatch):
    import rclpy
    import sensor_msgs.msg

    monkeypatch.setattr(Node, "create_timer", Mock(), raising=False)
    monkeypatch.setattr(Node, "destroy_subscription", Mock(), raising=False)
    monkeypatch.setattr(sensor_msgs.msg, "JointState", object, raising=False)
    monkeypatch.setattr(rclpy.executors, "MultiThreadedExecutor", Mock(), raising=False)
    monkeypatch.setattr(rclpy.qos, "ReliabilityPolicy", Mock(), raising=False)
    for module in ("rclpy.action", "rclpy.callback_groups", "arm_interfaces.action",
                   "arm_interfaces.srv", "geometry_msgs.msg"):
        monkeypatch.setitem(sys.modules, module, Mock())


def test_ping_ignores_busy_and_negative_pong(ros):
    node = PlanningPingNode()
    node.arm_unavailable_pub = Mock()
    node.active_pings["A"] = {"serial_no": "sn", "last_pong_time": 0}
    node.ping_response_callback(Mock(result=lambda: SimpleNamespace(success=False)), "A")
    assert node.active_pings["A"]["last_pong_time"] == 0
    for status in ["BUSY", "5", "OFFLINE", "OFFLINE", "?", "AVAILABLE"]:
        node.arm_status_callback(SimpleNamespace(data=status), "A")
    messages = node.arm_unavailable_pub.publish.call_args_list
    assert [json.loads(c.args[0].data)["action_required"] for c in messages] == [
        "reassign_tasks", "cancel_alert"
    ]


def test_mqtt_reconnect_and_publish_failure(monkeypatch):
    client = Mock()
    monkeypatch.setattr(hqyj_mqtt.mqtt, "Client", Mock(return_value=client))
    sdk = hqyj_mqtt.MQTTClient("test.invalid", 2883, "in", "out")
    client.connect_async.assert_called_once_with("test.invalid", 2883)
    client.on_connect(client, None, {}, 0, None)
    assert sdk.wait_until_connected(0)
    client.on_disconnect(client, None, 1)
    assert not sdk.wait_until_connected(0)
    client.on_connect(client, None, {}, 0)
    assert client.subscribe.call_args_list == [call("in", qos=0), call("in", qos=0)]
    client.publish.return_value.rc = hqyj_mqtt.mqtt.MQTT_ERR_NO_CONN
    with pytest.raises(ConnectionError):
        sdk.send_mqtt("test")
    client.publish.assert_called_once_with("out", payload="test", qos=0)
    sdk.disconnect()
    client.loop_stop.assert_called_once()


def test_monitor_service_and_topic_share_state(ros):
    from arm_planning.planning_monitor_node import PlanningMonitorNode
    node = PlanningMonitorNode()
    data = {"sn": {"name": "A", "status": "online", "types_of_robotic_arms": "type1"}}
    response = SimpleNamespace(message=json.dumps(data), success=True)
    watcher = node.registry
    watcher.client = Mock()
    watcher.client.service_is_ready.return_value = False
    watcher.pending = Mock(result=lambda: response)
    watcher.poll()
    assert set(node.subs) == {"A"}
    node.joint_callback(SimpleNamespace(position=[1.0]), "A")
    assert node.arm_statuses["A"]["connection"] == "AVAILABLE"
    node.status_callback(SimpleNamespace(data="BUSY"), "A")
    node.joint_callback(SimpleNamespace(position=[0.0]), "A")
    assert node.arm_statuses["A"]["connection"] == "BUSY"
    data["sn"]["status"] = "offline"
    watcher.on_topic(SimpleNamespace(data=json.dumps(data)))
    node.count_publishers = Mock(return_value=1)
    watcher.pending = Mock(result=lambda: response)
    watcher.poll()
    watcher.client.call_async.assert_not_called()
    assert not node.subs
    node.joint_callback(SimpleNamespace(position=[1.0]), "A")
    assert node.arm_statuses["A"]["connection"] == "OFFLINE"
    node._sync_registry({})
    assert not node.arm_statuses


def test_action_parameters(ros, monkeypatch):
    from arm_driver import action_node
    mqtt = Mock()
    monkeypatch.setattr(action_node, "MQTTClient", mqtt)
    monkeypatch.setattr(action_node, "get_arm_info", lambda: {})
    params = {}
    def declare(self, key, default):
        params[key] = default
    def get(self, key):
        values = {"mqtt_ip": "test.invalid", "mqtt_port": 2883,
                  "mqtt_state_topic": "in", "mqtt_control_topic": "out"}
        value = values.get(key, params[key])
        return SimpleNamespace(get_parameter_value=lambda: SimpleNamespace(
            string_value=value, integer_value=value))
    monkeypatch.setattr(Node, "declare_parameter", declare, raising=False)
    monkeypatch.setattr(Node, "get_parameter", get, raising=False)
    node = action_node.ArmControlNode()
    mqtt.assert_called_once_with("test.invalid", 2883, "in", "out")
    node.destroy_node()
    mqtt.return_value.disconnect.assert_called_once()


@pytest.mark.parametrize("failed", [False, True])
def test_worker_runs_manual_tasks_and_stops_after_failure(ros, monkeypatch, failed):
    from controller_interfaces import planning_coordinator_node as module

    node = module.PlanningCoordinatorNode.__new__(module.PlanningCoordinatorNode)
    Node.__init__(node)
    node._closing = Mock(is_set=lambda: False, wait=lambda timeout: False)
    node.task_queue = Queue()
    node._owns_busy = False
    node.stop_mode = False
    node.state = node.current_task_status = "IDLE"
    node.status_lock = Lock()
    node.latest_arm_status = "AVAILABLE"
    node.home_cmd_id = 0
    node.arm_status_control_pub = Mock()
    node.send_action_goal_sync = Mock(side_effect=lambda cmd: cmd != 1 or not failed)
    node.external_command_callback(SimpleNamespace(data="1 5"))
    if failed:
        node.external_command_callback(SimpleNamespace(data="2 6"))
    # 仅处理队列中已有的任务，避免进入节点的永久轮询。
    monkeypatch.setattr(module.rclpy, "ok", lambda: node.task_queue.unfinished_tasks > 0)
    node._queue_worker()
    assert node.send_action_goal_sync.call_args_list == (
        [call(0), call(1)] if failed else [call(0), call(1), call(5), call(0)]
    )
    assert node.stop_mode is failed
    assert not node.task_queue.unfinished_tasks
    node.arm_status_control_pub.publish.assert_not_called()


def test_camera_no_subscriber_and_no_duplicate_frame(ros, monkeypatch):
    import sensor_msgs.msg
    from threading import Event
    import numpy as np

    monkeypatch.setattr(sensor_msgs.msg, "Image", object, raising=False)
    from arm_driver import video_node

    node = video_node.SpeedUpImagePublisher.__new__(video_node.SpeedUpImagePublisher)
    Node.__init__(node)
    node.arm_name = "A"
    node.frame_lock = Lock()
    node.request_frame = Event()
    node.use_compression = True
    node.jpeg_quality = 80
    node.publisher_ = Mock()
    node.get_clock = Mock()
    monkeypatch.setattr(video_node, "CompressedImage", lambda: SimpleNamespace(header=SimpleNamespace()))
    encoder = Mock(wraps=video_node.cv2.imencode)
    monkeypatch.setattr(video_node.cv2, "imencode", encoder)
    frame = np.zeros((48, 64, 3), dtype=np.uint8)
    node.publisher_.get_subscription_count.return_value = 0
    for _ in range(30):
        node.latest_frame = frame
        node.timer_callback()
    assert not node.request_frame.is_set()
    encoder.assert_not_called()
    node.publisher_.get_subscription_count.return_value = 1
    node.latest_frame = frame
    for _ in range(30):
        node.timer_callback()
    assert node.request_frame.is_set()
    encoder.assert_called_once()
    node.publisher_.publish.assert_called_once()


def test_skip_image_work_and_verify_matching_class(ros, monkeypatch):
    from controller_interfaces import planning_coordinator_node as module
    node = module.PlanningCoordinatorNode.__new__(module.PlanningCoordinatorNode)
    node.debug_image_pub = Mock(get_subscription_count=lambda: 0)
    node.status_lock = Lock()
    node._closing = Mock(is_set=lambda: False)
    node.stop_mode = True
    node.latest_arm_status = "AVAILABLE"
    node.active_running_task = None
    node.current_task_status = "IDLE"
    node.task_queue = Queue()
    node.counter = 0
    node.arm_id = "A"
    decode = Mock()
    monkeypatch.setattr(module.cv2, "imdecode", decode)
    monkeypatch.setattr(module, "get_arm_tasks", lambda _: [{"active": "false", "target_class_id": 1}])
    node.image_callback(SimpleNamespace(data=b"none"))
    node.stop_mode = False
    node.image_callback(SimpleNamespace(data=b"none"))
    decode.assert_not_called()
    task = dict(target_place=5, target_class_id=1)
    node._verify(task, [dict(center=(11, 11), class_id=2),
                        dict(center=(1, 1), class_id=1)], 10, 10)
    assert not node.last_verification_success and node.counter == 0
    node._verify(task, [dict(center=(11, 11), class_id=1)], 10, 10)
    assert node.last_verification_success and node.counter == 1


def test_slot_priority_and_single_allocation(ros):
    from controller_interfaces import planning_coordinator_node as module
    node = module.PlanningCoordinatorNode.__new__(module.PlanningCoordinatorNode)
    node._can_scan = lambda: True
    node._closing = Mock(is_set=lambda: False)
    node.status_lock = Lock()
    node.stop_mode = False
    node.latest_arm_status = "AVAILABLE"
    node.task_queue = Queue()
    node.slot_cmd_offset = 1
    node.task_command_pub = Mock()
    node.arm_status_control_pub = Mock()
    node.get_parameter = lambda _: SimpleNamespace(value=[4, 3, 2, 1])
    tasks = [dict(target_place=5, target_class_id=1) for _ in range(3)]
    detections = [dict(center=pos, class_id=1) for pos in ((1, 1), (11, 11))]
    batch = node._schedule(tasks, detections, 10, 10)
    assert [item[0] for item in batch] == [4, 1]
    assert node.task_queue.qsize() == 2 and node._owns_busy
    assert all("position" not in task for task in tasks)


def test_action_server_rejects_concurrent_motion(ros):
    from arm_driver.action_node import ArmControlNode
    node = ArmControlNode.__new__(ArmControlNode)
    node._motion_lock = Lock()
    node._run_command = Mock()
    goal = Mock()
    with node._motion_lock:
        result = node.execute_callback(goal)
    assert not result.success and result.error_code == 409
    goal.abort.assert_called_once()
    node._run_command.assert_not_called()


def test_driver_status_matches_mqtt_and_manual_stop(ros):
    from arm_driver.status_node import ArmStatusNode
    node = ArmStatusNode.__new__(ArmStatusNode)
    node.manual_status = False
    data = {"mqtt": SimpleNamespace(mqtt_conn_status="OFFLINE"), "manual_state_val": "BUSY"}
    assert node._effective_status(data) == "OFFLINE"
    data["mqtt"].mqtt_conn_status = "AVAILABLE"
    assert node._effective_status(data) == "BUSY"
    data["manual_state_val"] = "Stop"
    assert node._effective_status(data) == "Stop"
