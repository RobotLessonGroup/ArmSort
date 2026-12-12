"""
ROS 2 兼容桩 + 模拟数据生成器 (Robot Arm Part)
- 当系统没有真实 rclpy 时，注入最小桩模块，让 GUI 能启动
- 同时为 Robot 部分的接口注入模拟实现，让 GUI 在无 ROS 2 环境下也能看到动态数据

真实运行请在已安装 ROS 2 的 Linux 环境中执行，本模块会自动跳过。
"""
import sys
import types
import time
import random
import threading

_STAMP_LOGGER_PREFIX = "[ROS模拟] "


def _log(msg):
    print(_STAMP_LOGGER_PREFIX + msg)


class _StubLogger:
    def info(self, m): _log(f"[INFO] {m}")
    def warn(self, m): _log(f"[WARN] {m}")
    def error(self, m): _log(f"[ERROR] {m}")


class _StubPublisher:
    def __init__(self, topic_name=""):
        self.topic_name = topic_name

    def publish(self, msg):
        data = getattr(msg, "data", None)
        _log(f"[发布] {self.topic_name} -> {data}")


class _StubSubscription:
    pass


class _Trigger:
    class Request:
        pass

    class Response:
        def __init__(self):
            self.success = True
            self.message = ""


class _ImmediateFuture:
    def __init__(self, result_obj):
        self._result = result_obj

    def result(self, timeout_sec=None):
        return self._result

    def done(self):
        return True

    def add_done_callback(self, cb):
        # 立即回调（模拟异步完成）
        cb(self)


class _StubClient:
    def __init__(self, service_name=""):
        self.service_name = service_name

    def wait_for_service(self, timeout_sec=1.0):
        return True

    def call_async(self, req):
        resp = _Trigger.Response()
        resp.success = True
        resp.message = ""
        return _ImmediateFuture(resp)


# ── Action 桩 ────────────────────────────────────────────────
class _StubGoalHandle:
    """模拟 Action Goal Handle"""
    def __init__(self):
        self.accepted = True

    def get_result_async(self):
        return _ImmediateFuture(_StubActionResult())


class _StubActionResult:
    """模拟 Action Result"""
    class result:
        success = True
        error_code = 0


class _StubActionFeedback:
    """模拟 Action Feedback"""
    class feedback:
        status = 200


class _StubActionSendGoalFuture:
    """模拟 send_goal_async 的返回值"""
    def __init__(self):
        self._goal_handle = _StubGoalHandle()
        self._feedback_cb = None

    def add_done_callback(self, cb):
        # 立即回调
        cb(self)

    def result(self):
        return self._goal_handle


class _StubActionClient:
    """模拟 ROS 2 ActionClient"""
    def __init__(self, node=None, action_type=None, action_name=""):
        self._node = node
        self._action_name = action_name

    def wait_for_server(self, timeout_sec=3.0):
        return True

    def send_goal_async(self, goal, feedback_callback=None):
        _log(f"[Action] 发送目标 -> {self._action_name}: command={getattr(goal, 'command', '?')}")
        future = _StubActionSendGoalFuture()
        if feedback_callback:
            # 模拟一次 feedback
            feedback_callback(_StubActionFeedback())
        return future


class _SingleThreadedExecutor:
    def __init__(self):
        self._nodes = []

    def add_node(self, n):
        self._nodes.append(n)

    def remove_node(self, n):
        if n in self._nodes:
            self._nodes.remove(n)

    def spin_once(self, timeout_sec=0):
        if timeout_sec and timeout_sec > 0:
            time.sleep(timeout_sec)

    def shutdown(self):
        pass


class _MultiThreadedExecutor(_SingleThreadedExecutor):
    """多线程执行器桩 — 行为与单线程桩一样。"""
    pass


class _ReentrantCallbackGroup:
    """可重入回调组桩。"""
    pass


class _Node:
    def __init__(self, name=""):
        self._name = name
        self._logger = _StubLogger()

    def get_logger(self): return self._logger

    def create_publisher(self, *a, **kw):
        topic = a[1] if len(a) > 1 else kw.get("topic", "")
        return _StubPublisher(topic)

    def create_subscription(self, *a, **kw):
        return _StubSubscription()

    def create_client(self, *a, **kw):
        service_name = a[0] if a else ""
        return _StubClient(service_name)

    def destroy_subscription(self, sub):
        pass

    def destroy_node(self):
        _log(f"[销毁节点] {self._name}")


def install_ros_stub():
    """在无 ROS 2 环境下注入最小可用的桩模块，并为 Robot 接口注入模拟数据"""
    if "rclpy" in sys.modules:
        return  # 不覆盖真实 ROS 或已加载的模拟模块

    # ---- rclpy ----
    rclpy = types.ModuleType("rclpy")
    rclpy.ok = lambda: True
    rclpy.init = lambda *a, **kw: None
    rclpy.shutdown = lambda *a, **kw: None
    rclpy.spin = lambda *a, **kw: None
    rclpy.spin_until_future_complete = lambda *a, **kw: None
    rclpy.executors = types.ModuleType("rclpy.executors")
    rclpy.executors.SingleThreadedExecutor = _SingleThreadedExecutor
    rclpy.executors.MultiThreadedExecutor = _MultiThreadedExecutor
    rclpy.callback_groups = types.ModuleType("rclpy.callback_groups")
    rclpy.callback_groups.ReentrantCallbackGroup = _ReentrantCallbackGroup
    rclpy.node = types.ModuleType("rclpy.node")
    rclpy.node.Node = _Node
    rclpy.qos = types.ModuleType("rclpy.qos")
    rclpy.qos.QoSProfile = lambda **kw: types.SimpleNamespace(**kw)
    rclpy.qos.ReliabilityPolicy = types.SimpleNamespace(BEST_EFFORT=2)
    sys.modules["rclpy.qos"] = rclpy.qos
    # publisher / client 子模块（status_manager.py 模块级类型注解会引用）
    rclpy.publisher = types.ModuleType("rclpy.publisher")
    rclpy.publisher.Publisher = type("Publisher", (), {})
    rclpy.client = types.ModuleType("rclpy.client")
    rclpy.client.Client = type("Client", (), {})
    # action 子模块
    rclpy.action = types.ModuleType("rclpy.action")
    rclpy.action.ActionClient = _StubActionClient
    sys.modules["rclpy"] = rclpy
    sys.modules["rclpy.node"] = rclpy.node
    sys.modules["rclpy.executors"] = rclpy.executors
    sys.modules["rclpy.callback_groups"] = rclpy.callback_groups
    sys.modules["rclpy.publisher"] = rclpy.publisher
    sys.modules["rclpy.client"] = rclpy.client
    sys.modules["rclpy.action"] = rclpy.action
    rclpy._STUB_MARKER = True

    # ---- std_msgs.msg ----
    std_msgs = types.ModuleType("std_msgs")
    std_msgs.msg = types.ModuleType("std_msgs.msg")
    std_msgs.msg.String = type("String", (), {"data": ""})
    sys.modules["std_msgs"] = std_msgs
    sys.modules["std_msgs.msg"] = std_msgs.msg

    # ---- std_srvs.srv ----
    std_srvs = types.ModuleType("std_srvs")
    std_srvs.srv = types.ModuleType("std_srvs.srv")
    std_srvs.srv.Trigger = _Trigger
    sys.modules["std_srvs"] = std_srvs
    sys.modules["std_srvs.srv"] = std_srvs.srv

    # ---- sensor_msgs.msg (arm_driver 视频/关节接口) ----
    sensor_msgs = types.ModuleType("sensor_msgs")
    sensor_msgs.msg = types.ModuleType("sensor_msgs.msg")

    class _JointStateStub:
        """sensor_msgs.msg.JointState 桩"""
        def __init__(self):
            self.header = _HeaderStub()
            self.name = []
            self.position = []
            self.velocity = []
            self.effort = []

    class _HeaderStub:
        def __init__(self):
            self.stamp = _TimeStub()
            self.frame_id = ""

    class _TimeStub:
        sec = 0
        nanosec = 0
        def to_msg(self): return self

    class _CompressedImageStub:
        """sensor_msgs.msg.CompressedImage 桩"""
        def __init__(self):
            self.header = _HeaderStub()
            self.format = "jpeg"
            self.data = b""

    class _ImageStub:
        """sensor_msgs.msg.Image 桩"""
        def __init__(self):
            self.header = _HeaderStub()
            self.height = 0
            self.width = 0
            self.encoding = "bgr8"
            self.is_bigendian = 0
            self.step = 0
            self.data = b""

    sensor_msgs.msg.JointState = _JointStateStub
    sensor_msgs.msg.CompressedImage = _CompressedImageStub
    sensor_msgs.msg.Image = _ImageStub
    sys.modules["sensor_msgs"] = sensor_msgs
    sys.modules["sensor_msgs.msg"] = sensor_msgs.msg

    # ---- arm_interfaces.action (MainPart arm_driver Action 接口) ----
    if "arm_interfaces" not in sys.modules:
        arm_interfaces = types.ModuleType("arm_interfaces")
        arm_interfaces.action = types.ModuleType("arm_interfaces.action")

        class _ArmCommand:
            class Goal:
                command = 0

            class Result:
                success = True
                error_code = 0

            class Feedback:
                status = 200

        arm_interfaces.action.ArmCommand = _ArmCommand
        sys.modules["arm_interfaces"] = arm_interfaces
        sys.modules["arm_interfaces.action"] = arm_interfaces.action

    _log("已安装 rclpy 兼容桩 - Robot GUI 以演示模式运行（无真实 ROS 2 通信）")
    _inject_sdk_simulation()


# =========================================================================
# 模拟运行时状态
# =========================================================================
_SIM_ARM_STATUS = {}          # arm_id -> 状态字符串 (ONLINE/OFFLINE/MAINTENANCE/RECOVERY/BUSY)
_SIM_ARM_FAULT = {}           # arm_id -> 是否故障 (GUI 层模拟, 后端无 FAULT 状态)
_SIM_ARM_LOCK = threading.Lock()
_SIM_ARMS = ["Arm_A", "Arm_B", "Arm_C"]
_SIM_ARM_INFO = {
    "Arm_A": {"name": "Arm_A", "serial_no": "SN001", "production_date": "2023-06-15",
              "type": "6-DOF", "model": "UR5e"},
    "Arm_B": {"name": "Arm_B", "serial_no": "SN002", "production_date": "2023-09-20",
              "type": "Magnetic-suction-cup", "model": "Franka Emika Panda"},
    "Arm_C": {"name": "Arm_C", "serial_no": "SN003", "production_date": "2024-01-10",
              "type": "6-DOF", "model": "Kinova Gen3"},
}


def _inject_sdk_simulation():
    """为 Robot 部分接口注入模拟实现"""

    # ---- 模拟 SystemConfig.arm_info ----
    try:
        import SystemConfig.arm_info as ai
    except Exception as e:
        _log(f"无法导入 arm_info ({e})，创建模拟模块")
        ai = types.ModuleType("SystemConfig.arm_info")
        if "SystemConfig" not in sys.modules:
            pkg = types.ModuleType("SystemConfig")
            pkg.__path__ = []
            sys.modules["SystemConfig"] = pkg
        sys.modules["SystemConfig.arm_info"] = ai

    def _get_arm_info():
        return {
            'normal': {
                'name': 'Arm_A',
                'serial_no': 'SN001',
                'production_date': '2023-06-15',
                'types_of_robotic_arms': '6-DOF'
            },
            'mqtt': {
                'ip': '127.0.0.1',
                'port': 1883,
                'state_topic': 'state',
                'control_topic': 'control'
            }
        }
    ai.get_arm_info = _get_arm_info
    ai.get_raw_yaml_config = lambda: {
        'normal': {'name': 'Arm_A', 'serial_no': 'SN001', 'production_date': '2023-06-15',
                   'types_of_robotic_arms': '6-DOF'},
        'mqtt': {'ip': '127.0.0.1', 'port': 1883, 'state_topic': 'state', 'control_topic': 'control'}
    }

    # ---- 模拟 SystemRegister.Register ----
    try:
        import SystemRegister.Register as reg
    except Exception as e:
        _log(f"无法导入 Register ({e})，创建模拟模块")
        reg = types.ModuleType("SystemRegister.Register")
        sys.modules["SystemRegister.Register"] = reg

    reg.get_lshw_serial = lambda: "SIM-SN-" + str(random.randint(1000, 9999))

    def _create_arm_config(name, arm_type, serial_no=None, production_date=None, save_path=None):
        _log(f"[模拟注册] name={name}, type={arm_type}, serial={serial_no}, date={production_date}")
        return save_path or f"/tmp/.smartarm/arm_info_{name}.yml"
    reg.create_arm_config = _create_arm_config

    # ---- 模拟 SystemStatus.status_manager ----
    try:
        import SystemStatus.status_manager as sm
    except Exception as e:
        _log(f"无法导入 status_manager ({e})，创建模拟模块")
        sm = types.ModuleType("SystemStatus.status_manager")
        sys.modules["SystemStatus.status_manager"] = sm

    # 初始化状态
    for arm in _SIM_ARMS:
        _SIM_ARM_STATUS[arm] = "ONLINE"
        _SIM_ARM_FAULT[arm] = False

    _STATUS_MAP = {"1": "ONLINE", "2": "OFFLINE", "3": "MAINTENANCE", "4": "RECOVERY", "5": "BUSY"}

    def _resolve(status):
        if status in _STATUS_MAP:
            return _STATUS_MAP[status]
        for v in _STATUS_MAP.values():
            if v == status:
                return v
        return status

    class _SimStatusManager:
        """模拟状态管理器：跟踪各机械臂状态，支持 change_status / get_status"""
        def __init__(self, node):
            self.node = node
            self.status_mapping = {"1": "ONLINE", "2": "OFFLINE", "3": "MAINTENANCE", "4": "RECOVERY"}
            self._hidden_status_mapping = {"5": "BUSY"}

        def get_valid_statuses(self, include_hidden=False):
            s = list(self.status_mapping.values())
            if include_hidden:
                s.extend(self._hidden_status_mapping.values())
            return s

        def get_valid_codes(self, include_hidden=False):
            c = list(self.status_mapping.keys())
            if include_hidden:
                c.extend(self._hidden_status_mapping.keys())
            return c

        def change_status(self, arm_id, status):
            resolved = _resolve(status)
            with _SIM_ARM_LOCK:
                _SIM_ARM_STATUS[arm_id] = resolved
                # 恢复运行时清除故障标记
                if resolved == "ONLINE":
                    _SIM_ARM_FAULT[arm_id] = False
            _log(f"[状态控制] {arm_id} -> {resolved}")
            return True

        def get_status(self, arm_id, timeout_sec=1.0):
            with _SIM_ARM_LOCK:
                return _SIM_ARM_STATUS.get(arm_id, "OFFLINE")

    sm.StatusManager = _SimStatusManager
    sm.change_arm_status = lambda node, arm_id, target_status: _SimStatusManager(node).change_status(arm_id, target_status)
    sm.get_arm_status = lambda node, arm_id, timeout_sec=1.0: _SIM_ARM_STATUS.get(arm_id, "OFFLINE")

    _log("Robot 接口模拟注入完成：arm_info / Register / StatusManager")


# =========================================================================
# 供 GUI 直接调用的模拟辅助：已知机械臂列表与故障标记
# =========================================================================
def sim_known_arms():
    """返回模拟环境中已知的机械臂列表（真实环境由 get_arm_info + 用户添加产生）"""
    return list(_SIM_ARMS)


def sim_arm_info(arm_id):
    return _SIM_ARM_INFO.get(arm_id, {})


def sim_get_fault(arm_id):
    """读取 GUI 层模拟的故障标记"""
    return _SIM_ARM_FAULT.get(arm_id, False)


def sim_set_fault(arm_id, fault):
    """设置 GUI 层模拟的故障标记（后端无 FAULT 状态，仅在 GUI 层模拟）"""
    _SIM_ARM_FAULT[arm_id] = fault


if __name__ == "__main__":
    install_ros_stub()
    _log("可单独测试：直接 import 本模块即可启用桩")
