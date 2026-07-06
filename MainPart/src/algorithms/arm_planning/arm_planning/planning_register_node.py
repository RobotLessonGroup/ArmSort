import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from std_srvs.srv import Trigger  # 用于主动查询服务
from rclpy.qos import QoSProfile, DurabilityPolicy  # 用于配置历史缓存广播话题
import json
import os
import yaml

class PlanningRegisterNode(Node):
    def __init__(self):
        super().__init__('planning_register_node')
        self.get_logger().info('机械臂全局注册中心（轻量版）启动中...')

        # GUI 窗体当前是否活跃（由监控节点判定并通知）
        self.gui_active = False

        # 1. 加载本地配置文件中预置的机械臂列表
        self.configured_arms = self._load_configured_arms()

        # 2. 注册表：键为唯一序列号 (serial_no)，值为机械臂属性字典
        self.registered_arms = {}
        for sn, arm_info in self.configured_arms.items():
            self.registered_arms[sn] = arm_info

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
        """
        从 ~/.smartarm/arm_tasks.yml 加载预配置的机械臂信息
        """
        yaml_path = os.path.expanduser('~/.smartarm/arm_tasks.yml')
        configured_arms = {}
        if not os.path.exists(yaml_path):
            self.get_logger().warn(f"未找到配置文件: {yaml_path}，将跳过预置设备加载。")
            return configured_arms

        try:
            with open(yaml_path, 'r', encoding='utf-8') as f:
                config_data = yaml.safe_load(f)
            
            def extract_arms_recursive(data):
                found = {}
                if isinstance(data, dict):
                    if 'serial_no' in data and data['serial_no']:
                        sn = str(data['serial_no'])
                        found[sn] = {
                            "name": data.get("name", f"configured_arm_{sn}"),
                            "production_date": data.get("production_date"),
                            "types_of_robotic_arms": data.get("types_of_robotic_arms"),
                            "ip": data.get("ip"),
                            "port": data.get("port"),
                            "status": "offline"
                        }
                    for k, v in data.items():
                        found.update(extract_arms_recursive(v))
                elif isinstance(data, list):
                    for item in data:
                        found.update(extract_arms_recursive(item))
                return found

            configured_arms = extract_arms_recursive(config_data)
            self.get_logger().info(f"成功预载入 {len(configured_arms)} 个机械臂配置。")
        except Exception as e:
            self.get_logger().error(f"解析配置文件 {yaml_path} 失败: {e}")
        
        return configured_arms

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
        处理下位机的上线注册请求
        """
        try:
            data = json.loads(msg.data)
            serial_no = data.get("serial_no")
            name = data.get("name", "unknown_arm")
            
            if not serial_no:
                return

            is_new = serial_no not in self.registered_arms
            is_offline = not is_new and self.registered_arms[serial_no].get("status") == "offline"

            if is_new or is_offline:
                action_str = "🆕 临时设备注册" if is_new else "🟢 预置设备激活"
                self.get_logger().info(
                    f"【{action_str}】: 名称={name} | SN={serial_no} | 底层 IP={data.get('ip', 'N/A')}"
                )
                
                self.registered_arms[serial_no] = {
                    "name": name,
                    "production_date": data.get("production_date"),
                    "types_of_robotic_arms": data.get("types_of_robotic_arms"),
                    "ip": data.get("ip"),
                    "port": data.get("port"),
                    "status": "online"
                }

                # 触发监控中心开始针对此新设备的心跳 Ping 呼叫
                discovered_msg = String()
                discovered_msg.data = msg.data
                self.discovered_pub.publish(discovered_msg)
                
                self.publish_registered_arms_list()
            else:
                self.registered_arms[serial_no].update({
                    "name": name,
                    "production_date": data.get("production_date", self.registered_arms[serial_no].get("production_date")),
                    "types_of_robotic_arms": data.get("types_of_robotic_arms", self.registered_arms[serial_no].get("types_of_robotic_arms")),
                    "ip": data.get("ip", self.registered_arms[serial_no].get("ip")),
                    "port": data.get("port", self.registered_arms[serial_no].get("port")),
                    "status": "online"
                })

            # 检测是否属于未配置的机械臂。如果是，且当前 GUI 处于激活状态，则引导注册
            if serial_no not in self.configured_arms:
                if self.gui_active:
                    self.get_logger().info(f"【⚠️ 检测到未配置设备】: SN={serial_no} 缺失于 yml，正在发送引导话题至 GUI...")
                    gui_msg = String()
                    gui_msg.data = json.dumps({
                        "serial_no": serial_no,
                        "name": name,
                        "production_date": data.get("production_date"),
                        "types_of_robotic_arms": data.get("types_of_robotic_arms"),
                        "ip": data.get("ip"),
                        "port": data.get("port")
                    })
                    self.gui_register_pub.publish(gui_msg)
                else:
                    self.get_logger().warn(f"【⚠️ 检测到未配置设备】: SN={serial_no} 缺失于 yml，由于当前没有打开的 GUI 窗口，已略过。")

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
            
            if serial_no in self.registered_arms:
                if serial_no in self.configured_arms:
                    self.get_logger().warn(f"【🟡 预置设备离线】: 机械臂 [{name}] (SN: {serial_no}) 离线，状态修改为 offline。")
                    self.registered_arms[serial_no]["status"] = "offline"
                else:
                    self.get_logger().warn(f"【🔴 临时设备离线】: 临时机械臂 [{name}] (SN: {serial_no}) 已被移除。")
                    del self.registered_arms[serial_no]
                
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
        rclpy.shutdown()

if __name__ == '__main__':
    main()