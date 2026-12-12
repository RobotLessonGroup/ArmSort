import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from std_srvs.srv import Trigger  # 导入标准的触发服务类型，用于“获取/查询”状态
import threading
from functools import partial  # 用于在多设备订阅/服务注册时传递 arm_id 参数

# 导入底层硬件 SDK 和配置函数
from arm_sdk.hqyj_mqtt import MQTTClient
from arm_sdk.arm_info import get_arm_info

class ArmStatusNode(Node):
    def __init__(self):
        super().__init__('arm_status_node')
        # 生产环境使用 MQTT 实际连接状态，调试时可手动开启终端模式。
        self.declare_parameter('manual_status', False)
        self.manual_status = self.get_parameter('manual_status').get_parameter_value().bool_value

        self.arms_data = {}
        # 修正 "1" 为 "AVAILABLE" 保持与状态管理器一致
        # 新增 "6", "Stop", "STOP" 对急停 Stop 状态的支持
        self.status_mapping = {
            "1": "AVAILABLE", 
            "2": "OFFLINE", 
            "3": "MAINTENANCE", 
            "4": "RECOVERY",
            "5": "BUSY",
            "6": "Stop",
            "Stop": "Stop",
            "STOP": "Stop"
        }

        # 获取配置并解析字典
        try:
            info = get_arm_info()
            if isinstance(info, dict) and 'mqtt' in info:
                normal = info.get('normal', {})
                mqtt = info.get('mqtt', {})
                
                arm_id = normal.get('name', 'Arm_A')
                ip = mqtt.get('ip', '127.0.0.1')
                port = mqtt.get('port', 1883)
                sub_t = mqtt.get('state_topic', 'state')
                pub_t = mqtt.get('control_topic', 'control')

                # 初始化机械臂并动态绑定订阅器
                self.setup_single_arm(arm_id, ip, port, sub_t, pub_t)
            else:
                self.get_logger().error("未能解析到有效的配置数据，请检查 arm_info.yml")
        except Exception as e:
            self.get_logger().error(f"加载机械臂配置失败: {e}")

        # 启动手动调试终端线程
        if self.manual_status:
            self.input_thread = threading.Thread(target=self.manual_input_loop)
            self.input_thread.daemon = True
            self.input_thread.start()

        # 创建定时器：20Hz 并行发布数据
        self.timer = self.create_timer(0.05, self.timer_callback)
        self.get_logger().info('状态回传节点启动成功...')

    def setup_single_arm(self, arm_id, ip, port, sub_t, pub_t):
        mqtt_client = MQTTClient(ip, port, sub_t, pub_t)
        # 注册该机械臂的基础结构体与发布者
        self.arms_data[arm_id] = {
            'mqtt': mqtt_client,
            'joint_pub': self.create_publisher(JointState, f'/{arm_id}/joint_states', 10),
            'status_pub': self.create_publisher(String, f'/{arm_id}/arm_status', 10),
            'manual_state_val': "AVAILABLE",
            'joint_names': [f'joint_{i+1}' for i in range(6)]
        }

        # 2. 动态为当前设备创建独立的控制 Topic 订阅器: /{arm_id}/arm_status_control
        control_topic = f'/{arm_id}/arm_status_control'
        self.arms_data[arm_id]['control_sub'] = self.create_subscription(
            String,
            control_topic,
            partial(self.status_control_callback, arm_id=arm_id),
            10
        )
        self.get_logger().info(f"已成功绑定机械臂 [{arm_id}] 的独立控制通道: {control_topic}")

        # 3. 动态开放用于获取状态的 Service 接口: /{arm_id}/get_arm_status
        get_status_service = f'/{arm_id}/get_arm_status'
        self.arms_data[arm_id]['get_status_srv'] = self.create_service(
            Trigger,
            get_status_service,
            partial(self.get_status_callback, arm_id=arm_id)
        )
        self.get_logger().info(f"已成功开放机械臂 [{arm_id}] 的状态获取服务通道: {get_status_service}")

    def status_control_callback(self, msg: String, arm_id: str):
        """
        单设备控制 Topic 的回调函数。当 GUI 界面调用 status_manager 触发本 Topic 时运行。
        """
        input_val = msg.data.strip()
        
        # 将接收到的代号映射为具体状态字符 (例如 "2" -> "OFFLINE", "5" -> "BUSY", "Stop" -> "Stop")
        target_status = self.status_mapping.get(input_val, input_val)
        if target_status.upper() == "ONLINE":
            target_status = "AVAILABLE"

        # 兼容不区分大小写的急停输入控制，直接格式化为标准的 "Stop"
        if input_val.upper() in ["STOP", "ESTOP"]:
            target_status = "Stop"

        # 状态合法性校验 (包含对 "Stop" 字符的合法判断)
        valid_statuses = set(self.status_mapping.values())
        if target_status in valid_statuses:
            self.arms_data[arm_id]['manual_state_val'] = target_status
            self.get_logger().info(
                f"[Topic 控制成功] 已将设备 {arm_id} 的手动状态更改为: {target_status}"
            )
        else:
            self.get_logger().warn(
                f"[Topic 控制失败] 尝试向 {arm_id} 写入非法状态字: {msg.data}"
            )

    def _effective_status(self, data):
        if not self.manual_status and data['mqtt'].mqtt_conn_status == "OFFLINE":
            return "OFFLINE"
        return data['manual_state_val']

    def get_status_callback(self, request, response, arm_id: str):
        """
        单设备状态获取服务的响应回调函数。
        """
        data = self.arms_data.get(arm_id)
        if data:
            effective_status = self._effective_status(data)
            response.success = True
            response.message = effective_status  # 返回状态字符串，例如 "BUSY" 或 "Stop"
        else:
            response.success = False
            response.message = f"未找到机械臂 {arm_id} 的状态数据。"
        return response

    def manual_input_loop(self):
        """
        本地手动调试终端：用于在启动节点时通过命令行手动更新状态
        """
        import time
        time.sleep(0.5)
        
        while rclpy.ok():
            ids = list(self.arms_data.keys())
            if not ids:
                time.sleep(1.0)
                continue
            try:
                print("\n================ 机械臂状态调试终端 ================")
                for i, aid in enumerate(ids):
                    print(f" [{i+1}] {aid} (当前手动状态: {self.arms_data[aid]['manual_state_val']})")
                
                choice = input("选择序号 (或输入 exit 退出) >> ").strip()
                if choice == 'exit':
                    break

                if choice.isdigit() and 1 <= int(choice) <= len(ids):
                    target = ids[int(choice)-1]
                    # 控制终端增加对 [5]BUSY 和 [6]STOP 的菜单支持
                    print(f"设置 {target}: [1]AVAILABLE [2]OFFLINE [3]MAINTENANCE [4]RECOVERY [5]BUSY [6]STOP")
                    s_idx = input("输入状态数字 >> ").strip()
                    
                    if s_idx in self.status_mapping or s_idx.upper() in ["STOP", "ESTOP"]:
                        if s_idx.upper() in ["STOP", "ESTOP"]:
                            target_status = "Stop"
                        else:
                            target_status = self.status_mapping[s_idx]
                        self.arms_data[target]['manual_state_val'] = target_status
                        print(f"[系统通知] 修改成功，{target} 状态已变更为: {target_status}")
                    else:
                        print("[错误] 输入的状态无效，请重新选择。")
            except Exception as e:
                print(f"[错误] 终端交互异常: {e}")
                break

    def timer_callback(self):
        for arm_id, data in self.arms_data.items():
            effective_status = self._effective_status(data)
            js = JointState()
            js.header.stamp = self.get_clock().now().to_msg()
            js.name = data['joint_names']
            
            if effective_status in ("AVAILABLE", "BUSY"):
                js.position = [1.0] * 6
            else:
                js.position = [0.0] * 6
            
            data['joint_pub'].publish(js)

            # =========================================================================
            # 3. 状态数据发布
            # 将统一计算后的状态直接下发到话题中
            # =========================================================================
            status_msg = String()
            status_msg.data = effective_status
            data['status_pub'].publish(status_msg)

    def destroy_node(self):
        for arm_id, data in self.arms_data.items():
            try:
                data['mqtt'].disconnect()
            except: 
                pass
        super().destroy_node()

def main(args=None):
    rclpy.init(args=args)
    node = ArmStatusNode()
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