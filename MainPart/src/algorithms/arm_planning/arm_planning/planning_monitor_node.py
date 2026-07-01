import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import String
import sys

class PlanningMonitorNode(Node):
    def __init__(self, arm_id):
        super().__init__('planning_monitor_node')
        self.arm_id = arm_id
        
        # 1. 动态拼接话题：/{arm_id}/joint_states
        self.joint_sub = self.create_subscription(
            JointState,
            f'/{self.arm_id}/joint_states',
            self.joint_callback,
            10
        )

        # 2. 动态拼接话题：/{arm_id}/arm_status
        self.status_sub = self.create_subscription(
            String,
            f'/{self.arm_id}/arm_status',
            self.status_callback,
            10
        )

        # 状态翻译映射
        self.status_translation = {
            "ONLINE": "🟢 上线 [ONLINE]",
            "OFFLINE": "🔴 离线 [OFFLINE]",
            "MAINTENANCE": "🟡 检修 [MAINTENANCE]",
            "RECOVERY": "🔵 故障恢复 [RECOVERY]"
        }

        # 用于过滤重复数据的变量
        self.last_status = None
        self.last_positions = None

        self.get_logger().info(f'成功进入监控模式！当前监听对象: {self.arm_id}')
        self.get_logger().info(f'正在监听话题: /{self.arm_id}/joint_states 及 /{self.arm_id}/arm_status')

    def joint_callback(self, msg):
        """
        接收关节角度的回调：只有当角度发生变化时才打印
        """
        try:
            # 将弧度转为角度并保留两位小数
            angles_deg = [round(pos * 57.2958, 2) for pos in msg.position]
            
            # 变化过滤：如果和上次角度一致，则不打印
            if angles_deg == self.last_positions:
                return
            
            self.last_positions = angles_deg
            self.get_logger().info(f'[{self.arm_id} 实时角度] 变化: {angles_deg}')
        except Exception as e:
            self.get_logger().error(f'解析角度数据失败: {e}')

    def status_callback(self, msg):
        """
        接收状态的回调：只有当状态发生切换时才打印
        """
        try:
            # 变化过滤：如果和上次状态一致，则不打印
            if msg.data == self.last_status:
                return
            
            self.last_status = msg.data
            zh_status = self.status_translation.get(msg.data, msg.data)
            self.get_logger().info(f'[{self.arm_id} 运行状态] 切换为: {zh_status}')
        except Exception as e:
            self.get_logger().error(f'接收状态汇报错误: {e}')


def main(args=None):
    # --- 手动输入机械臂 ID ---
    print("\n" + "="*40)
    print("      机械臂状态监控端 (测试模式)")
    print("="*40)
    target_arm_id = input("请输入要监控的机械臂 ID (例如: arm_01) >> ").strip()
    
    if not target_arm_id:
        print("错误：机械臂 ID 不能为空！")
        return

    rclpy.init(args=args)
    
    # 实例化节点并传入手动输入的 ID
    node = PlanningMonitorNode(target_arm_id)
    
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        print("\n监控已停止。")
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()