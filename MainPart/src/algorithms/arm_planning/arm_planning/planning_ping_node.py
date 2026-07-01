# planning_ping_node.py (上位机)
import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from std_srvs.srv import Trigger  # 导入 ROS 2 标准服务
import json
import time

class PlanningPingNode(Node):
    def __init__(self):
        super().__init__('planning_ping_node')
        self.get_logger().info('机械臂双向服务心跳监控中心（Service Ping-Pong）启动中...')

        # 活跃心跳维持字典：键为 robot_name，值为该机器人的通信对象和存活状态
        self.active_pings = {}

        # 1. 订阅注册中心发来的“新发现机械臂”通知
        self.discovered_sub = self.create_subscription(
            String,
            '/arm_discovered',
            self.arm_discovered_callback,
            10
        )

        # 2. 发布离线通知话题给注册中心
        self.offline_pub = self.create_publisher(String, '/arm_offline', 10)

        # 3. 创建定时器：每 2.0 秒向所有在线设备发起一次 Service 呼叫 (Ping)
        self.ping_timer = self.create_timer(2.0, self.send_service_pings)

        # 4. 创建看门狗：每 1.0 秒扫描一次超时状态（10 秒无响应则断开）
        self.watchdog_timer = self.create_timer(1.0, self.watchdog_callback)

    def arm_discovered_callback(self, msg):
        """
        接收注册中心发来的新设备，并动态开辟专属的 Service 客户端
        """
        try:
            data = json.loads(msg.data)
            robot_name = data.get("name")
            serial_no = data.get("serial_no")

            if not robot_name or not serial_no:
                return

            if robot_name in self.active_pings:
                self.active_pings[robot_name]["last_pong_time"] = time.time()
                return

            self.get_logger().info(f"【💓 开启服务心跳】: 已为 [{robot_name}] 动态建立专属 Service 心跳客户端。")

            # 动态为主机生成针对该机械臂专属的 Service 客户端
            ping_client = self.create_client(Trigger, f'/{robot_name}/ping')

            # 写入心跳活动维护表
            self.active_pings[robot_name] = {
                "serial_no": serial_no,
                "last_pong_time": time.time(),
                "ping_client": ping_client
            }

        except Exception as e:
            self.get_logger().error(f"初始化新设备心跳服务监测失败: {e}")

    def send_service_pings(self):
        """
        周期性向所有在线机械臂发起 Service 异步呼叫
        """
        for robot_name, info in self.active_pings.items():
            client = info["ping_client"]
            
            # 确认服务已经准备就绪，再发送请求
            if client.service_is_ready():
                request = Trigger.Request()
                # 异步调用服务，并使用 lambda 闭包把当前机器人的名字绑定在回调中
                future = client.call_async(request)
                future.add_done_callback(
                    lambda fut, name=robot_name: self.ping_response_callback(fut, name)
                )
            else:
                self.get_logger().warn(f"[{robot_name}] 的心跳服务连接中/暂不可用...")

    def ping_response_callback(self, future, robot_name):
        """
        当收到服务端的 Response（Pong）回复时触发
        """
        try:
            response = future.result()
            if response.success and robot_name in self.active_pings:
                # 收到 Response "pong"，更新活跃时间戳
                self.active_pings[robot_name]["last_pong_time"] = time.time()
                # 若需要查看滚动日志，可取消注释下面这行：
                # self.get_logger().info(f"收到来自 [{robot_name}] 的 Pong 回复 🟢")
        except Exception as e:
            self.get_logger().error(f"呼叫 [{robot_name}] 心跳服务异常: {e}")

    def watchdog_callback(self):
        """
        看门狗检测：若某设备超过 10 秒未成功返回过 Response，判定其离线
        """
        current_time = time.time()
        offline_robots = []

        # 找出超时未被更新的机械臂
        for robot_name, info in self.active_pings.items():
            if current_time - info["last_pong_time"] > 10.0:
                offline_robots.append(robot_name)

        # 处理离线设备
        for robot_name in offline_robots:
            info = self.active_pings[robot_name]
            self.get_logger().warn(f"【🔴 心跳超时断开】: 机械臂 [{robot_name}] 连续 10 秒失去心跳服务响应！")

            # 1. 组装离线报文，通知注册中心注销
            offline_data = {
                "name": robot_name,
                "serial_no": info["serial_no"]
            }
            offline_msg = String()
            offline_msg.data = json.dumps(offline_data)
            self.offline_pub.publish(offline_msg)

            # 2. 彻底释放和注销该设备专属的 ROS 2 服务客户端对象，释放系统资源
            self.destroy_client(info["ping_client"])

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