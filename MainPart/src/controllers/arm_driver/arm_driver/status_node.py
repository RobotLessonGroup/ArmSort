import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import String
import threading
import sys
import json
import math

# 1. 导入底层硬件 SDK
from arm_sdk.hqyj_mqtt import MQTTClient
# 2. 导入机械臂信息获取函数
from arm_sdk.arm_info import get_arm_info

class ArmStatusNode(Node):
    def __init__(self):
        super().__init__('arm_status_node')
        # 默认直接开启手动模式，确保你 ros2 run 就能看到菜单
        self.declare_parameter('manual_status', True)
        self.manual_status = self.get_parameter('manual_status').get_parameter_value().bool_value

        self.arms_data = {}
        self.status_mapping = {"1": "ONLINE", "2": "OFFLINE", "3": "MAINTENANCE", "4": "RECOVERY"}

        # 获取配置并解析字典
        try:
            info = get_arm_info()
            # 严格适配你 arm_info.py 的字典结构
            if isinstance(info, dict) and 'mqtt' in info:
                normal = info.get('normal', {})
                mqtt = info.get('mqtt', {})
                
                arm_id = normal.get('name', 'Arm_A')
                ip = mqtt.get('ip', '127.0.0.1')
                port = mqtt.get('port', 1883)
                sub_t = mqtt.get('state_topic', 'state')
                pub_t = mqtt.get('control_topic', 'control')

                # 初始化机械臂资源
                self.setup_single_arm(arm_id, ip, port, sub_t, pub_t)
            else:
                self.get_logger().error("未能解析到有效的配置数据，请检查 arm_info.yml")
        except Exception as e:
            self.get_logger().error(f"加载机械臂配置失败: {e}")

        # 启动手动调试线程 (只要启动节点就运行)
        self.input_thread = threading.Thread(target=self.manual_input_loop)
        self.input_thread.daemon = True
        self.input_thread.start()

        # 创建定时器：20Hz 并行发布数据
        self.timer = self.create_timer(0.05, self.timer_callback)
        self.get_logger().info('状态回传节点启动中...')

    def setup_single_arm(self, arm_id, ip, port, sub_t, pub_t):
        # 实例化
        mqtt_client = MQTTClient(ip, port, sub_t, pub_t)
        
        # 运行时存储
        mqtt_client.latest_angles_rad = [0.0] * 6
        mqtt_client.mqtt_conn_status = "OFFLINE" # 初始由 on_connect 接管

        # --- 核心判定：只看 on_connect ---
        def patch_on_connect(client_obj, userdata, flags, rc):
            if rc == 0:
                # 为了不干扰你的菜单显示，把这个打印稍微缩减
                print(f"\n[系统通知] {arm_id} MQTT连接成功 (rc=0)")
                mqtt_client.mqtt_conn_status = "ONLINE"
            else:
                print(f"\n[系统通知] {arm_id} MQTT连接失败 (rc={rc})")
                mqtt_client.mqtt_conn_status = "OFFLINE"

        def patch_on_message(client_obj, userdata, msg):
            try:
                payload = json.loads(msg.payload.decode())
                if "version_2_0" in payload:
                    data_list = payload["version_2_0"].get("data", [])
                    for item in data_list:
                        if item.get("data_attr") == "angle":
                            raw = item.get("data_val", [])
                            mqtt_client.latest_angles_rad = [
                                (float(v) - 500.0) / 500.0 * (math.pi / 2.0) for v in raw
                            ]
            except: pass

        mqtt_client.client.on_connect = patch_on_connect
        mqtt_client.client.on_message = patch_on_message

        # 注册发布者
        self.arms_data[arm_id] = {
            'mqtt': mqtt_client,
            'joint_pub': self.create_publisher(JointState, f'/{arm_id}/joint_states', 10),
            'status_pub': self.create_publisher(String, f'/{arm_id}/arm_status', 10),
            'manual_state_val': "ONLINE",
            'joint_names': [f'joint_{i+1}' for i in range(6)]
        }

    def manual_input_loop(self):
        """
        你要的调试终端代码，强制在这里运行
        """
        # 等待初始化完成
        import time
        time.sleep(1)
        
        ids = list(self.arms_data.keys())
        while rclpy.ok():
            try:
                # 打印菜单
                print("\n================ 机械臂状态调试终端 ================")
                for i, aid in enumerate(ids):
                    print(f" [{i+1}] {aid} (当前手动状态: {self.arms_data[aid]['manual_state_val']})")
                
                choice = input("选择序号 >> ").strip()
                if choice.isdigit() and 1 <= int(choice) <= len(ids):
                    target = ids[int(choice)-1]
                    print(f"设置 {target}: [1]ONLINE [2]OFFLINE [3]MAINTENANCE [4]RECOVERY")
                    s_idx = input("输入状态数字 >> ").strip()
                    if s_idx in self.status_mapping:
                        self.arms_data[target]['manual_state_val'] = self.status_mapping[s_idx]
                elif choice == 'exit':
                    break
            except Exception:
                break

    def timer_callback(self):
        """
        并行发布：角度和状态在同一个循环里并行发出
        """
        for arm_id, data in self.arms_data.items():
            # 1. 发布角度
            js = JointState()
            js.header.stamp = self.get_clock().now().to_msg()
            js.name = data['joint_names']
            js.position = data['mqtt'].latest_angles_rad
            data['joint_pub'].publish(js)

            # 2. 发布状态
            status_msg = String()
            if self.manual_status:
                # 调试模式由 manual_state_val 决定
                status_msg.data = data['manual_state_val']
            else:
                # 正常模式由 on_connect 决定
                status_msg.data = data['mqtt'].mqtt_conn_status
            
            data['status_pub'].publish(status_msg)

    def destroy_node(self):
        for arm_id, data in self.arms_data.items():
            try:
                data['mqtt'].client.disconnect()
            except: pass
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
        rclpy.shutdown()

if __name__ == '__main__':
    main()