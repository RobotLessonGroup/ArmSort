import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import String
import sys
import threading

class PlanningMonitorNode(Node):
    def __init__(self, arm_id):
        super().__init__('planning_monitor_node')
        self.arm_id = arm_id
        
        # 控制前台打印的开关变量
        self.start_printing_joint = False
        self.start_printing_status = False
        
        # 订阅并行话题
        self.joint_sub = self.create_subscription(
            JointState,
            f'/{self.arm_id}/joint_states',
            self.joint_callback,
            10
        )

        self.status_sub = self.create_subscription(
            String,
            f'/{self.arm_id}/arm_status',
            self.status_callback,
            10
        )

        self.status_translation = {
            "ONLINE": "🟢 上线 [ONLINE]",
            "OFFLINE": "🔴 离线 [OFFLINE]",
            "MAINTENANCE": "🟡 检修 [MAINTENANCE]",
            "RECOVERY": "🔵 故障恢复 [RECOVERY]"
        }

    def joint_callback(self, msg):
        """
        处理关节状态：解析 joint_states 中传输的 on_connect 连接标志
        """
        try:
            # 提取传输的标志位 (1.0 代表 rc=0, 0.0 代表连接失败)
            conn_flag = msg.position[0] if len(msg.position) > 0 else 0.0
            
            is_connected = "ONLINE (MQTT 连接成功, rc=0)" if conn_flag == 1.0 else "OFFLINE (MQTT 连接失败/断开)"
            
            if self.start_printing_joint:
                self.get_logger().info(
                    f'[{self.arm_id} joint_status] 状态数据: {is_connected} | 原始传输标志位: {conn_flag}'
                )
        except Exception as e:
            self.get_logger().error(f'解析 joint_status 失败: {e}')

    def status_callback(self, msg):
        """
        处理运行状态
        """
        try:
            zh_status = self.status_translation.get(msg.data, msg.data)
            if self.start_printing_status:
                self.get_logger().info(f'[{self.arm_id} arm_status] 机械臂状态: {zh_status}')
        except Exception as e:
            self.get_logger().error(f'解析 arm_status 失败: {e}')


def main(args=None):
    rclpy.init(args=args)
    
    try:
        while True:
            # --- 1. 主菜单 ---
            print("\n" + "="*45)
            print("      机械臂监控系统 (主菜单)")
            print("="*45)
            print(" [操作选项]")
            print("  - 输入机械臂 ID 进行连接并打开功能小菜单")
            print("  - 输入 'exit' 或 'q' 退出程序")
            print("-" * 45)
            
            target_arm_id = input("请输入要监控的机械臂 ID >> ").strip()
            
            if target_arm_id.lower() in ['exit', 'q']:
                print("\n程序正在退出...")
                break
            
            if not target_arm_id:
                print("⚠️ 警告：机械臂 ID 不能为空！")
                continue

            # 实例化特定机械臂的监控节点
            node = PlanningMonitorNode(target_arm_id)
            
            # 使用后台线程开启 ROS 2 回调监听，彻底避免阻塞终端输入
            spin_thread = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
            spin_thread.start()

            # --- 2. 交互式小菜单 ---
            while True:
                print(f"\n================ [{target_arm_id}] 监控小菜单 ================")
                print(" [1] 实时查看 joint_status (连接状态与标志数据)")
                print(" [2] 实时查看 arm_status (机械臂运行状态)")
                print(" [3] 返回主菜单 (切换其他机械臂)")
                print("==========================================================")
                
                choice = input("请选择操作序号 >> ").strip()
                
                if choice == '1':
                    node.start_printing_joint = True
                    input("\n>>> 正在输出实时数据，按下 [回车键] 停止并返回小菜单 >>\n")
                    node.start_printing_joint = False
                elif choice == '2':
                    node.start_printing_status = True
                    input("\n>>> 正在输出实时数据，按下 [回车键] 停止并返回小菜单 >>\n")
                    node.start_printing_status = False
                elif choice == '3':
                    print(f"\n正在断开对 [{target_arm_id}] 的监听，准备返回主菜单...")
                    break
                else:
                    print("⚠️ 输入错误，请输入 1、2 或 3。")

            # 退出小菜单后，销毁节点
            node.destroy_node()

    except Exception as e:
        print(f"程序运行中断: {e}")
    finally:
        if rclpy.ok():
            rclpy.shutdown()

if __name__ == '__main__':
    main()