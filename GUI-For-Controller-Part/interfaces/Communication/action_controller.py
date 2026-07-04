import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import time

"""
ROS2 控制器客户端类

主要功能：
1. 初始化 ROS2 节点（可复用外部节点）
2. 创建发布者，向 /planning_command 话题发送动作指令
3. 提供 send_command 方法，方便外部调用发送动作
"""
class ActionController:
    def __init__(self, node=None, node_name='action_controller_client'):
        # 1. 确保 rclpy 已经初始化
        if not rclpy.ok():
            rclpy.init()
        
        # 2. 如果传入了外部已有的 Node，则复用它；否则自己创建一个新的 Node
        if node is not None:
            self.node = node
            self._external_node = True
        else:
            self.node = Node(node_name)
            self._external_node = False

        # 3. 创建发布者
        self.publisher = self.node.create_publisher(String, '/planning_command', 10)
        
        # 4. 给予 DDS 发现机制短暂的建立连接时间（防止首次发布丢失）
        time.sleep(0.5)

    def send_command(self, command: str, robot_name: str = None):
        """
        核心调用函数：发送控制指令
        :param command: 动作代号（如 'bow', 'init', '0'~'8'）
        :param robot_name: 机器人名称（可选，若不传则 PlanningControlNode 会分发给 default_arm）

        当你要发送多条动作时，建议使用此类的实例化对象，保持长连接状态。
        最好多使用 send_command() 方法，而不是直接调用 send_quick_command()，因为后者每次都会初始化和销毁节点，效率较低。
        """
        msg = String()
        if robot_name:
            msg.data = f"{robot_name} {command}"
        else:
            msg.data = command
            
        self.publisher.publish(msg)
        self.node.get_logger().info(f"已成功发送话题指令: '{msg.data}'")

    def destroy(self):
        """
        清理资源
        """
        if not self._external_node:
            self.node.destroy_node()

def send_quick_command(command: str, robot_name: str = None):
    """
    火发即回（Fire-and-Forget）函数：适合仅需要发送单条指令即退出的轻量化脚本。
    """
    need_shutdown = False
    if not rclpy.ok():
        rclpy.init()
        need_shutdown = True
        
    # 创建一个临时节点
    temp_node = Node('temp_action_controller')
    pub = temp_node.create_publisher(String, '/planning_command', 10)
    
    # 【必须】：等待 DDS 网络匹配（连接建立）
    time.sleep(0.5)
    
    msg = String()
    if robot_name:
        msg.data = f"{robot_name} {command}"
    else:
        msg.data = command
        
    pub.publish(msg)
    temp_node.get_logger().info(f"[单次发送] 已发出指令: '{msg.data}'")
    
    # 销毁临时资源
    temp_node.destroy_node()
    if need_shutdown:
        rclpy.shutdown()