"""在独立 ROS 2 域中测试 DDS 回放、视频和节点生命周期，不创建动作执行线程。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch


def exercise():
    import cv2
    import numpy as np
    import rclpy
    from rclpy.executors import SingleThreadedExecutor
    from rclpy.node import Node
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import CompressedImage, JointState
    from std_msgs.msg import String

    from arm_planning.planning_register_node import PlanningRegisterNode
    from arm_planning.planning_monitor_node import PlanningMonitorNode
    from arm_planning.planning_ping_node import PlanningPingNode
    from arm_planning.planning_statistics_node import StatisticsNode
    from arm_interfaces.srv import AddClassCount
    from arm_driver import register_node
    from arm_planning import planning_coordinator_manager as manager
    from controller_interfaces.arm_tsak_info import save_arm_tasks
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'GUI-For-Controller-Part'))
    from interfaces.Communication.image_controller import ImageSubscriberNode

    rclpy.init(args=[])
    executor = SingleThreadedExecutor()

    def add(node):
        executor.add_node(node)
        return node

    def until(predicate, label):
        deadline = time.monotonic() + 5
        while not predicate():
            if time.monotonic() >= deadline:
                raise TimeoutError(label)
            executor.spin_once(timeout_sec=0.05)

    try:
        registry = add(PlanningRegisterNode())
        probe = add(Node('smartarm_test'))
        offline = probe.create_publisher(String, '/arm_offline', 1)
        device = dict(name="TestArm", serial_no="test")
        info = String(data=json.dumps(device))
        with patch.object(register_node, 'get_arm_info', return_value={'normal': device}):
            driver = add(register_node.RegisterNode())
        until(lambda: 'TestArm' in registry.registered_arms, '首次注册')
        driver.is_registered = True
        executor.remove_node(registry)
        registry.destroy_node()
        registry = add(PlanningRegisterNode())
        until(lambda: registry.registered_arms['TestArm']['status'] == 'online', '注册中心重启')

        # 消费节点在注册消息发布后才加入，验证 TRANSIENT_LOCAL 回放。
        monitor = add(PlanningMonitorNode())
        ping = add(PlanningPingNode())
        stats = add(StatisticsNode())
        status = {}
        probe.create_subscription(String, '/global_arm_status',
                                  lambda msg: status.update(json.loads(msg.data)), 1)
        joints = probe.create_publisher(JointState, '/TestArm/joint_states', 1)
        states = probe.create_publisher(String, '/TestArm/arm_status', 1)
        with patch.object(manager.PlanningCoordinatorNode, '_queue_worker', return_value=None):
            coordinator = add(manager.PlanningCoordinatorManager(executor))
            coordinator.shared_model = object()
            until(lambda: 'TestArm' in coordinator.active_coordinators and monitor.registry.received
                  and 'TestArm' in ping.active_pings and joints.get_subscription_count()
                  and states.get_subscription_count() >= 3, '注册回放或订阅建立')
            arm = coordinator.active_coordinators['TestArm']
            assert arm.get_name() == 'planning_coordinator_node_TestArm'
            assert arm.subscription is None
            until(arm.stat_client.service_is_ready, '统计服务恢复')
            count = arm.stat_client.call_async(AddClassCount.Request(class_id=1, increment=1))
            until(count.done, '统计服务响应')
            assert count.result().success and count.result().current_count == 1
            joints.publish(JointState(position=[1.0] * 6))
            states.publish(String(data='BUSY'))
            until(lambda: status.get('TestArm', {}).get('connection') == 'BUSY', 'BUSY 状态')
            assert monitor.registry.pending is None and coordinator.registry.pending is None

            camera = probe.create_publisher(
                CompressedImage, '/TestArm/image_raw/compressed',
                QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT))
            assert save_arm_tasks('TestArm', [{'target_class_id': 1, 'target_place': 5}])
            until(lambda: camera.get_subscription_count() == 1, '启动视觉订阅')
            assert save_arm_tasks('TestArm', [])
            until(lambda: camera.get_subscription_count() == 0, '释放视觉订阅')

            viewer = add(ImageSubscriberNode('TestArm'))
            until(lambda: camera.get_subscription_count() == 1, '预览订阅建立')
            ok, jpeg = cv2.imencode('.jpg', np.zeros((48, 64, 3), np.uint8))
            assert ok
            frame = CompressedImage(format='jpeg', data=jpeg.tobytes())
            with patch.object(cv2, 'imdecode', wraps=cv2.imdecode) as decode:
                for idx in range(30):
                    frame.header.frame_id = str(idx)
                    camera.publish(frame)
                    until(lambda value=str(idx): viewer._latest and viewer._latest[0].header.frame_id == value,
                          '接收 JPEG')
                assert decode.call_count == 0
                assert viewer.latest_cv_image.shape == (48, 64, 3)
                assert viewer.latest_cv_image is viewer.latest_cv_image
                assert decode.call_count == 1

            until(lambda: driver.is_registered, '心跳服务')
            executor.remove_node(driver)
            driver.destroy_node()
            offline.publish(info)
            until(lambda: status['TestArm']['connection'] == 'OFFLINE'
                  and not stats.active_arms and not coordinator.active_coordinators and not monitor.subs, '下线清理')
            print('PASS: registry restart, late join, ping, statistics service, BUSY, camera subscribe/unsubscribe, 30 JPEGs -> 1 decode, offline')
    finally:
        for node in list(executor.get_nodes()):
            executor.remove_node(node)
            node.destroy_node()
        executor.shutdown()
        rclpy.shutdown()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as home:
        os.environ.update(HOME=home, ROS_HOME=home, ROS_LOCALHOST_ONLY='1', ROS_DOMAIN_ID='108')
        exercise()
