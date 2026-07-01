# planning_ping_node.py
import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import json
import time

class PlanningPingNode(Node):
    def __init__(self):
        super().__init__('planning_ping_node')
        self.get_logger().info('机械臂双向心跳监控中心（Ping-Pong）启动中...')

        # 活跃心跳维持字典：键为 robot_name，值为该机器人的通信对象和存活状态
        self.active_pings = {}

        # 1. 订阅注册中心发来的“新上线机械臂”通知
        self.discovered_sub = self.create_subscription(
            String,
            '/arm_discovered',
            self.arm_discovered_callback,
            10
        )

        # 2. 发布离线通知话题给注册中心
        self.offline_pub = self.create_publisher(String, '/arm_offline', 10)

        # 3. 创建定时器：每 2.0 秒向所有在线设备发送一次 Ping 信号
        self.ping_timer = self.create_timer(2.0, self.send_pings)

        # 4. 创建看门狗：每 1.0 秒扫描一次超时状态（10 秒无响应则断开）
        self.watchdog_timer = self.create_timer(1.0, self.watchdog_callback)

    def arm_discovered_callback(self, msg):
        """
        接收注册中心发来的新设备，并动态开辟专属的 Ping-Pong 主动维持通道
        """
        try:
            data = json.loads(msg.data)
            robot_name = data.get("name")
            serial_no = data.get("serial_no")

            if not robot_name or not serial_no:
                return

            # 如果已经在心跳维持列表中，更新活跃时间戳即可
            if robot_name in self.active_pings:
                self.active_pings[robot_name]["last_pong_time"] = time.time()
                return

            self.get_logger().info(f"【💓 开启心跳维持】: 已为 [{robot_name}] 动态开辟专属 Ping-Pong 通道。")

            # 动态为主机生成针对该机器人的专属 Publisher（发送 Ping）
            ping_pub = self.create_publisher(String, f'/{robot_name}/ping', 10)
            
            # 动态为主机生成针对该机器人的专属 Subscriber（接收 Pong），使用 lambda 绑定名字
            pong_sub = self.create_subscription(
                String,
                f'/{robot_name}/pong',
                lambda pong_msg: self.pong_callback(pong_msg, robot_name),
                10
            )

            # 写入心跳活动维护表
            self.active_pings[robot_name] = {
                "serial_no": serial_no,
                "last_pong_time": time.time(),
                "ping_pub": ping_pub,
                "pong_sub": pong_sub
            }

        except Exception as e:
            self.get_logger().error(f"初始化新设备心跳监测失败: {e}")

    def pong_callback(self, msg, robot_name):
        """
        当收到特定机械臂回复的 Pong 时触发，刷新其最后在线时间戳
        """
        if robot_name in self.active_pings:
            self.active_pings[robot_name]["last_pong_time"] = time.time()

    def send_pings(self):
        """
        周期性向所有在线机械臂发送 Ping 报文
        """
        ping_msg = String()
        ping_msg.data = "ping"

        for robot_name, info in self.active_pings.items():
            try:
                info["ping_pub"].publish(ping_msg)
            except Exception as e:
                self.get_logger().error(f"发送 Ping 给 [{robot_name}] 失败: {e}")

    def watchdog_callback(self):
        """
        看门狗检测：若某设备 10 秒内未回复 Pong，则判定其离线，并彻底释放系统资源
        """
        current_time = time.time()
        offline_robots = []

        # 找出超时未回复的机械臂
        for robot_name, info in self.active_pings.items():
            if current_time - info["last_pong_time"] > 10.0:
                offline_robots.append(robot_name)

        # 处理离线设备
        for robot_name in offline_robots:
            info = self.active_pings[robot_name]
            self.get_logger().warn(f"【🔴 心跳超时断开】: 机械臂 [{robot_name}] 连续 10 秒失去响应！")

            # 1. 组装离线报文，通知注册中心将其从注册表中注销
            offline_data = {
                "name": robot_name,
                "serial_no": info["serial_no"]
            }
            offline_msg = String()
            offline_msg.data = json.dumps(offline_data)
            self.offline_pub.publish(offline_msg)

            # 2. 彻底释放和注销该设备专属的 ROS 2 订阅者和发布者对象，释放系统资源
            self.destroy_subscription(info["pong_sub"])
            self.destroy_publisher(info["ping_pub"])

            # 3. 从活跃维持列表中移除
            del self.active_pings[robot_name]


def main(args=None):
    rclpy.init(args=args)
    node = PlanningPingNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()