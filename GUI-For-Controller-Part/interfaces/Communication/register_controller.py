"""
设备注册控制器

提供两种方式获取已注册机械臂列表：
  1. 话题订阅 /registered_arms_list (TRANSIENT_LOCAL QoS)
     - 注册中心每次变更时推送，新订阅者立即获得最新状态
     - 推荐方式：实时更新，无需轮询
  2. 服务调用 /get_registered_arms (std_srvs/srv/Trigger)
     - 主动发起呼叫获取当前列表
     - 回退方式：话题不可用时使用
"""
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, DurabilityPolicy
from std_msgs.msg import String
from std_srvs.srv import Trigger
import json
import threading


# ================================================================
# 话题订阅：实时接收注册中心推送的 /registered_arms_list
# ================================================================

class RegisteredArmsSubscriber(Node):
    """订阅 /registered_arms_list 话题，缓存最新设备列表"""

    def __init__(self, callback_on_update=None):
        super().__init__('gui_registered_arms_subscriber')

        # TRANSIENT_LOCAL: 新订阅者立即收到注册中心保留的最后一条消息
        qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)

        self.sub = self.create_subscription(
            String,
            '/registered_arms_list',
            self._callback,
            qos
        )
        self.latest_arms: dict = {}
        self._external_callback = callback_on_update
        self.get_logger().info("GUI 设备列表订阅者已创建，订阅话题: /registered_arms_list (TRANSIENT_LOCAL)")

    def _callback(self, msg: String):
        try:
            data = json.loads(msg.data)
            self.latest_arms = data
            if self._external_callback:
                self._external_callback(data)
        except json.JSONDecodeError as e:
            self.get_logger().error(f"解析 /registered_arms_list 消息失败: {e}")


class ArmsListController:
    """
    设备列表控制器（供 GUI 层调用）

    后台订阅 /registered_arms_list，实时缓存设备列表。
    用法:
        ctrl = ArmsListController()
        arms = ctrl.get_cached_arms()
        ctrl.destroy()
    """

    def __init__(self, callback_on_update=None):
        if not rclpy.ok():
            rclpy.init()

        self.node = RegisteredArmsSubscriber(callback_on_update)

        self._stop_event = threading.Event()
        self._spin_thread = threading.Thread(target=self._spin_loop, daemon=True)
        self._spin_thread.start()

    def _spin_loop(self):
        executor = rclpy.executors.SingleThreadedExecutor()
        executor.add_node(self.node)
        while rclpy.ok() and not self._stop_event.is_set():
            executor.spin_once(timeout_sec=0.05)
        executor.remove_node(self.node)

    def get_cached_arms(self) -> dict:
        """
        获取缓存的设备列表（由 /registered_arms_list 话题推送）
        :return: {sn: {name, ip, port, model, status, ...}, ...}
        """
        return self.node.latest_arms.copy()

    def get_arm_names(self) -> list:
        """获取已注册机械臂的名称列表"""
        arms = self.node.latest_arms
        return [info.get("name", sn) for sn, info in arms.items()]

    def get_arm_info(self, sn: str) -> dict:
        """获取指定 SN 的机械臂信息"""
        return self.node.latest_arms.get(sn, {}).copy()

    def is_online(self, sn: str) -> bool:
        """根据缓存的 status 字段判断是否在线"""
        info = self.node.latest_arms.get(sn, {})
        return info.get("status") == "online"

    def destroy(self):
        self._stop_event.set()
        if self._spin_thread.is_alive():
            self._spin_thread.join(timeout=1.0)
        self.node.destroy_node()


# ================================================================
# 服务调用：主动向 /get_registered_arms 发起请求（回退方式）
# ================================================================

def get_registered_arms(timeout_sec=2.0, node=None):
    """
    【服务调用】主动呼叫注册中心服务，获取当前已注册的机械臂列表。

    :param timeout_sec: 等待服务的超时时间（秒）
    :param node: 可选，外部传入的已有 ROS 2 节点以复用
    :return: 已注册机械臂信息字典，键为 SN。失败返回 {}
    """
    need_shutdown = False

    if not rclpy.ok():
        rclpy.init()
        need_shutdown = True

    temp_node = node
    if temp_node is None:
        temp_node = Node('register_controller_query_client')

    client = temp_node.create_client(Trigger, '/get_registered_arms')

    if not client.wait_for_service(timeout_sec=timeout_sec):
        temp_node.get_logger().error(
            f"无法连接到注册中心服务 '/get_registered_arms'，超时: {timeout_sec}s"
        )
        if node is None:
            temp_node.destroy_node()
        if need_shutdown:
            rclpy.shutdown()
        return {}

    req = Trigger.Request()
    future = client.call_async(req)
    rclpy.spin_until_future_complete(temp_node, future)

    arms_dict = {}
    try:
        result = future.result()
        if result and result.success:
            arms_dict = json.loads(result.message)
        else:
            temp_node.get_logger().error("注册中心服务返回失败状态")
    except Exception as e:
        temp_node.get_logger().error(f"解析注册中心返回数据失败: {e}")

    if node is None:
        temp_node.destroy_node()
    if need_shutdown:
        rclpy.shutdown()

    return arms_dict


def is_machine_online(name_or_sn: str, timeout_sec=2.0, node=None) -> bool:
    """检查指定机器是否在线（通过服务调用）"""
    arms = get_registered_arms(timeout_sec=timeout_sec, node=node)
    if name_or_sn in arms:
        return arms[name_or_sn].get("status") == "online"
    for info in arms.values():
        if info.get('name') == name_or_sn:
            return info.get("status") == "online"
    return False


def get_machine_details(name_or_sn: str, timeout_sec=2.0, node=None) -> dict:
    """获取指定机器的详细配置信息（通过服务调用）"""
    arms = get_registered_arms(timeout_sec=timeout_sec, node=node)
    if name_or_sn in arms:
        return arms[name_or_sn]
    for info in arms.values():
        if info.get('name') == name_or_sn:
            return info
    return {}
