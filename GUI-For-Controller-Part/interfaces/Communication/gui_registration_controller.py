"""
GUI 注册与心跳控制器

对应 MainPart 中 planning_register_node.py 的 GUI 管理机制：
  - 启动时向 /gui_status 发送注册报文
  - 后台每 2.5 秒发送一次心跳报文保持活跃（ping 节点看门狗阈值 5.0s）
  - 订阅 /gui_registration_guide，收到未配置设备的引导后自动 ACK
  - 关闭时发送注销报文

ROS 2 话题:
  发布: /gui_status          — {"action": "register"|"heartbeat"|"unregister", "window_id": "main_gui_window"}
  订阅: /gui_registration_guide — 注册中心发出的未配置设备引导
  发布: /gui_registration_ack   — {"serial_no": "xxx"} 确认收到引导
"""
import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import json
import threading
import time


class GuiRegistrationNode(Node):
    """GUI 注册节点：负责心跳维护和引导应答"""

    def __init__(self, window_id: str = "main_gui_window",
                 on_guide_received=None, on_arm_unavailable=None):
        super().__init__('gui_registration_node')
        self.window_id = window_id
        self._on_guide_received = on_guide_received
        self._on_arm_unavailable = on_arm_unavailable
        self.get_logger().info(f"GUI 注册节点启动，窗口ID: {window_id}")

        # ---- 发布者 ----
        # /gui_status: 注册 / 心跳 / 注销
        self.gui_status_pub = self.create_publisher(String, '/gui_status', 10)
        # /gui_registration_ack: 引导应答
        self.gui_ack_pub = self.create_publisher(String, '/gui_registration_ack', 10)

        # ---- 订阅者 ----
        # /gui_registration_guide: 注册中心对未配置设备的引导
        self.gui_guide_sub = self.create_subscription(
            String,
            '/gui_registration_guide',
            self.gui_guide_callback,
            10
        )
        # /arm_unavailable_alert: 机械臂不可用告警 → 任务重分配
        self.arm_unavailable_sub = self.create_subscription(
            String,
            '/arm_unavailable_alert',
            self.arm_unavailable_callback,
            10
        )

        # 记录已 ACK 的引导（避免重复应答）
        self._acked_serials = set()
        # 记录已处理的告警（避免重复弹窗）
        self._alerted_serials = set()

    def send_registration(self):
        """发送 GUI 注册报文"""
        msg = String()
        msg.data = json.dumps({"action": "register", "window_id": self.window_id})
        self.gui_status_pub.publish(msg)
        self.get_logger().info(f"GUI 窗体注册: window_id={self.window_id}")

    def send_heartbeat(self):
        """发送心跳报文"""
        msg = String()
        msg.data = json.dumps({"action": "heartbeat", "window_id": self.window_id})
        self.gui_status_pub.publish(msg)

    def send_unregister(self):
        """发送注销报文"""
        msg = String()
        msg.data = json.dumps({"action": "unregister", "window_id": self.window_id})
        self.gui_status_pub.publish(msg)
        self.get_logger().info(f"GUI 窗体注销: window_id={self.window_id}")

    def gui_guide_callback(self, msg):
        """
        接收注册中心发来的未配置设备引导，立即回复 ACK
        消息格式: {"serial_no": "xxx", "name": "...", "ip": "...", ...}
        """
        try:
            data = json.loads(msg.data)
            sn = data.get("serial_no")
            if not sn:
                return

            # 避免对同一设备重复 ACK
            if sn in self._acked_serials:
                return
            self._acked_serials.add(sn)

            # 立即向注册中心回复 ACK，告知 GUI 已收到引导请求
            ack_msg = String()
            ack_msg.data = json.dumps({"serial_no": sn})
            self.gui_ack_pub.publish(ack_msg)

            # 调用外部回调（如弹出分配任务窗口）
            if self._on_guide_received:
                try:
                    self._on_guide_received(data)
                except Exception as cb_err:
                    self.get_logger().error(f"外部引导回调异常: {cb_err}")

            self.get_logger().info(
                f"GUI 已接收并应答 SN={sn} 的注册引导 "
                f"(name={data.get('name', 'unknown')}, ip={data.get('ip', 'N/A')})"
            )
        except json.JSONDecodeError as e:
            self.get_logger().error(f"解析注册引导报文 JSON 失败: {e}")
        except Exception as e:
            self.get_logger().error(f"处理注册引导消息异常: {e}")

    def arm_unavailable_callback(self, msg):
        """
        接收机械臂不可用告警，转发给外部回调。
        消息格式: {"name":"Arm_A","serial_no":"Arm_A","status":"unavailable",
                   "action_required":"reassign_tasks","message":"..."}
        """
        try:
            data = json.loads(msg.data)
            name = data.get("name", "")
            sn = data.get("serial_no", "")

            if not name:
                return

            # 避免重复弹窗
            if sn in self._alerted_serials:
                return
            self._alerted_serials.add(sn)

            self.get_logger().warn(
                f"收到机械臂不可用告警: {name} (SN: {sn}) — {data.get('message', '')}"
            )

            if self._on_arm_unavailable:
                try:
                    self._on_arm_unavailable(data)
                except Exception as cb_err:
                    self.get_logger().error(f"外部不可用告警回调异常: {cb_err}")
        except json.JSONDecodeError as e:
            self.get_logger().error(f"解析 arm_unavailable_alert 报文 JSON 失败: {e}")
        except Exception as e:
            self.get_logger().error(f"处理 arm_unavailable_alert 异常: {e}")

    def clear_alert(self, serial_no: str):
        """清除告警记录，允许同一设备再次触发弹窗"""
        self._alerted_serials.discard(serial_no)


class GuiRegistrationController:
    """
    GUI 注册控制器（供 GUI 层调用的接口包装器）

    用法:
        ctrl = GuiRegistrationController()
        # 后台自动注册 + 心跳

        # 查询状态
        status = ctrl.get_status()

        # 关闭时
        ctrl.destroy()
    """

    def __init__(self, window_id: str = "main_gui_window",
                 on_guide_received=None, on_arm_unavailable=None):
        """
        :param window_id: GUI 窗口标识
        :param on_guide_received: 可选回调，收到注册引导时调用
        :param on_arm_unavailable: 可选回调，收到不可用告警时调用
        """
        # 确保 rclpy 就绪
        if not rclpy.ok():
            rclpy.init()

        self.window_id = window_id
        self.on_guide_received = on_guide_received
        self.on_arm_unavailable = on_arm_unavailable

        # 状态
        self._registered = False
        self._last_heartbeat_time = 0.0
        self._heartbeat_count = 0
        self._guide_count = 0
        self._latest_guide_devices = []  # 最近收到的引导设备列表

        # 创建节点，传入回调
        self.node = GuiRegistrationNode(
            window_id,
            on_guide_received=self._on_guide,
            on_arm_unavailable=self._on_arm_unavailable_internal)

        # 后台线程
        self._stop_event = threading.Event()
        self._spin_thread = threading.Thread(target=self._spin_loop, daemon=True)
        self._spin_thread.start()

        # 发送首次注册（等一小段时间让 DDS 就绪）
        time.sleep(0.3)
        self._send_registration()

    def _spin_loop(self):
        """后台 spin + 心跳定时器"""
        executor = rclpy.executors.SingleThreadedExecutor()
        executor.add_node(self.node)

        last_heartbeat = 0.0
        while rclpy.ok() and not self._stop_event.is_set():
            executor.spin_once(timeout_sec=0.1)
            now = time.time()
            # 每 2.5 秒发送一次心跳（ping 节点看门狗阈值为 5.0 秒，2.5s 保证两次机会）
            if now - last_heartbeat >= 2.5:
                try:
                    self.node.send_heartbeat()
                    self._heartbeat_count += 1
                    self._last_heartbeat_time = now
                    self._registered = True
                except Exception:
                    pass
                last_heartbeat = now

        executor.remove_node(self.node)

    def _on_guide(self, device_info: dict):
        """ROS 线程收到引导 → 转发给外部回调"""
        self._guide_count += 1
        self._latest_guide_devices.append(device_info)
        if self.on_guide_received:
            try:
                self.on_guide_received(device_info)
            except Exception as e:
                print(f"[GuiRegistrationController] 外部回调异常: {e}")

    def _on_arm_unavailable_internal(self, alert_data: dict):
        """ROS 线程收到不可用告警 → 转发给外部回调"""
        if self.on_arm_unavailable:
            try:
                self.on_arm_unavailable(alert_data)
            except Exception as e:
                print(f"[GuiRegistrationController] 不可用告警回调异常: {e}")

    def clear_arm_alert(self, serial_no: str):
        """清除告警记录，允许同一设备再次弹窗"""
        self.node.clear_alert(serial_no)

    def _send_registration(self):
        """发送注册报文"""
        try:
            self.node.send_registration()
            self._registered = True
        except Exception as e:
            print(f"[GuiRegistrationController] 注册发送失败: {e}")

    def get_status(self) -> dict:
        """
        获取当前 GUI 连接状态

        :return: {
            "ros_connected": bool,       # ROS 2 是否已连接/初始化
            "gui_registered": bool,      # GUI 是否已向注册中心登记
            "heartbeat_count": int,      # 累计心跳次数
            "last_heartbeat": float,     # 上次心跳时间戳
            "guides_received": int,      # 累计收到的引导数
            "window_id": str,           # 当前窗口 ID
        }
        """
        return {
            "ros_connected": rclpy.ok(),
            "gui_registered": self._registered,
            "heartbeat_count": self._heartbeat_count,
            "last_heartbeat": self._last_heartbeat_time,
            "guides_received": self._guide_count,
            "window_id": self.window_id,
        }

    def destroy(self):
        """关闭 GUI 前调用：发送注销 + 清理线程"""
        # 发送注销报文
        try:
            self.node.send_unregister()
        except Exception:
            pass
        # 停止后台线程
        self._stop_event.set()
        if self._spin_thread.is_alive():
            self._spin_thread.join(timeout=2.0)
        # 销毁节点
        try:
            self.node.destroy_node()
        except Exception:
            pass
