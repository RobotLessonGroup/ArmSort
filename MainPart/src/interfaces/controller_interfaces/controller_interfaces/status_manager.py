"""
状态管理器模块 (Status Manager Module)

此模块专为后续的 GUI 客户端设计，用于改变或查询指定机械臂的状态。
GUI 应用只需导入本模块，并在对应的操作回调中调用相关函数，
即可向指定的 '/{arm_id}/arm_status_control' Topic 发布新的状态数据（包含急停 Stop 指令），
或者通过调用 '/{arm_id}/get_arm_status' Service 主动获取当前状态。
"""

import rclpy
from std_msgs.msg import String
from std_srvs.srv import Trigger  # 导入标准触发服务类型用于获取状态
from typing import Dict, List
import time

# 全局字典，用于缓存各个通道的发布者。
# 避免频繁创建和销毁发布者（ROS 2 频繁重建发布者可能会导致前几条数据丢包）
_publishers_cache: Dict[str, rclpy.publisher.Publisher] = {}
_clients_cache: Dict[str, rclpy.client.Client] = {}  # 全局客户端缓存


def change_arm_status(node: rclpy.node.Node, arm_id: str, target_status: str) -> bool:
    """
    修改单个设备状态的独立函数（面向函数设计）。
    适合在 GUI 的按钮或滑块等回调函数中直接调用。
    
    :param node: 调用此函数的 ROS 2 节点实例（通常是 GUI 所在的客户端节点）
    :param arm_id: 目标机械臂 ID（例如 'Arm_A'）
    :param target_status: 目标状态代码 (如 '1'~'5')，状态字符 (如 'AVAILABLE', 'BUSY')，或 'Stop' (急停)
    :return: 发布成功返回 True，失败返回 False
    """
    if not node:
        print("[StatusManager Error] 未提供有效的 ROS 2 节点实例。")
        return False

    if not arm_id:
        node.get_logger().error("StatusManager: 机械臂 ID 不能为空。")
        return False

    topic_name = f'/{arm_id}/arm_status_control'
    
    try:
        # 如果缓存中不存在该 Topic 的发布者，则进行创建
        if topic_name not in _publishers_cache:
            _publishers_cache[topic_name] = node.create_publisher(String, topic_name, 10)
            
        pub = _publishers_cache[topic_name]
        
        msg = String()
        msg.data = str(target_status).strip()
        pub.publish(msg)
        
        node.get_logger().info(f"[GUI 状态管理器] 已发送状态控制指令 -> {topic_name}: {target_status}")
        return True
    except Exception as e:
        if hasattr(node, 'get_logger'):
            node.get_logger().error(f"StatusManager: 状态指令发送失败: {e}")
        else:
            print(f"[StatusManager Error] 状态指令发送失败: {e}")
        return False


def emergency_stop_arm(node: rclpy.node.Node, arm_id: str) -> bool:
    """
    【急停专用函数】向指定机械臂发布 'Stop' 急停控制消息（面向函数设计）。
    
    :param node: 调用此函数的 ROS 2 节点实例
    :param arm_id: 目标机械臂 ID
    :return: 急停指令发布成功返回 True，失败返回 False
    """
    return change_arm_status(node, arm_id, "Stop")


def get_arm_status(node: rclpy.node.Node, arm_id: str, timeout_sec: float = 1.0) -> str:
    """
    获取单个设备状态的独立函数（面向函数设计）。
    通过调用 '/{arm_id}/get_arm_status' 服务获取当前状态字。
    
    注意：此函数使用轮询机制等待后台 spin 线程刷新响应，适合配合多线程运行环境（如 GUI 带有 spin 后台线程）使用。
    
    :param node: 调用此函数的 ROS 2 节点实例
    :param arm_id: 目标机械臂 ID（例如 'Arm_A'）
    :param timeout_sec: 服务响应超时时间（秒）
    :return: 成功返回状态字符串（如 'AVAILABLE', 'BUSY', 'Stop'），失败或超时返回空字符串 ""
    """
    if not node:
        print("[StatusManager Error] 未提供有效的 ROS 2 节点实例。")
        return ""

    if not arm_id:
        node.get_logger().error("StatusManager: 机械臂 ID 不能为空。")
        return ""

    service_name = f'/{arm_id}/get_arm_status'
    
    try:
        if service_name not in _clients_cache:
            _clients_cache[service_name] = node.create_client(Trigger, service_name)
            
        client = _clients_cache[service_name]
        
        # 等待服务上线
        if not client.wait_for_service(timeout_sec=timeout_sec):
            node.get_logger().warn(f"StatusManager: 状态获取服务 {service_name} 未就绪。")
            return ""
            
        request = Trigger.Request()
        future = client.call_async(request)
        
        # 配合后台 spin 线程轮询响应状态
        start_time = time.time()
        while not future.done():
            time.sleep(0.01)
            if time.time() - start_time > timeout_sec:
                node.get_logger().error(f"StatusManager: 获取状态服务请求超时 ({service_name})")
                return ""
                
        response = future.result()
        if response.success:
            return response.message
        else:
            node.get_logger().error(f"StatusManager: 获取状态服务返回失败: {response.message}")
            return ""
    except Exception as e:
        if hasattr(node, 'get_logger'):
            node.get_logger().error(f"StatusManager: 状态获取服务异常: {e}")
        else:
            print(f"[StatusManager Error] 状态获取服务异常: {e}")
        return ""


class StatusManager:
    """
    状态管理器类（面向对象设计）。
    如果您的 GUI 采用面向对象或类的方式实现，可以实例化此管理类。
    """
    def __init__(self, node: rclpy.node.Node):
        """
        初始化状态管理器。
        
        :param node: 关联 of ROS 2 节点实例。
        """
        self.node = node
        self.publishers: Dict[str, rclpy.publisher.Publisher] = {}
        self.clients: Dict[str, rclpy.client.Client] = {}  # 实例级别的客户端缓存
        
        # 定义标准的状态与代号映射关系（公开状态，供 GUI 生成对应交互组件）
        self.status_mapping = {
            "1": "AVAILABLE",
            "2": "OFFLINE",
            "3": "MAINTENANCE",
            "4": "RECOVERY"
        }

        # 定义隐藏或特殊指令状态（不直接在 GUI 标准下拉菜单中公开）
        self._hidden_status_mapping = {
            "5": "BUSY",
            "Stop": "Stop"  # 额外记录急停状态映射
        }

    def get_valid_statuses(self, include_hidden: bool = False) -> List[str]:
        """
        获取合法的状态字符串列表。
        
        :param include_hidden: 是否包含隐藏状态（例如 'BUSY', 'Stop'）。默认不包含。
        :return: 状态字符串列表。
        """
        statuses = list(self.status_mapping.values())
        if include_hidden:
            statuses.extend(self._hidden_status_mapping.values())
        return statuses

    def get_valid_codes(self, include_hidden: bool = False) -> List[str]:
        """
        获取合法的状态代号列表。
        
        :param include_hidden: 是否包含隐藏状态代号（例如 '5', 'Stop'）。默认不包含。
        :return: 状态代号列表。
        """
        codes = list(self.status_mapping.keys())
        if include_hidden:
            codes.extend(self._hidden_status_mapping.keys())
        return codes

    def change_status(self, arm_id: str, status: str) -> bool:
        """
        向指定机械臂发布状态变更控制消息。
        
        :param arm_id: 目标机械臂标识（例如 'Arm_A'）
        :param status: 目标状态代码 (如 '1'~'5')，状态字符 (如 'AVAILABLE', 'BUSY')，或 'Stop' (急停)
        :return: 发布成功返回 True，失败返回 False
        """
        if not arm_id:
            self.node.get_logger().warn("StatusManager: 无效的机械臂 ID。")
            return False

        topic_name = f'/{arm_id}/arm_status_control'

        # 在实例内部维护和复用发布者，避免多次创建
        if topic_name not in self.publishers:
            self.publishers[topic_name] = self.node.create_publisher(String, topic_name, 10)

        try:
            msg = String()
            msg.data = str(status).strip()
            self.publishers[topic_name].publish(msg)
            self.node.get_logger().info(
                f"[GUI 状态管理器] 实例指令下发 -> {topic_name}: {msg.data}"
            )
            return True
        except Exception as e:
            self.node.get_logger().error(f"StatusManager: 实例指令下发失败 {topic_name}: {e}")
            return False

    def emergency_stop(self, arm_id: str) -> bool:
        """
        【急停专用方法】向指定机械臂发送急停 'Stop' 指令（面向对象设计）。
        
        :param arm_id: 目标机械臂 ID
        :return: 指令下发成功返回 True，失败返回 False
        """
        return self.change_status(arm_id, "Stop")

    def get_status(self, arm_id: str, timeout_sec: float = 1.0) -> str:
        """
        主动获取指定机械臂的当前状态（同步调用设计，配合后台 spin 线程使用）。
        
        :param arm_id: 目标机械臂 ID（例如 'Arm_A'）
        :param timeout_sec: 服务响应超时时间（秒）
        :return: 成功返回解析后的状态字符串（如 'AVAILABLE', 'BUSY', 'Stop'），失败返回空字符串 ""
        """
        if not arm_id:
            self.node.get_logger().warn("StatusManager: 无效的机械臂 ID。")
            return ""

        service_name = f'/{arm_id}/get_arm_status'

        # 复用缓存中的客户端，避免重复创建
        if service_name not in self.clients:
            self.clients[service_name] = self.node.create_client(Trigger, service_name)

        client = self.clients[service_name]

        try:
            # 检查并等待服务端上线
            if not client.wait_for_service(timeout_sec=timeout_sec):
                self.node.get_logger().warn(f"StatusManager: 获取状态服务 {service_name} 未就绪或不在线")
                return ""

            request = Trigger.Request()
            future = client.call_async(request)

            # 轮询等待未来（Future）状态完成
            # 由于 GUI 中有独立的 ROS 后台 spin 线程在运行，Future 的数据会在收到响应时被自动写入
            start_time = time.time()
            while not future.done():
                time.sleep(0.01)
                if time.time() - start_time > timeout_sec:
                    self.node.get_logger().error(f"StatusManager: 获取状态服务请求超时 {service_name}")
                    return ""

            response = future.result()
            if response.success:
                return response.message
            else:
                self.node.get_logger().error(f"StatusManager: 获取状态失败: {response.message}")
                return ""
        except Exception as e:
            self.node.get_logger().error(f"StatusManager: 主动获取状态发生异常 {service_name}: {e}")
            return ""