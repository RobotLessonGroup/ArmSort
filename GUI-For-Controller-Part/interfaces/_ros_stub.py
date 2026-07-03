"""
ROS 2 兼容桩 + 模拟数据生成器
- 当系统没有真实 rclpy 时，自动注入最小桩模块，让 GUI 能启动
- 同时为 SDK 的部分通信接口注入模拟实现，让 GUI 在无 ROS 2 环境下也能看到动态数据

真实运行请在已安装 ROS 2 的 Linux 环境中执行，本模块会自动跳过。
"""
import sys
import types
import time
import random
import threading
import json
import numpy as np
import cv2

_STAMP_LOGGER_PREFIX = "[ROS模拟] "


def _log(msg):
    print(_STAMP_LOGGER_PREFIX + msg)


class _StubLogger:
    def info(self, m): _log(f"[INFO] {m}")
    def warn(self, m): _log(f"[WARN] {m}")
    def error(self, m): _log(f"[ERROR] {m}")


class _StubPublisher:
    def publish(self, msg):
        data = getattr(msg, "data", None)
        _log(f"[发布] /planning_command -> {data}")


class _StubSubscription:
    pass


class _Trigger:
    class Request:
        pass

    class Response:
        def __init__(self):
            self.success = True
            self.message = "{}"


class _StubClient:
    def __init__(self, service_name=""):
        self.service_name = service_name

    def wait_for_service(self, timeout_sec=1.0):
        return True

    def call_async(self, req):
        resp = _Trigger.Response()
        if self.service_name == "/get_registered_arms":
            resp.success = True
            resp.message = json.dumps({
                "Arm_A_SN_001": {
                    "name": "Arm_A", "ip": "192.0.2.101", "port": 8080,
                    "model": "UR5e", "manufacturer": "Universal Robots",
                    "production_date": "2023-06"
                },
                "Arm_B_SN_002": {
                    "name": "Arm_B", "ip": "192.0.2.102", "port": 8081,
                    "model": "Franka Emika Panda", "manufacturer": "Franka Emika",
                    "production_date": "2023-09"
                },
                "Arm_C_SN_003": {
                    "name": "Arm_C", "ip": "192.0.2.103", "port": 8082,
                    "model": "Kinova Gen3", "manufacturer": "Kinova",
                    "production_date": "2024-01"
                }
            })
        return _ImmediateFuture(resp)


class _ImmediateFuture:
    def __init__(self, result_obj):
        self._result = result_obj

    def result(self, timeout_sec=None):
        return self._result


class _SingleThreadedExecutor:
    def __init__(self):
        self._nodes = []
        self._thread = None

    def add_node(self, n):
        self._nodes.append(n)

    def remove_node(self, n):
        if n in self._nodes:
            self._nodes.remove(n)

    def spin_once(self, timeout_sec=0):
        pass

    def shutdown(self):
        pass


class _Node:
    def __init__(self, name=""):
        self._name = name
        self._logger = _StubLogger()

    def get_logger(self): return self._logger

    def create_publisher(self, *a, **kw):
        _log(f"[创建发布者] {a} {kw}")
        return _StubPublisher()

    def create_subscription(self, *a, **kw):
        _log(f"[创建订阅] {a[0]}")
        return _StubSubscription()

    def create_client(self, *a, **kw):
        service_name = a[0]
        return _StubClient(service_name)

    def destroy_node(self):
        _log(f"[销毁节点] {self._name}")


def install_ros_stub():
    """在无 ROS 2 环境下注入最小可用的桩模块，并为 SDK 接口注入模拟数据"""
    if "rclpy" in sys.modules and not getattr(sys.modules["rclpy"], "_STUB_MARKER", False):
        return  # 真实 rclpy 已存在，不安装桩

    # ---- rclpy ----
    rclpy = types.ModuleType("rclpy")
    rclpy.ok = lambda: True
    rclpy.init = lambda *a, **kw: None
    rclpy.shutdown = lambda *a, **kw: None
    rclpy.spin_until_future_complete = lambda *a, **kw: None
    rclpy.executors = types.ModuleType("rclpy.executors")
    rclpy.executors.SingleThreadedExecutor = _SingleThreadedExecutor
    rclpy.node = types.ModuleType("rclpy.node")
    rclpy.node.Node = _Node
    sys.modules["rclpy"] = rclpy
    sys.modules["rclpy.node"] = rclpy.node
    sys.modules["rclpy.executors"] = rclpy.executors
    rclpy._STUB_MARKER = True

    # ---- std_msgs.msg ----
    std_msgs = types.ModuleType("std_msgs")
    std_msgs.msg = types.ModuleType("std_msgs.msg")
    std_msgs.msg.String = type("String", (), {"data": ""})
    sys.modules["std_msgs"] = std_msgs
    sys.modules["std_msgs.msg"] = std_msgs.msg

    # ---- sensor_msgs.msg ----
    sensor_msgs = types.ModuleType("sensor_msgs")
    sensor_msgs.msg = types.ModuleType("sensor_msgs.msg")
    sensor_msgs.msg.CompressedImage = type("CompressedImage", (), {"data": b""})
    sys.modules["sensor_msgs"] = sensor_msgs
    sys.modules["sensor_msgs.msg"] = sensor_msgs.msg

    # ---- std_srvs.srv ----
    std_srvs = types.ModuleType("std_srvs")
    std_srvs.srv = types.ModuleType("std_srvs.srv")
    std_srvs.srv.Trigger = _Trigger
    sys.modules["std_srvs"] = std_srvs
    sys.modules["std_srvs.srv"] = std_srvs.srv

    _log("已安装 rclpy 兼容桩 - GUI 以演示模式运行（无真实 ROS 2 通信）")

    # ---- 为 SDK 接口注入模拟数据 ----
    _inject_sdk_simulation()


def _inject_sdk_simulation():
    """
    给 interfaces.Communication 下的 SDK 接口函数注入模拟数据，
    让 GUI 在无 ROS 2 环境下也能展示动态内容。
    """
    try:
        import interfaces.Communication.register_controller as reg
    except Exception as e:
        _log(f"无法导入 register_controller: {e}")
        return

    # 模拟设备注册表
    _ARM_REGISTRY = {
        "Arm_A_SN_001": {
            "name": "Arm_A", "ip": "192.0.2.101", "port": 8080,
            "model": "UR5e", "manufacturer": "Universal Robots",
            "production_date": "2023-06"
        },
        "Arm_B_SN_002": {
            "name": "Arm_B", "ip": "192.0.2.102", "port": 8081,
            "model": "Franka Emika Panda", "manufacturer": "Franka Emika",
            "production_date": "2023-09"
        },
        "Arm_C_SN_003": {
            "name": "Arm_C", "ip": "192.0.2.103", "port": 8082,
            "model": "Kinova Gen3", "manufacturer": "Kinova",
            "production_date": "2024-01"
        }
    }
    _ONLINE_STATUS = {
        "Arm_A": True,
        "Arm_B": True,
        "Arm_C": False,
    }

    def _get_sn(name_or_sn: str) -> str:
        if name_or_sn in _ARM_REGISTRY:
            return name_or_sn
        for sn, info in _ARM_REGISTRY.items():
            if info.get("name") == name_or_sn:
                return sn
        return name_or_sn

    def _registered_arms(timeout_sec: float = 2.0):
        return _ARM_REGISTRY.copy()

    def _machine_details(name_or_sn: str):
        sn = _get_sn(name_or_sn)
        info = _ARM_REGISTRY.get(sn, {}).copy()
        info["serial_number"] = sn
        return info

    def _machine_online(name_or_sn: str):
        # 偶尔切换状态，制造动态感
        if random.random() < 0.05:
            for k in _ONLINE_STATUS:
                if k in name_or_sn or name_or_sn in k:
                    _ONLINE_STATUS[k] = not _ONLINE_STATUS[k]
        for k, v in _ONLINE_STATUS.items():
            if k in name_or_sn or name_or_sn in k:
                return v
        return False

    reg.get_registered_arms = _registered_arms
    reg.get_machine_details = _machine_details
    reg.is_machine_online = _machine_online

    # ---- 模拟视频流 ----
    try:
        import interfaces.Communication.image_controller as img_ctrl
    except Exception as e:
        _log(f"无法导入 image_controller: {e}")
        return

    _FRAME_CACHE = {}
    _FRAME_COUNTER = {}

    def _generate_frame(arm_id: str):
        """生成一个带文字和动态条纹的测试帧"""
        w, h = 640, 480
        # 背景：彩色竖条
        bars = np.zeros((h, w, 3), dtype=np.uint8)
        colors = [
            (0, 217, 255),   # 青
            (31, 31, 46),    # 深灰
            (166, 227, 161), # 绿
            (249, 226, 175), # 黄
            (243, 139, 168), # 红
        ]
        bw = w // len(colors)
        for i, c in enumerate(colors):
            bars[:, i * bw:(i + 1) * bw] = c

        # 叠加动态条纹
        cnt = _FRAME_COUNTER.get(arm_id, 0) + 1
        _FRAME_COUNTER[arm_id] = cnt
        offset = cnt % w
        cv2.line(bars, (offset, 0), (offset, h), (255, 255, 255), 2)

        # OSD 文字
        cv2.putText(bars, f"Arm: {arm_id}", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(bars, f"Mock Frame #{cnt}", (20, 80),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (220, 220, 220), 1, cv2.LINE_AA)
        return bars

    def _latest_frame(arm_id: str, timeout_sec: float = 1.0):
        frame = _generate_frame(arm_id)
        _FRAME_CACHE[arm_id] = frame
        return frame

    # 覆盖全局函数（如果已有 ImageSubscriber 池则保留原行为）
    img_ctrl.get_latest_frame = _latest_frame

    # 模拟 shutdown 无需做太多事
    original_shutdown = img_ctrl.shutdown_all_image_controllers

    def _shutdown_all():
        _log("shutdown_all_image_controllers 被调用（模拟环境无需清理线程）")
        try:
            original_shutdown()
        except Exception:
            pass

    img_ctrl.shutdown_all_image_controllers = _shutdown_all

    # ---- 模拟全局状态 ----
    try:
        import interfaces.Communication.status_controller as st_ctrl
    except Exception as e:
        _log(f"无法导入 status_controller: {e}")
        return

    _SIM_STATUS = {}

    def _make_status(online: bool):
        return {
            "connection": "ONLINE" if online else "OFFLINE",
            "conn_flag": 1.0 if online else 0.0,
            "arm_status": "🟢 在线运行" if online else "⚪ 已离线",
        }

    class _SimGlobalStatusController:
        def __init__(self):
            self._running = True
            self._thread = threading.Thread(target=self._update_loop, daemon=True)
            self._thread.start()
            _log("GlobalStatusController（模拟）启动")

        def _update_loop(self):
            while self._running:
                now = time.time()
                # 偶尔随机掉线/上线
                for arm in ["Arm_A", "Arm_B", "Arm_C"]:
                    if random.random() < 0.02:
                        _ONLINE_STATUS[arm] = not _ONLINE_STATUS[arm]
                    _SIM_STATUS[arm] = _make_status(_ONLINE_STATUS[arm])
                time.sleep(1.0)

        def get_all_statuses(self):
            if not _SIM_STATUS:
                for arm in ["Arm_A", "Arm_B", "Arm_C"]:
                    _SIM_STATUS[arm] = _make_status(_ONLINE_STATUS[arm])
            return _SIM_STATUS.copy()

        def get_arm_status(self, arm_id: str):
            return _SIM_STATUS.get(arm_id, _make_status(False))

        def is_arm_online(self, arm_id: str):
            return _ONLINE_STATUS.get(arm_id, False)

        def destroy(self):
            self._running = False

    st_ctrl.GlobalStatusController = _SimGlobalStatusController

    # ---- 模拟动作下发 ----
    try:
        import interfaces.Communication.action_controller as act_ctrl
    except Exception as e:
        _log(f"无法导入 action_controller: {e}")
        return

    class _SimActionController:
        def __init__(self):
            _log("ActionController（模拟）初始化")

        def send_command(self, command: str, robot_name: str = None):
            target = robot_name or "default"
            _log(f"[动作下发] {target} <- {command}")

        def destroy(self):
            _log("ActionController（模拟）已销毁")

    act_ctrl.ActionController = _SimActionController

    def _send_quick_command(command: str, robot_name: str = None):
        target = robot_name or "default"
        _log(f"[一次性动作] {target} <- {command}")

    act_ctrl.send_quick_command = _send_quick_command


if __name__ == "__main__":
    install_ros_stub()
    _log("可单独测试：直接 import 本模块即可启用桩")
