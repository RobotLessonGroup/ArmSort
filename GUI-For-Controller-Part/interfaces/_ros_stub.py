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
                "6893c45864cf08a5": {
                    "name": "Arm_A", "production_date": "2026-07-02",
                    "types_of_robotic_arms": "6-DOF",
                    "ip": "127.0.0.1", "port": 8080, "status": "online"
                },
                "a1b2c3d4e5f67890": {
                    "name": "Arm_B", "production_date": "2026-06-15",
                    "types_of_robotic_arms": "7-DOF",
                    "ip": "127.0.0.1", "port": 8081, "status": "online"
                },
                "f9e8d7c6b5a43210": {
                    "name": "Arm_C", "production_date": "2026-05-20",
                    "types_of_robotic_arms": "6-DOF",
                    "ip": "127.0.0.1", "port": 8082, "status": "offline"
                },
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
        if timeout_sec and timeout_sec > 0:
            time.sleep(timeout_sec)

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
    if "rclpy" in sys.modules:
        return  # 不覆盖真实 ROS 或已加载的模拟模块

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
    rclpy.qos = types.ModuleType("rclpy.qos")

    # QoSProfile 桩
    class _QoSProfile:
        def __init__(self, depth=10, durability=None, reliability=None):
            self.depth = depth
            self.durability = durability
            self.reliability = reliability

    # DurabilityPolicy 桩（TRANSIENT_LOCAL 用于 /registered_arms_list）
    class _DurabilityPolicy:
        TRANSIENT_LOCAL = 1
        VOLATILE = 0

    rclpy.qos.ReliabilityPolicy = types.SimpleNamespace(BEST_EFFORT=2, RELIABLE=1)
    rclpy.qos.QoSProfile = _QoSProfile
    rclpy.qos.DurabilityPolicy = _DurabilityPolicy

    sys.modules["rclpy"] = rclpy
    sys.modules["rclpy.node"] = rclpy.node
    sys.modules["rclpy.executors"] = rclpy.executors
    sys.modules["rclpy.qos"] = rclpy.qos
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

    每个子模块的注入相互独立，一个失败不影响其他。
    """
    # ---- 模拟设备注册表（格式对齐 /registered_arms_list 真实数据）----
    # 真实数据格式: {"hex_sn": {"name": "...", "production_date": "...",
    #   "types_of_robotic_arms": "...", "ip": "...", "port": ..., "status": "online"|"offline"}}
    _ARM_REGISTRY = {
        "6893c45864cf08a5": {
            "name": "Arm_A",
            "production_date": "2026-07-02",
            "types_of_robotic_arms": "6-DOF",
            "ip": "127.0.0.1",
            "port": 8080,
            "status": "online",
        },
        "a1b2c3d4e5f67890": {
            "name": "Arm_B",
            "production_date": "2026-06-15",
            "types_of_robotic_arms": "7-DOF",
            "ip": "127.0.0.1",
            "port": 8081,
            "status": "online",
        },
        "f9e8d7c6b5a43210": {
            "name": "Arm_C",
            "production_date": "2026-05-20",
            "types_of_robotic_arms": "6-DOF",
            "ip": "127.0.0.1",
            "port": 8082,
            "status": "offline",
        },
    }

    def _get_sn(name_or_sn: str) -> str:
        if name_or_sn in _ARM_REGISTRY:
            return name_or_sn
        for sn, info in _ARM_REGISTRY.items():
            if info.get("name") == name_or_sn:
                return sn
        return name_or_sn

    # 在线状态字典（可动态变化，模拟上下线）
    _ONLINE_STATUS = {
        info["name"]: (info.get("status") == "online")
        for info in _ARM_REGISTRY.values()
    }

    # ============================================================
    # 1. 注入 register_controller 模拟
    # ============================================================
    try:
        import interfaces.Communication.register_controller as reg

        def _registered_arms(timeout_sec: float = 2.0):
            return _ARM_REGISTRY.copy()

        def _machine_details(name_or_sn: str):
            sn = _get_sn(name_or_sn)
            info = _ARM_REGISTRY.get(sn, {}).copy()
            info["serial_number"] = sn
            return info

        def _machine_online(name_or_sn: str):
            # 优先检查 _ARM_REGISTRY 中的 status 字段
            sn = _get_sn(name_or_sn)
            info = _ARM_REGISTRY.get(sn, {})
            if "status" in info:
                return info["status"] == "online"
            # 回退到 _ONLINE_STATUS
            for k, v in _ONLINE_STATUS.items():
                if k in name_or_sn or name_or_sn in k:
                    return v
            return False

        reg.get_registered_arms = _registered_arms
        reg.get_machine_details = _machine_details
        reg.is_machine_online = _machine_online

        # ---- ArmsListController 模拟（订阅 /registered_arms_list 话题）----
        class _SimArmsListController:
            """模拟设备列表控制器：模拟 /registered_arms_list 话题推送"""

            def __init__(self, callback_on_update=None):
                self._callback = callback_on_update
                self._running = True
                self._arms = {sn: info.copy() for sn, info in _ARM_REGISTRY.items()}
                self._thread = threading.Thread(target=self._update_loop, daemon=True)
                self._thread.start()
                _log("ArmsListController（模拟）启动，已缓存设备列表")
                # 模拟 TRANSIENT_LOCAL：立即推送一次
                if self._callback:
                    self._callback(self._arms.copy())

            def _update_loop(self):
                while self._running:
                    time.sleep(3.0)
                    if not self._running:
                        break
                    # 同步 _ARM_REGISTRY 中的 status 到缓存
                    for sn, info in _ARM_REGISTRY.items():
                        if sn in self._arms:
                            self._arms[sn]["status"] = info.get("status", "offline")
                    if self._callback:
                        self._callback(self._arms.copy())

            def request_if_needed(self):
                pass

            def get_cached_arms(self):
                return self._arms.copy()

            def get_arm_names(self):
                return [info.get("name", sn) for sn, info in self._arms.items()]

            def get_arm_info(self, sn: str):
                return self._arms.get(sn, {}).copy()

            def is_online(self, sn: str):
                return self._arms.get(sn, {}).get("status") == "online"

            def destroy(self):
                self._running = False
                _log("ArmsListController（模拟）已销毁")

        reg.ArmsListController = _SimArmsListController
    except Exception as e:
        _log(f"无法导入 register_controller: {e}")

    # ============================================================
    # 2. 注入 image_controller 模拟视频流
    # ============================================================
    try:
        import interfaces.Communication.image_controller as img_ctrl

        _FRAME_CACHE = {}
        _FRAME_COUNTER = {}

        def _generate_frame(arm_id: str):
            w, h = 640, 480
            bars = np.zeros((h, w, 3), dtype=np.uint8)
            colors = [
                (0, 217, 255), (31, 31, 46), (166, 227, 161),
                (249, 226, 175), (243, 139, 168),
            ]
            bw = w // len(colors)
            for i, c in enumerate(colors):
                bars[:, i * bw:(i + 1) * bw] = c
            cnt = _FRAME_COUNTER.get(arm_id, 0) + 1
            _FRAME_COUNTER[arm_id] = cnt
            offset = cnt % w
            cv2.line(bars, (offset, 0), (offset, h), (255, 255, 255), 2)
            cv2.putText(bars, f"Arm: {arm_id}", (20, 40),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
            cv2.putText(bars, f"Mock Frame #{cnt}", (20, 80),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (220, 220, 220), 1, cv2.LINE_AA)
            return bars

        def _latest_frame(arm_id: str, timeout_sec: float = 1.0):
            frame = _generate_frame(arm_id)
            _FRAME_CACHE[arm_id] = frame
            return frame

        img_ctrl.get_latest_frame = _latest_frame

        original_shutdown = img_ctrl.shutdown_all_image_controllers
        def _shutdown_all():
            _log("shutdown_all_image_controllers 被调用（模拟环境无需清理线程）")
            try:
                original_shutdown()
            except Exception:
                pass
        img_ctrl.shutdown_all_image_controllers = _shutdown_all
    except Exception as e:
        _log(f"无法导入 image_controller: {e}")

    # ============================================================
    # 3. 注入 status_controller 模拟全局状态
    # ============================================================
    try:
        import interfaces.Communication.status_controller as st_ctrl

        _SIM_STATUS = {}

        def _make_status(online: bool):
            return {
                "connection": "AVAILABLE" if online else "OFFLINE",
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
                    for info in _ARM_REGISTRY.values():
                        name = info.get("name", "")
                        # 偶尔随机切换在线状态
                        if random.random() < 0.02:
                            current = info.get("status") == "online"
                            info["status"] = "offline" if current else "online"
                            _ONLINE_STATUS[name] = not current
                        online = info.get("status") == "online"
                        _ONLINE_STATUS[name] = online
                        _SIM_STATUS[name] = _make_status(online)
                    time.sleep(1.0)

            def get_all_statuses(self):
                if not _SIM_STATUS:
                    for info in _ARM_REGISTRY.values():
                        name = info.get("name", "")
                        online = info.get("status") == "online"
                        _ONLINE_STATUS[name] = online
                        _SIM_STATUS[name] = _make_status(online)
                return _SIM_STATUS.copy()

            def prepare_controls(self, arms):
                pass

            def publish_control(self, name, code):
                _log(f"模拟状态指令 {name}: {code}")

            def get_arm_status(self, arm_id: str):
                return _SIM_STATUS.get(arm_id, _make_status(False))

            def is_arm_online(self, arm_id: str):
                # 优先从 _ARM_REGISTRY status 字段判断
                for info in _ARM_REGISTRY.values():
                    if info.get("name") == arm_id:
                        return info.get("status") == "online"
                return _ONLINE_STATUS.get(arm_id, False)

            def destroy(self):
                self._running = False

        st_ctrl.GlobalStatusController = _SimGlobalStatusController
    except Exception as e:
        _log(f"无法导入 status_controller: {e}")

    # ============================================================
    # 4. 注入 action_controller 模拟动作下发
    # ============================================================
    try:
        import interfaces.Communication.action_controller as act_ctrl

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
    except Exception as e:
        _log(f"无法导入 action_controller: {e}")

    # ============================================================
    # 5. 注入 gui_registration_controller 模拟 GUI 注册与心跳
    # ============================================================
    try:
        import interfaces.Communication.gui_registration_controller as gui_reg

        class _SimGuiRegistrationController:
            """模拟 GUI 注册控制器：在演示模式下输出心跳日志"""

            def __init__(self, window_id: str = "main_gui_window",
                         on_guide_received=None, on_arm_unavailable=None):
                self.window_id = window_id
                self.on_guide_received = on_guide_received
                self.on_arm_unavailable = on_arm_unavailable
                self._registered = False
                self._heartbeat_count = 0
                self._last_hb_time = time.time()
                self._running = True
                self._thread = threading.Thread(target=self._heartbeat_loop, daemon=True)
                self._thread.start()
                _log(f"GuiRegistrationController（模拟）初始化，window_id={window_id}")
                self._registered = True
                _log(f"[GUI注册] 窗口 [{window_id}] 已向注册中心发送注册报文")

            def _heartbeat_loop(self):
                while self._running:
                    time.sleep(2.5)
                    if self._running:
                        self._heartbeat_count += 1
                        self._last_hb_time = time.time()
                        _log(f"[GUI心跳 #{self._heartbeat_count}] 窗口 [{self.window_id}] 发送心跳报文")

            def get_status(self) -> dict:
                return {
                    "ros_connected": True,
                    "gui_registered": self._registered,
                    "heartbeat_count": self._heartbeat_count,
                    "last_heartbeat": self._last_hb_time,
                    "guides_received": 0,
                    "window_id": self.window_id,
                }

            def destroy(self):
                self._running = False
                _log(f"[GUI注销] 窗口 [{self.window_id}] 已发送注销报文")
                _log("GuiRegistrationController（模拟）已销毁")

        gui_reg.GuiRegistrationController = _SimGuiRegistrationController
    except Exception as e:
        _log(f"无法导入 gui_registration_controller: {e}")


if __name__ == "__main__":
    install_ros_stub()
    _log("可单独测试：直接 import 本模块即可启用桩")
