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
import time
from .executor import GuiExecutor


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
        self.received_snapshot = False
        self.pending = None
        self.fallback = self.create_client(Trigger, '/get_registered_arms')
        self._external_callback = callback_on_update
        self.get_logger().info("GUI 设备列表订阅者已创建，订阅话题: /registered_arms_list (TRANSIENT_LOCAL)")

    def _callback(self, msg: String):
        try:
            data = json.loads(msg.data)
            if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
                return
            self.received_snapshot = True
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

        self._runner = GuiExecutor.attach(self.node)

    def request_if_needed(self):
        """优先使用保留的注册表，包括合法的空表。服务回退不阻塞 Qt。"""
        node = self.node
        if node.received_snapshot and node.count_publishers('/registered_arms_list'):
            return
        node.received_snapshot = False
        if not node.fallback.service_is_ready():
            return
        if node.pending is not None and not node.pending.done():
            if time.monotonic() < node.deadline:
                return
            node.pending.cancel()
        node.deadline = time.monotonic() + 3.0
        node.pending = node.fallback.call_async(Trigger.Request())

        def update(future):
            if node.received_snapshot or future.cancelled() or future is not node.pending:
                return
            try:
                response = future.result()
                if response.success:
                    data = json.loads(response.message)
                    if (isinstance(data, dict) and not node.received_snapshot
                            and all(isinstance(v, dict) for v in data.values())):
                        node.latest_arms = data
                        if node._external_callback:
                            node._external_callback(data)
            except Exception as exc:
                node.get_logger().warn(f"注册表服务回退失败: {exc}")

        node.pending.add_done_callback(update)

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
        self._runner.detach(self.node)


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
    rclpy.spin_until_future_complete(temp_node, future, timeout_sec=timeout_sec)
    if not future.done():
        future.cancel()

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
