import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import String

class PlanningMonitorNode(Node):
    def __init__(self):
        super().__init__('planning_monitor_node')
        self.get_logger().info('上层状态监控端已启动，已开启【状态/角度变化监听模式】...')

        # 1. 订阅机械臂当前的真实关节角度 (JointState)
        self.joint_sub = self.create_subscription(
            JointState,
            '/joint_states',
            self.joint_callback,
            10
        )

        # 2. 订阅被控端反馈的通用运行状态 (String)
        self.status_sub = self.create_subscription(
            String,
            '/arm_status',
            self.status_callback,
            10
        )

        # 定义状态英中翻译映射（对应 上线、离线、检修、故障恢复 四个核心状态）
        self.status_translation = {
            "ONLINE": "🟢 上线 [ONLINE]",
            "OFFLINE": "🔴 离线 [OFFLINE]",
            "MAINTENANCE": "🟡 检修 [MAINTENANCE]",
            "RECOVERY": "🔵 故障恢复 [RECOVERY]"
        }

        # =========================================================================
        # 核心设计：用于记录上一次的状态和关节角度，用作变化过滤
        # =========================================================================
        self.last_status = None
        self.last_positions = None

    def joint_callback(self, msg):
        """
        接收关节角度的回调：只有当关节实际发生转动（角度变化）时才进行打印
        """
        try:
            # 弧度转角度公式：rad * 57.2958 (即 180 / pi)，保留两位小数
            angles_deg = [round(pos * 57.2958, 2) for pos in msg.position]
            
            # === 变化检测 ===
            # 如果计算出的角度与上一次记录完全相同（机械臂处于静止），则直接返回，不刷屏
            if angles_deg == self.last_positions:
                return
            
            # 更新上一次的角度记录并打印
            self.last_positions = angles_deg
            self.get_logger().info(f'[实时角度] 关节角度已改变 (度): {angles_deg}')
        except Exception as e:
            self.get_logger().error(f'解析关节角度数据发生错误: {e}')

    def status_callback(self, msg):
        """
        接收状态汇报的回调：只有当机械臂在“上线/离线/检修/故障恢复”之间切换时才打印一次
        """
        try:
            # === 变化检测 ===
            # 如果接收到的状态字符与上一次完全相同，则直接返回，不刷屏
            if msg.data == self.last_status:
                return
            
            # 更新上一次的状态记录并打印
            self.last_status = msg.data
            zh_status = self.status_translation.get(msg.data, msg.data)
            self.get_logger().info(f'[运行状态] 机械臂状态已切换: {zh_status}')
        except Exception as e:
            self.get_logger().error(f'接收或解析硬件状态汇报错误: {e}')


def main(args=None):
    rclpy.init(args=args)
    node = PlanningMonitorNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()