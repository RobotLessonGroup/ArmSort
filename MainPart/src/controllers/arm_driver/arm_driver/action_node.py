import rclpy
from rclpy.node import Node
from rclpy.action import ActionServer  # 导入 Action 服务端库
import time
import sys

# 导入你之前编译好的整型 Action 接口
# 注意：如果你的接口功能包不叫 arm_interfaces，请修改为对应的名字
from arm_interfaces.action import ArmCommand 

# 从您的 arm_sdk 包中导入 MQTT 客户端类和动作类
from arm_sdk.hqyj_mqtt import MQTTClient
from arm_sdk.action_pack import ArmActionPack

class ArmControlNode(Node):
    def __init__(self):
        super().__init__('arm_control_node')
        self.get_logger().info('机械臂控制服务端启动中...')

        # ===================================================
        # 1. 物理机械臂客户端连接初始化
        # ===================================================
        self.mqtt_client = MQTTClient("127.0.0.1", 1883, "state", "control")
        if hasattr(self.mqtt_client, 'connect'):
            self.mqtt_client.connect()
        # ===================================================

        # 2. 将原先的话题订阅，升级为 Action 服务端（Action Server）
        # 参数：自身节点，Action 接口类型，服务名，执行回调函数
        self._action_server = ActionServer(
            self,
            ArmCommand,
            'execute_arm_motion',
            self.execute_callback
        )
        
        # 3. 初始化控制指令到类方法的映射字典（全部改用整型数字）
        self.command_map = {
            9: ArmActionPack.restore_initial_state,        # 原先的 "init"
            10: ArmActionPack.bow,                         # 原先的 "bow"
            0: ArmActionPack.standby_and_release_claw,     # 原先的 "0"
            1: ArmActionPack.pick_up_from_position_1,     # 原先的 "1"
            2: ArmActionPack.pick_up_from_position_2,     # 原先的 "2"
            3: ArmActionPack.pick_up_from_position_3,     # 原先的 "3"
            4: ArmActionPack.pick_up_from_position_4,     # 原先的 "4"
            5: ArmActionPack.place_at_position_5,         # 原先的 "5"
            6: ArmActionPack.place_at_position_6,         # 原先的 "6"
            7: ArmActionPack.place_at_position_7,         # 原先的 "7"
            8: ArmActionPack.place_at_position_8,         # 原先的 "8"
        }
        self.get_logger().info('Action 服务端已就绪，正在等待客户端整型指令目标...')

    def execute_callback(self, goal_handle):
        """
        处理来自 ActionClient 的执行目标请求
        """
        # 读取整型目标代号
        command_id = goal_handle.request.command
        self.get_logger().info(f'收到 Action 运动目标，指令代号: {command_id}')
        
        # 准备 Feedback 反馈数据
        feedback_msg = ArmCommand.Feedback()
        
        # 匹配对应封装好的物理控制类方法
        action = self.command_map.get(command_id)
        
        success = False
        error_code = 0 # 0 代表执行无异常

        if action:
            try:
                # 动作启动前发布反馈，例如：状态码 101 代表“开始执行物理硬件动作”
                feedback_msg.status = 101
                goal_handle.publish_feedback(feedback_msg)
                
                self.get_logger().info(f'正在执行物理动作方法: {action.__name__}')
                
                # 直接调用动作并将 self.mqtt_client 实例作为参数传递（此步为物理阻塞动作，直至到位）
                action(self.mqtt_client)
                time.sleep(0.8)  # 确保动作完成后再发送反馈，避免过早返回
                
                # 动作完成后发布反馈，例如：状态码 200 代表“物理动作已经执行完毕”
                feedback_msg.status = 200
                goal_handle.publish_feedback(feedback_msg)
                
                success = True
                error_code = 0
            except Exception as e:
                self.get_logger().error(f'执行机械臂物理动作发生异常: {e}')
                success = False
                error_code = 400  # 400 代码通常表示物理层/硬件驱动异常
        else:
            self.get_logger().warn(f'收到未知的 Action 目标指令代号: {command_id}')
            success = False
            error_code = 404  # 404 代码表示目标指令未找到

        # 设置目标状态机的最终状态
        if success:
            goal_handle.succeed()
            self.get_logger().info('动作成功执行完毕，设置 Action 状态为：Succeed')
        else:
            goal_handle.abort()
            self.get_logger().error('动作执行失败，设置 Action 状态为：Abort')

        # 返回最终的结果体
        result = ArmCommand.Result()
        result.success = success
        result.error_code = error_code
        return result

    def destroy_node(self):
        self.get_logger().info('正在关闭控制服务端节点...')
        if hasattr(self.mqtt_client, 'disconnect'):
            self.mqtt_client.disconnect()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = ArmControlNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()