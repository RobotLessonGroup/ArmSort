# src/controllers/arm_driver/arm_driver/register_node.py
import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import json
import time  # 导入 time 库计算心跳时间

# 导入底层配置读取工具
from arm_sdk.arm_info import get_arm_info

class RegisterNode(Node):
    def __init__(self):
        super().__init__('register_node')
        self.get_logger().info('机械臂下位机注册与心跳节点启动中...')
        
        # 1. 尝试从本地隐藏目录读取机械臂的身份和网络配置
        try:
            config = get_arm_info()
            
            # 提取下位机硬件基本信息
            normal_info = config.get('normal', {})
            self.robot_name = normal_info.get('name', 'default_arm')
            self.serial_no = normal_info.get('serial_no', 'unknown_sn')
            self.prod_date = normal_info.get('production_date', 'unknown_date')
            self.arm_type = normal_info.get('types_of_robotic_arms', 'unknown_type')
            
            # 提取网络通信配置
            mqtt_info = config.get('mqtt', {})
            self.mqtt_ip = mqtt_info.get('ip', '127.0.0.1')
            self.mqtt_port = mqtt_info.get('port', 1883)
            
            self.get_logger().info(f'[{self.robot_name}] 本地 YML 配置加载成功。')
        except Exception as e:
            # 读取失败时，安全降级至内置默认值，防止节点崩溃
            self.get_logger().warn(f'未能读取到本地配置文件 ({e})，将使用系统内置默认值。')
            self.robot_name = 'default_arm'
            self.serial_no = 'unknown_sn'
            self.prod_date = 'unknown_date'
            self.arm_type = 'unknown_type'
            self.mqtt_ip = '127.0.0.1'
            self.mqtt_port = 1883

        # 2. 状态控制变量
        self.is_registered = False   # 记录上位机是否已注册连接
        self.last_ping_time = 0.0    # 记录最后一次收到上位机心跳的时间

        # 3. 创建发布者与订阅者
        # 初始注册发布者：向全局话题 '/arm_registration' 发布大包信息
        self.register_pub = self.create_publisher(String, '/arm_registration', 10)
        
        # 基于命名空间分配专属的 Ping-Pong 话题通道
        self.ping_sub = self.create_subscription(
            String,
            f'/{self.robot_name}/ping',
            self.ping_callback,
            10
        )
        self.pong_pub = self.create_publisher(String, f'/{self.robot_name}/pong', 10)
        
        # 4. 创建定时器
        # 定时器 A：周期性广播当前设备注册大包（未连接状态下每 3 秒一次）
        self.registration_timer = self.create_timer(3.0, self.publish_registration_heartbeat)
        
        # 定时器 B：心跳监控看门狗，每 1 秒在后台检测一次与上位机的连接状态
        self.watchdog_timer = self.create_timer(1.0, self.watchdog_callback)

    def publish_registration_heartbeat(self):
        """
        阶段一：未注册时，周期性发送 JSON 注册大包。
        一旦与上位机成功握手并转入 Ping-Pong 维持阶段，此广播会自动静默，节省网络带宽。
        """
        if self.is_registered:
            return  # 如果已成功握手，不再广播大包

        try:
            register_data = {
                "name": self.robot_name,
                "serial_no": self.serial_no,
                "production_date": self.prod_date,
                "types_of_robotic_arms": self.arm_type,
                "ip": self.mqtt_ip,
                "port": self.mqtt_port
            }
            
            # 序列化为 JSON 字符串发布
            msg = String()
            msg.data = json.dumps(register_data)
            self.register_pub.publish(msg)
            self.get_logger().info(f'[{self.robot_name}] 正在广播初始设备注册报文，等待上位机建立连接...')
            
        except Exception as e:
            self.get_logger().error(f'发布设备注册信息时发生异常: {e}')

    def ping_callback(self, msg):
        """
        阶段二（接收回调）：收到来自上位机针对本设备的 Ping 信号
        """
        # 刷新最后一次心跳存活时间
        self.last_ping_time = time.time()
        
        # 如果是断网恢复或第一次收到 Ping，则改变状态，停止大包广播
        if not self.is_registered:
            self.is_registered = True
            self.get_logger().info(f'[{self.robot_name}] 🔴 上位机建立握手成功！大包广播已挂起，转为双向 Ping-Pong 心跳监控状态。')
        
        # 立即回复 Pong
        try:
            pong_msg = String()
            pong_msg.data = "pong"
            self.pong_pub.publish(pong_msg)
        except Exception as e:
            self.get_logger().error(f'回复 Pong 报文失败: {e}')

    def watchdog_callback(self):
        """
        阶段三（看门狗监控）：监控双向心跳是否断开
        """
        if not self.is_registered:
            return

        current_time = time.time()
        # 阈值判定：如果超过 10.0 秒没有收到上位机的 Ping 信号，说明 Ping-Pong 链路断开
        if current_time - self.last_ping_time > 10.0:
            self.get_logger().error(
                f'[{self.robot_name}] ⚠️ 失去与上位机的心跳连接！(Ping-Pong 链路中断超时)'
            )
            self.get_logger().info(f'[{self.robot_name}] 重新切回初始注册广播状态，尝试自愈重新上线...')
            
            # 重置注册状态，重新让定时器 A 开始高频广播注册大包
            self.is_registered = False


def main(args=None):
    rclpy.init(args=args)
    node = RegisterNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()