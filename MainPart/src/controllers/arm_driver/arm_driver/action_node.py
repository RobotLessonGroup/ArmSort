import rclpy
from rclpy.node import Node
from rclpy.action import ActionServer  
from rclpy.executors import MultiThreadedExecutor  # 引入多线程执行器
from rclpy.callback_groups import ReentrantCallbackGroup  # 引入并发回调组
import time
import sys
import inspect  

from arm_interfaces.action import ArmCommand  
from arm_sdk.hqyj_mqtt import MQTTClient
from arm_sdk.action_pack import ArmActionPack
from arm_sdk.arm_info import get_arm_info

class ArmControlNode(Node):
    def __init__(self):
        super().__init__('arm_control_node')
        self.get_logger().info('机械臂控制服务端启动中...')

        # 使用可重入回调组，允许 Action 服务端并发处理请求
        self.callback_group = ReentrantCallbackGroup()

        # ===================================================
        # 1. 尝试从本地读取配置作为参数默认值
        # ===================================================
        try:
            config = get_arm_info()
            self.get_logger().info('成功读取并解析本地 .smartarm/arm_info.yml 配置文件。')
            
            normal_info = config.get('normal', {})
            default_name = normal_info.get('name', 'default_arm')
            
            self.get_logger().info(
                f"本机硬件信息 -> 名称: {default_name} | "
                f"序列号: {normal_info.get('serial_no', 'unknown_sn')} | "
                f"出厂日期: {normal_info.get('production_date', 'unknown_date')} | "
                f"型号: {normal_info.get('types_of_robotic_arms', 'unknown_type')}"
            )
            
            mqtt_info = config.get('mqtt', {})
            default_ip = mqtt_info.get('ip', '127.0.0.1')
            default_port = mqtt_info.get('port', 1883)
            default_state_topic = mqtt_info.get('state_topic', f'state')
            default_control_topic = mqtt_info.get('control_topic', f'control')

        except Exception as e:
            self.get_logger().warn(f'未能在本地读取到有效的配置文件 ({e})，将使用系统内置默认值。')
            default_name = 'default_arm'
            default_ip = '127.0.0.1'
            default_port = 1883
            default_state_topic = 'state'
            default_control_topic = 'control'

        # ===================================================
        # 2. 声明并获取 ROS 2 参数
        # ===================================================
        self.declare_parameter('robot_name', default_name)
        self.robot_name = self.get_parameter('robot_name').get_parameter_value().string_value

        self.declare_parameter('mqtt_ip', default_ip)
        self.declare_parameter('mqtt_port', default_port)
        self.declare_parameter('mqtt_state_topic', default_state_topic)
        self.declare_parameter('mqtt_control_topic', default_control_topic)

        mqtt_ip = self.get_parameter('mqtt_ip').get_parameter_value().string_value
        mqtt_port = self.get_parameter('mqtt_port').get_parameter_value().integer_value
        state_topic = self.get_parameter('mqtt_state_topic').get_parameter_value().string_value
        control_topic = self.get_parameter('mqtt_control_topic').get_parameter_value().string_value

        self.get_logger().info(f'[{self.robot_name}] 初始化物理连接中...')

        # ===================================================
        # 3. 物理机械臂客户端连接
        # ===================================================
        self.mqtt_client = MQTTClient(mqtt_ip, mqtt_port, state_topic, control_topic)
        if hasattr(self.mqtt_client, 'connect'):
            self.mqtt_client.connect()
        
        if hasattr(self.mqtt_client, 'loop_start'):
            self.mqtt_client.loop_start()
            self.get_logger().info(f'[{self.robot_name}] MQTT 后台网络循环线程已启动')
        elif hasattr(self.mqtt_client, 'start'):
            self.mqtt_client.start()

        # ===================================================
        # 4. 实例化动作控制类
        # ===================================================
        try:
            self.arm_action = ArmActionPack(self.mqtt_client)
            self.get_logger().info(f'[{self.robot_name}] 成功通过物理客户端初始化动作包实例。')
        except Exception as e:
            self.get_logger().warn(f'[{self.robot_name}] 无法以带参形式初始化动作包，尝试无参初始化... ({e})')
            self.arm_action = ArmActionPack()

        # 5. 动态声明 Action 服务端（绑定回调组）
        action_name = f'{self.robot_name}/execute_arm_motion'
        self._action_server = ActionServer(
            self,
            ArmCommand,
            action_name,
            execute_callback=self.execute_callback,
            callback_group=self.callback_group
        )
        
        # 6. 指令映射字典
        self.command_map = {
            9: self.arm_action.restore_initial_state,       
            10: self.arm_action.bow,                        
            0: self.arm_action.standby_and_release_claw,    
            1: self.arm_action.pick_up_from_position_1,    
            2: self.arm_action.pick_up_from_position_2,    
            3: self.arm_action.pick_up_from_position_3,    
            4: self.arm_action.pick_up_from_position_4,    
            5: self.arm_action.place_at_position_5,        
            6: self.arm_action.place_at_position_6,        
            7: self.arm_action.place_at_position_7,        
            8: self.arm_action.place_at_position_8,        
        }
        self.get_logger().info(f'[{self.robot_name}] Action 服务端已上线，监听话题: {action_name}')

    def execute_callback(self, goal_handle):
        """
        异步自适应处理来自特定客户端的执行目标请求
        """
        command_id = goal_handle.request.command
        self.get_logger().info(f'[{self.robot_name}] 收到 Action 运动目标，指令代号: {command_id}')
        
        feedback_msg = ArmCommand.Feedback()
        action = self.command_map.get(command_id)
        
        success = False
        error_code = 0 

        if action:
            try:
                # 状态码 101：开始执行物理动作
                feedback_msg.status = 101
                goal_handle.publish_feedback(feedback_msg)
                
                self.get_logger().info(f'[{self.robot_name}] 正在执行物理动作方法: {action.__name__}')
                
                # 动态自适应调用
                sig = inspect.signature(action)
                if len(sig.parameters) == 0:
                    action()  
                else:
                    action(self.mqtt_client)  

                # 【优化点】用循环和 rate 替代 hard sleep，允许在中途检测取消请求
                duration = 13.0
                start_time = time.time()
                rate = self.create_rate(10) # 10Hz 的频率检查状态
                
                while (time.time() - start_time) < duration:
                    # 检查客户端是否取消了任务
                    if goal_handle.is_cancel_requested:
                        goal_handle.canceled()
                        self.get_logger().warn(f'[{self.robot_name}] 任务被客户端取消！')
                        result = ArmCommand.Result()
                        result.success = False
                        result.error_code = 401  # 自定义取消错误码
                        return result
                    
                    rate.sleep() # 不会阻塞其他线程的非阻塞睡眠

                # 状态码 200：动作执行圆满完成
                feedback_msg.status = 200
                goal_handle.publish_feedback(feedback_msg)
                
                success = True
                error_code = 0
            except Exception as e:
                self.get_logger().error(f'[{self.robot_name}] 执行物理动作发生异常: {e}')
                success = False
                error_code = 400  
        else:
            self.get_logger().warn(f'[{self.robot_name}] 收到未知的 Action 目标指令代号: {command_id}')
            success = False
            error_code = 404  

        # 设置最终状态
        if success:
            goal_handle.succeed()
            self.get_logger().info(f'[{self.robot_name}] 动作成功执行完毕，设置 Action 状态为：Succeed')
        else:
            goal_handle.abort()
            self.get_logger().error(f'[{self.robot_name}] 动作执行失败，设置 Action 状态为：Abort')

        result = ArmCommand.Result()
        result.success = success
        result.error_code = error_code
        return result

    def destroy_node(self):
        self.get_logger().info(f'[{self.robot_name}] 正在关闭控制服务端节点...')
        if hasattr(self.mqtt_client, 'loop_stop'):
            self.mqtt_client.loop_stop()
        elif hasattr(self.mqtt_client, 'stop'):
            self.mqtt_client.stop()
            
        if hasattr(self.mqtt_client, 'disconnect'):
            self.mqtt_client.disconnect()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = ArmControlNode()
    
    # 【优化点】使用 MultiThreadedExecutor 代替单线程 spin，释放多线程潜力
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()