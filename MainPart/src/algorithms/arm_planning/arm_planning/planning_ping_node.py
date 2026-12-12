import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String
from std_srvs.srv import Trigger  # 导入 ROS 2 标准服务
import json
import time

class PlanningPingNode(Node):
    def __init__(self):
        super().__init__('planning_ping_node')
        self.get_logger().info('双向服务心跳监控及 GUI 监督中心启动中...')

        # 1. 活跃机械臂维持字典：
        # 键为 robot_name，包含专属客户端、专属订阅器、心跳时间戳、状态机缓存等
        self.active_pings = {}

        # 2. GUI 状态维护
        self.gui_active = False
        self.last_gui_heartbeat = None

        # 3. 不可用状态映射字典（来自于 /{arm_id}/arm_status 话题的数据）
        self.status_mapping = {
            "2": "OFFLINE", 
            "3": "MAINTENANCE", 
            "4": "RECOVERY",
            "6": "Stop",
            "Stop": "Stop",
            "STOP": "Stop"
        }

        # 4. 订阅注册中心发来的“新发现机械臂”通知
        self.discovered_sub = self.create_subscription(
            String,
            '/arm_discovered',
            self.arm_discovered_callback,
            10
        )

        self.registry_sub = self.create_subscription(
            String, '/registered_arms_list', self.registry_callback,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))

        # 5. 订阅来自 GUI 的状态和心跳信息
        self.gui_status_sub = self.create_subscription(
            String,
            '/gui_status',
            self.gui_status_callback,
            10
        )

        # 6. 发布设备离线通知话题给注册中心
        self.offline_pub = self.create_publisher(String, '/arm_offline', 10)

        # 7. 发布 GUI 离线通知给注册中心
        self.gui_offline_pub = self.create_publisher(String, '/gui_offline', 10)

        # 8. 发布机械臂不可用报警话题，通知 GUI 触发弹窗以重分配任务
        self.arm_unavailable_pub = self.create_publisher(
            String,
            '/arm_unavailable_alert',
            10
        )

        # 9. 创建定时器：每 2.0 秒向所有在线设备发起一次 Service 呼叫 (Ping)
        self.ping_timer = self.create_timer(2.0, self.send_service_pings)

        # 10. 创建看门狗：每 1.0 秒扫描一次超时状态（机械臂 10 秒，GUI 5 秒）
        self.watchdog_timer = self.create_timer(1.0, self.watchdog_callback)

    def registry_callback(self, msg):
        """节点重启时恢复在线设备，其他设备的注册消息不能替代真实的心跳。"""
        try:
            for info in json.loads(msg.data).values():
                if info.get("status") == "online" and info.get("name") not in self.active_pings:
                    discovery = String()
                    discovery.data = json.dumps(info)
                    self.arm_discovered_callback(discovery)
        except (ValueError, AttributeError, TypeError) as exc:
            self.get_logger().warn(f"解析设备列表失败: {exc}")

    def arm_discovered_callback(self, msg):
        """
        接收注册中心发来的新设备，动态为其建立 Service 心跳客户端与 Topic 状态订阅器
        """
        try:
            data = json.loads(msg.data)
            robot_name = data.get("name")
            serial_no = data.get("serial_no")

            if not robot_name or not serial_no:
                return

            if robot_name in self.active_pings:
                return

            self.get_logger().info(f"【💓 动态监听启动】: 已为 [{robot_name}] 建立心跳及 /{robot_name}/arm_status 监听。")

            # 1. 动态订阅该机械臂专属的状态话题（使用 std_msgs/String 类型）
            # 使用默认参数绑定 robot_name 以避免 Python 闭包的延迟绑定问题
            status_sub = self.create_subscription(
                String,
                f'/{robot_name}/arm_status',
                lambda msg, name=robot_name: self.arm_status_callback(msg, name),
                10
            )

            # 2. 动态创建网络联通性心跳 Service 客户端
            ping_client = self.create_client(Trigger, f'/{robot_name}/ping')

            # 3. 写入活动维护表
            self.active_pings[robot_name] = {
                "serial_no": serial_no,
                "last_pong_time": time.monotonic(),
                "ping_client": ping_client,
                "status_sub": status_sub,        # 持有订阅器引用，防止被 GC (垃圾回收)
                "last_status": "ONLINE"           # 状态转换缓存，默认设为正常在线
            }

        except Exception as e:
            self.get_logger().error(f"初始化新设备心跳及状态监测失败: {e}")

    def arm_status_callback(self, msg, robot_name):
        """
        /{robot_name}/arm_status 话题的回调函数，用于实时监测业务层状态。
        """
        try:
            if robot_name not in self.active_pings:
                return

            status_msg = msg.data.strip() if msg.data else ""
            
            # BUSY 是正常运行状态，不触发任务转移。未知消息也不能清除告警。
            if status_msg in ("5", "BUSY"):
                return

            # 判断接收的状态是否属于“不可用”状态集
            is_unavailable = False
            status_name = "UNKNOWN"

            # 兼容性匹配：既支持对键（如 "3"）的匹配，也支持对值（如 "MAINTENANCE"）的匹配
            if status_msg in self.status_mapping:
                is_unavailable = True
                status_name = self.status_mapping[status_msg]
            elif status_msg in self.status_mapping.values():
                is_unavailable = True
                status_name = status_msg

            last_status = self.active_pings[robot_name].get("last_status", "ONLINE")

            if is_unavailable:
                # 状态防抖：只有状态实际改变时（例如从 ONLINE 变到 OFFLINE）才发出报警
                if last_status != status_name:
                    self.get_logger().warn(
                        f"【⚠️ 机械臂状态切换】: [{robot_name}] 状态变更为不可用状态 [{status_name}] (上报源数据: '{status_msg}')"
                    )
                    self.active_pings[robot_name]["last_status"] = status_name

                    # 发布报警到 /arm_unavailable_alert，通知 GUI 触发弹窗
                    info = self.active_pings[robot_name]
                    alert_data = {
                        "name": robot_name,
                        "serial_no": info["serial_no"],
                        "status": status_name,
                        "action_required": "reassign_tasks",
                        "message": f"机械臂 [{robot_name}] 当前处于 [{status_name}] 状态，无法接受新任务。"
                    }
                    alert_msg = String()
                    alert_msg.data = json.dumps(alert_data)
                    self.arm_unavailable_pub.publish(alert_msg)
            elif status_msg in ("1", "AVAILABLE", "ONLINE"):
                # 状态恢复：如果之前是不可以状态，现在收到了正常的状态（比如 "1"、"ONLINE" 等非阻断状态）
                if last_status in self.status_mapping.values() or last_status == "OFFLINE":
                    self.get_logger().info(
                        f"【🟢 机械臂状态恢复】: [{robot_name}] 已从 [{last_status}] 恢复为可用 (收到数据: '{status_msg}')"
                    )
                    
                    info = self.active_pings[robot_name]
                    recovery_data = {
                        "name": robot_name,
                        "serial_no": info["serial_no"],
                        "status": "AVAILABLE",
                        "action_required": "cancel_alert",  # 指引 GUI 关闭或自动隐藏对应的弹窗
                        "message": f"机械臂 [{robot_name}] 已恢复可用状态。"
                    }
                    recovery_msg = String()
                    recovery_msg.data = json.dumps(recovery_data)
                    self.arm_unavailable_pub.publish(recovery_msg)
                
                self.active_pings[robot_name]["last_status"] = "ONLINE"

        except Exception as e:
            self.get_logger().error(f"解析 [{robot_name}] 状态话题报错: {e}")

    def gui_status_callback(self, msg):
        """
        监听并维护 GUI 的心跳接收
        """
        try:
            data = json.loads(msg.data)
            action = data.get("action")
            if action in ["register", "heartbeat"]:
                self.gui_active = True
                self.last_gui_heartbeat = time.monotonic()
            elif action == "unregister":
                self.gui_active = False
                self.last_gui_heartbeat = None
                offline_msg = String()
                offline_msg.data = json.dumps({"status": "offline"})
                self.gui_offline_pub.publish(offline_msg)
        except Exception as e:
            self.get_logger().error(f"处理 GUI 状态心跳报文失败: {e}")

    def send_service_pings(self):
        """
        周期性向所有在线机械臂发起 Service 异步呼叫，仅作网络层看门狗，不再混杂业务状态解析
        """
        for robot_name, info in list(self.active_pings.items()):
            client = info["ping_client"]
            
            if client.service_is_ready():
                request = Trigger.Request()
                future = client.call_async(request)
                future.add_done_callback(
                    lambda fut, name=robot_name: self.ping_response_callback(fut, name)
                )
            else:
                self.get_logger().warn(f"[{robot_name}] 的心跳服务连接中/暂不可用...")

    def ping_response_callback(self, future, robot_name):
        """
        网络呼叫 Response（Pong）回复回调
        """
        try:
            response = future.result()
            if response and response.success and robot_name in self.active_pings:
                # 刷新网络心跳时间戳
                self.active_pings[robot_name]["last_pong_time"] = time.monotonic()
        except Exception as e:
            self.get_logger().error(f"呼叫 [{robot_name}] 心跳服务异常: {e}")

    def watchdog_callback(self):
        """
        看门狗检测：
        1. 机械臂：若某设备超过 10 秒未返回 Response，判定其物理断开（OFFLINE）
        2. GUI窗体：若 GUI 激活但超过 5.0 秒没有发送心跳，判定其离线并发出通知
        """
        current_time = time.monotonic()

        # --- 1. 检测机械臂离线 ---
        offline_robots = []
        for robot_name, info in self.active_pings.items():
            if current_time - info["last_pong_time"] > 10.0:
                offline_robots.append(robot_name)

        # 处理物理断联的设备
        for robot_name in offline_robots:
            info = self.active_pings[robot_name]
            self.get_logger().warn(f"【🔴 网络心跳断开】: 机械臂 [{robot_name}] 连续 10 秒失去心跳响应！")

            # 1.1 组装离线报文，通知注册中心修改状态
            offline_data = {
                "name": robot_name,
                "serial_no": info["serial_no"]
            }
            offline_msg = String()
            offline_msg.data = json.dumps(offline_data)
            self.offline_pub.publish(offline_msg)

            # 1.2 发布物理断联报警，通知 GUI 触发任务流转弹窗
            alert_data = {
                "name": robot_name,
                "serial_no": info["serial_no"],
                "status": "OFFLINE",
                "action_required": "reassign_tasks",
                "message": f"机械臂 [{robot_name}] 网络中断连接，判定为离线状态。"
            }
            alert_msg = String()
            alert_msg.data = json.dumps(alert_data)
            self.arm_unavailable_pub.publish(alert_msg)

            # 彻底释放专属 Service 客户端
            self.destroy_client(info["ping_client"])

            # 彻底释放动态开辟的 Topic 订阅器（核心修改点，安全注销订阅）
            if "status_sub" in info:
                self.destroy_subscription(info["status_sub"])

            # 从监控列表中移出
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
        if rclpy.ok():
            rclpy.shutdown()

if __name__ == '__main__':
    main()