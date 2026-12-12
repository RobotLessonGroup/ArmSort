import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from std_srvs.srv import Trigger  # 用于主动查询服务
from rclpy.qos import QoSProfile, DurabilityPolicy  # 用于配置历史缓存广播话题
import json
from controller_interfaces.arm_tsak_info import is_arm_name, load_all_tasks, register_arm, task_lists


class PlanningRegisterNode(Node):
    def __init__(self):
        super().__init__('planning_register_node')
        self.get_logger().info('机械臂全局注册中心（轻量版）启动中...')

        # GUI 窗体当前是否活跃（由监控节点判定并通知）
        self.gui_active = False

        # 1. 加载本地配置文件中预置的机械臂列表（键名为 Arm_A 等名称）
        self.configured_arms = self._load_configured_arms()

        # 2. 注册表：统一使用机械臂名称 (name) 作为键值
        self.registered_arms = {}
        for name, arm_info in self.configured_arms.items():
            self.registered_arms[name] = arm_info

        # 3. 订阅下位机发送的初始注册大包信息
        self.subscription = self.create_subscription(
            String,
            '/arm_registration',
            self.registration_callback,
            10
        )

        # 4. 订阅来自 Ping 监控节点的机械臂离线通知
        self.offline_subscription = self.create_subscription(
            String,
            '/arm_offline',
            self.offline_callback,
            10
        )

        # 5. 新增：订阅来自 GUI 的主动注册/注销消息
        self.gui_status_sub = self.create_subscription(
            String,
            '/gui_status',
            self.gui_status_callback,
            10
        )

        # 6. 新增：订阅来自 Ping 监控节点的 GUI 离线（超时断开）通知
        self.gui_offline_sub = self.create_subscription(
            String,
            '/gui_offline',
            self.gui_offline_callback,
            10
        )

        # 7. 发布新发现的机械臂信息给 Ping 节点以启动心跳监测
        self.discovered_pub = self.create_publisher(String, '/arm_discovered', 10)

        # 8. 创建服务接口，允许其他节点主动查询已注册设备
        self.get_arms_service = self.create_service(
            Trigger,
            '/get_registered_arms',
            self.get_registered_arms_callback
        )

        # 9. 创建带“历史缓存(Transient Local)”的广播话题
        qos_profile = QoSProfile(
            depth=1,
            durability=DurabilityPolicy.TRANSIENT_LOCAL
        )
        self.arms_list_pub = self.create_publisher(String, '/registered_arms_list', qos_profile)
        
        # 10. 发布引导 GUI 注册的主动引导话题
        self.gui_register_pub = self.create_publisher(String, '/gui_registration_guide', 10)

        # 初始化发布一次当前列表
        self.publish_registered_arms_list()
        self.get_logger().info('全局数据注册通道、主动查询服务已就绪！')

    def _load_configured_arms(self):
        return {
            name: {"name": name, "status": "offline"}
            for name in task_lists(load_all_tasks())
        }

    def _auto_register_arm(self, arm_id):
        try:
            register_arm(arm_id)
            return True
        except Exception as e:
            self.get_logger().error(f"自动注册机械臂写入配置文件失败: {e}")
            return False

    def publish_registered_arms_list(self):
        msg = String()
        msg.data = json.dumps(self.registered_arms)
        self.arms_list_pub.publish(msg)

    def get_registered_arms_callback(self, request, response):
        response.success = True
        response.message = json.dumps(self.registered_arms)
        return response

    def gui_status_callback(self, msg):
        """
        处理 GUI 窗体的主动连接/注销消息，直接改变当前状态
        """
        try:
            data = json.loads(msg.data)
            action = data.get("action")
            if action in ["register", "heartbeat"]:
                if not self.gui_active:
                    self.get_logger().info("【🖥️ GUI 登记成功】: 检测到 GUI 窗体建立连接。")
                self.gui_active = True
            elif action == "unregister":
                self.get_logger().warn("【🖥️ GUI 登记注销】: GUI 窗体主动申请断开。")
                self.gui_active = False
        except Exception as e:
            self.get_logger().error(f"解析 GUI 状态异常: {e}")

    def gui_offline_callback(self, msg):
        """
        当接收到监控中心发出的 GUI 离线（超时等原因）通知时触发
        """
        if self.gui_active:
            self.get_logger().warn("【🖥️ GUI 强制下线】: 收到监控中心通知，GUI 因心跳超时判定为关闭状态。")
            self.gui_active = False

    def registration_callback(self, msg):
        """
        处理下位机的上线注册请求（完全基于 name 进行管理）
        """
        try:
            data = json.loads(msg.data)
            if not isinstance(data, dict):
                return
            name = data.get("name")
            serial_no = data.get("serial_no")
            
            # 如果没有名称，尝试退化使用序列号，确保不崩溃
            arm_id = name if name else serial_no
            if not is_arm_name(arm_id):
                self.get_logger().warn("机械臂名称不符合 ROS 节点和话题命名规则")
                return

            serial_no = serial_no or arm_id

            # 每次收到设备注册消息，都从 yml 重新动态加载配置
            self.configured_arms = self._load_configured_arms()

            # 匹配逻辑：直接看当前的 arm_id（即名称）是否在 YAML 的配置列表中
            is_configured = arm_id in self.configured_arms

            # 如果检测到属于未配置的机械臂，则直接进行自动注册并写入 yml
            if not is_configured:
                self.get_logger().info(f"【⚠️ 检测到未配置设备】: 名称={arm_id} 缺失于 yml，直接写入配置文件自动注册...")
                if self._auto_register_arm(arm_id):
                    # 重新加载配置，确保内存中的 configured_arms 保持最新
                    self.configured_arms = self._load_configured_arms()
                    is_configured = arm_id in self.configured_arms

                # 如果 GUI 当前在线，仍旧往 GUI 发送一个引导/通知，保证 GUI 同步显示
                if self.gui_active:
                    gui_msg = String()
                    gui_msg.data = json.dumps({
                        "serial_no": serial_no,
                        "name": arm_id,
                        "production_date": data.get("production_date"),
                        "types_of_robotic_arms": data.get("types_of_robotic_arms"),
                        "ip": data.get("ip"),
                        "port": data.get("port")
                    })
                    self.gui_register_pub.publish(gui_msg)

            is_new = arm_id not in self.registered_arms
            is_offline = not is_new and self.registered_arms[arm_id].get("status") == "offline"

            if is_new or is_offline:
                action_str = "🟢 预置设备激活" if is_configured else "🆕 临时设备注册"
                self.get_logger().info(
                    f"【{action_str}】: 名称={arm_id} | SN={serial_no} | 底层 IP={data.get('ip', 'N/A')}"
                )
                
                self.registered_arms[arm_id] = {
                    "name": arm_id,
                    "serial_no": serial_no,
                    "production_date": data.get("production_date"),
                    "types_of_robotic_arms": data.get("types_of_robotic_arms"),
                    "ip": data.get("ip"),
                    "port": data.get("port"),
                    "status": "online"
                }

                # 触发监控中心开始针对此新设备的心跳 Ping 呼叫
                discovered_msg = String()
                discovered_msg.data = json.dumps(dict(data, name=arm_id, serial_no=serial_no))
                self.discovered_pub.publish(discovered_msg)
                
                self.publish_registered_arms_list()
            else:
                previous = self.registered_arms[arm_id].copy()
                self.registered_arms[arm_id].update({
                    "serial_no": serial_no,
                    "production_date": data.get("production_date", self.registered_arms[arm_id].get("production_date")),
                    "types_of_robotic_arms": data.get("types_of_robotic_arms", self.registered_arms[arm_id].get("types_of_robotic_arms")),
                    "ip": data.get("ip", self.registered_arms[arm_id].get("ip")),
                    "port": data.get("port", self.registered_arms[arm_id].get("port")),
                    "status": "online"
                })

                if previous != self.registered_arms[arm_id]:
                    self.publish_registered_arms_list()

            if is_configured:
                self.get_logger().info(f"【✓ 设备已在 yml 中配置】: 名称={arm_id} 匹配（或已自动注册）配置文件。")

        except json.JSONDecodeError:
            self.get_logger().error("解析注册报文 JSON 失败")

    def offline_callback(self, msg):
        """
        处理 Ping 节点发出的设备离线通知
        """
        try:
            data = json.loads(msg.data)
            serial_no = data.get("serial_no")
            name = data.get("name", "unknown")

            self.configured_arms = self._load_configured_arms()
            
            # 优先使用 name 作为标识，如果下位机上报的离线消息里没有 name，则通过注册表反向查出 name
            arm_id = name if name and name != "unknown" else None
            if not arm_id and serial_no:
                for k, v in self.registered_arms.items():
                    if v.get("serial_no") == serial_no:
                        arm_id = k
                        break
            
            if arm_id and arm_id in self.registered_arms:
                if arm_id in self.configured_arms:
                    self.get_logger().warn(f"【🟡 预置设备离线】: 机械臂 [{arm_id}] 离线，状态修改为 offline。")
                    self.registered_arms[arm_id]["status"] = "offline"
                else:
                    self.get_logger().warn(f"【🔴 临时设备离线】: 临时机械臂 [{arm_id}] 已被移除。")
                    del self.registered_arms[arm_id]
                
                self.publish_registered_arms_list()
                
        except Exception as e:
            self.get_logger().error(f"处理离线移除通知错误: {e}")


def main(args=None):
    rclpy.init(args=args)
    node = PlanningRegisterNode()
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