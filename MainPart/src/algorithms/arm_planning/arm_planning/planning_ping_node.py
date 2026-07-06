import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from std_srvs.srv import Trigger  # 导入 ROS 2 标准服务
import json
import time

class PlanningPingNode(Node):
    def __init__(self):
        super().__init__('planning_ping_node')
        self.get_logger().info('双向服务心跳监控及 GUI 监督中心（Service Ping-Pong）启动中...')

        # 1. 活跃机械臂心跳维持字典：键为 robot_name，值为该机器人的通信对象和存活状态 [1]
        self.active_pings = {}

        # 2. GUI 状态维护
        self.gui_active = False
        self.last_gui_heartbeat = None

        # 3. 订阅注册中心发来的“新发现机械臂”通知 [1]
        self.discovered_sub = self.create_subscription(
            String,
            '/arm_discovered',
            self.arm_discovered_callback,
            10
        )

        # 4. 新增：订阅来自 GUI 的状态和心跳信息，用于维护 GUI 是否正常运行
        self.gui_status_sub = self.create_subscription(
            String,
            '/gui_status',
            self.gui_status_callback,
            10
        )

        # 5. 发布设备离线通知话题给注册中心 [1]
        self.offline_pub = self.create_publisher(String, '/arm_offline', 10)

        # 6. 新增：发布 GUI 离线通知给注册中心
        self.gui_offline_pub = self.create_publisher(String, '/gui_offline', 10)

        # 7. 创建定时器：每 2.0 秒向所有在线设备发起一次 Service 呼叫 (Ping) [1]
        self.ping_timer = self.create_timer(2.0, self.send_service_pings)

        # 8. 创建看门狗：每 1.0 秒扫描一次所有超时状态（机械臂 10 秒，GUI 5 秒） [1]
        self.watchdog_timer = self.create_timer(1.0, self.watchdog_callback)

    def arm_discovered_callback(self, msg):
        """
        接收注册中心发来的新设备，并动态开辟专属的 Service 客户端 [1]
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

            # 动态为主机生成针对该机械臂专属的 Service 客户端 [1]
            ping_client = self.create_client(Trigger, f'/{robot_name}/ping')

            # 写入心跳活动维护表 [1]
            self.active_pings[robot_name] = {
                "serial_no": serial_no,
                "last_pong_time": time.time(),
                "ping_client": ping_client
            }

        except Exception as e:
            self.get_logger().error(f"初始化新设备心跳服务监测失败: {e}")

    def gui_status_callback(self, msg):
        """
        监听并维护 GUI 的心跳接收
        """
        try:
            data = json.loads(msg.data)
            action = data.get("action")
            if action in ["register", "heartbeat"]:
                self.gui_active = True
                self.last_gui_heartbeat = time.time()
            elif action == "unregister":
                self.gui_active = False
                self.last_gui_heartbeat = None
                # 立即向注册中心发通知，避免看门狗延时
                offline_msg = String()
                offline_msg.data = json.dumps({"status": "offline"})
                self.gui_offline_pub.publish(offline_msg)
        except Exception as e:
            self.get_logger().error(f"处理 GUI 状态心跳报文失败: {e}")

    def send_service_pings(self):
        """
        周期性向所有在线机械臂发起 Service 异步呼叫 [1]
        """
        for robot_name, info in self.active_pings.items():
            client = info["ping_client"]
            
            # 确认服务已经准备就绪，再发送请求 [1]
            if client.service_is_ready():
                request = Trigger.Request()
                # 异步调用服务，并使用 lambda 闭包把当前机器人的名字绑定在回调中 [1]
                future = client.call_async(request)
                future.add_done_callback(
                    lambda fut, name=robot_name: self.ping_response_callback(fut, name)
                )
            else:
                self.get_logger().warn(f"[{robot_name}] 的心跳服务连接中/暂不可用...")

    def ping_response_callback(self, future, robot_name):
        """
        当收到服务端的 Response（Pong）回复时触发 [1]
        """
        try:
            response = future.result()
            if response.success and robot_name in self.active_pings:
                # 收到 Response "pong"，更新活跃时间戳 [1]
                self.active_pings[robot_name]["last_pong_time"] = time.time()
        except Exception as e:
            self.get_logger().error(f"呼叫 [{robot_name}] 心跳服务异常: {e}")

    def watchdog_callback(self):
        """
        看门狗检测：
        1. 机械臂：若某设备超过 10 秒未返回 Response，判定其离线 [1]
        2. GUI窗体：若 GUI 激活但超过 5.0 秒没有发送心跳，判定其离线并发出通知
        """
        current_time = time.time()

        # --- 1. 检测机械臂离线 ---
        offline_robots = []
        for robot_name, info in self.active_pings.items():
            if current_time - info["last_pong_time"] > 10.0:
                offline_robots.append(robot_name)

        # 处理离线设备 [1]
        for robot_name in offline_robots:
            info = self.active_pings[robot_name]
            self.get_logger().warn(f"【🔴 心跳超时断开】: 机械臂 [{robot_name}] 连续 10 秒失去心跳响应！")

            # 组装离线报文，通知注册中心 [1]
            offline_data = {
                "name": robot_name,
                "serial_no": info["serial_no"]
            }
            offline_msg = String()
            offline_msg.data = json.dumps(offline_data)
            self.offline_pub.publish(offline_msg)

            # 彻底释放专属客户端并移出列表 [1]
            self.destroy_client(info["ping_client"])
            del self.active_pings[robot_name]

        # --- 2. 检测 GUI 窗体离线 ---
        if self.gui_active and self.last_gui_heartbeat:
            if current_time - self.last_gui_heartbeat > 5.0:
                self.get_logger().warn("【🖥️ GUI 心跳超时】: 连续 5 秒未收到心跳报文，判定 GUI 窗口已关闭。")
                self.gui_active = False
                self.last_gui_heartbeat = None

                # 发送离线广播给注册中心
                gui_offline_msg = String()
                gui_offline_msg.data = json.dumps({"status": "offline"})
                self.gui_offline_pub.publish(gui_offline_msg)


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