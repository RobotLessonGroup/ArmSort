# interfaces/status_manager.py
"""
状态管理器模块 (Status Manager Module)

此模块专为后续的 GUI 客户端设计，用于改变指定机械臂的手动状态。
GUI 应用只需导入本模块，并在对应的操作回调中调用相关函数，
即可向指定的 '/{arm_id}/arm_status_control' Topic 发布新的状态数据。
"""

import rclpy
from std_msgs.msg import String
from typing import Dict

# 全局字典，用于缓存各个通道的发布者。
# 避免频繁创建和销毁发布者（ROS 2 频繁重建发布者可能会导致前几条数据丢包）
_publishers_cache: Dict[str, rclpy.publisher.Publisher] = {}

def change_arm_status(node: rclpy.node.Node, arm_id: str, target_status: str) -> bool:
    """
    修改单个设备状态的独立函数（面向函数设计）。
    适合在 GUI 的按钮或滑块等回调函数中直接调用。
    
    :param node: 调用此函数的 ROS 2 节点实例（通常是 GUI 所在的客户端节点）
    :param arm_id: 目标机械臂 ID（例如 'Arm_A'）
    :param target_status: 目标状态代码 (如 '1'~'4') 或状态字符 (如 'ONLINE', 'OFFLINE')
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


class StatusManager:
    """
    状态管理器类（面向对象设计）。
    如果您的 GUI 采用面向对象或类的方式实现，可以实例化此管理类。
    """
    def __init__(self, node: rclpy.node.Node):
        """
        初始化状态管理器。
        
        :param node: 关联的 ROS 2 节点实例。
        """
        self.node = node
        self.publishers: Dict[str, rclpy.publisher.Publisher] = {}
        
        # 定义标准的状态与代号映射关系
        self.status_mapping = {
            "1": "ONLINE",
            "2": "OFFLINE",
            "3": "MAINTENANCE",
            "4": "RECOVERY"
        }

    def get_valid_statuses(self) -> list:
        """获取所有合法的状态字符串列表"""
        return list(self.status_mapping.values())

    def get_valid_codes(self) -> list:
        """获取所有合法的状态代号列表"""
        return list(self.status_mapping.keys())

    def change_status(self, arm_id: str, status: str) -> bool:
        """
        向指定机械臂发布状态变更控制消息。
        
        :param arm_id: 目标机械臂标识（例如 'Arm_A'）
        :param status: 目标状态代码 (如 '1'~'4') 或状态字符 (如 'ONLINE', 'OFFLINE')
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