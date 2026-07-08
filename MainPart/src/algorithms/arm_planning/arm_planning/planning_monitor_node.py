import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from rclpy.qos import QoSProfile, DurabilityPolicy
from std_srvs.srv import Trigger
import json

class PlanningMonitorNode(Node):
    def __init__(self):
        super().__init__('planning_monitor_node')
        self.get_logger().info('多机全局状态监控聚合中心启动中...')

        self.subs = {}
        self.arm_statuses = {}

        self.status_translation = {
            "AVAILABLE": "🟢 上线 [AVAILABLE]",
            "OFFLINE": "🔴 离线 [OFFLINE]",
            "MAINTENANCE": "🟡 检修 [MAINTENANCE]",
            "RECOVERY": "🔵 故障恢复 [RECOVERY]"
        }

        # 1. 订阅全局设备注册表（Transient Local QoS）
        qos_profile = QoSProfile(
            depth=1,
            durability=DurabilityPolicy.TRANSIENT_LOCAL
        )
        self.registry_sub = self.create_subscription(
            String,
            '/registered_arms_list',
            self.registry_callback,
            qos_profile
        )

        # 2. GUI 数据广播通道
        self.global_status_pub = self.create_publisher(String, '/global_arm_status', 10)

        # 3. 创建固定的客户端，避免在运行中重复、并发地创建同名临时节点
        self.registry_client = self.create_client(Trigger, '/get_registered_arms')
        # 用于记录正在进行的异步请求，防止在同一个服务未响应前重复发送
        self.waiting_for_registry = False

        # 4. 定时打包发送给 GUI (2Hz)
        self.timer = self.create_timer(0.5, self.publish_global_status)
        self.get_logger().info('多机动态监控节点已初始化。')

    def registry_callback(self, msg):
        try:
            registered_data = json.loads(msg.data)
            active_arm_ids = {info.get('name') for info in registered_data.values() if info.get('name')}

            self.get_logger().info(f"收到注册表通知，当前注册在线机器数: {len(active_arm_ids)}")

            # 1) 动态创建新上线的设备订阅
            for arm_id in active_arm_ids:
                if arm_id not in self.subs:
                    self.get_logger().info(f"【发现新机器】: 正在为 [{arm_id}] 动态创建监控订阅...")
                    
                    self.arm_statuses[arm_id] = {
                        "connection": "OFFLINE",
                        "conn_flag": 0.0,
                        "arm_status": "未知"
                    }

                    # 动态创建订阅
                    joint_sub = self.create_subscription(
                        JointState,
                        f'/{arm_id}/joint_states',
                        lambda msg, aid=arm_id: self.joint_callback(msg, aid),
                        10
                    )
                    status_sub = self.create_subscription(
                        String,
                        f'/{arm_id}/arm_status',
                        lambda msg, aid=arm_id: self.status_callback(msg, aid),
                        10
                    )

                    self.subs[arm_id] = {
                        'joint': joint_sub,
                        'status': status_sub
                    }

            # 2) 销毁下线设备的订阅
            to_remove = [aid for aid in self.subs if aid not in active_arm_ids]
            for arm_id in to_remove:
                self.get_logger().warn(f"【设备下线】: 正在释放 [{arm_id}] 的监控资源...")
                self.destroy_subscription(self.subs[arm_id]['joint'])
                self.destroy_subscription(self.subs[arm_id]['status'])
                del self.subs[arm_id]
                if arm_id in self.arm_statuses:
                    del self.arm_statuses[arm_id]

        except Exception as e:
            self.get_logger().error(f"解析注册表广播发生异常: {e}")

    def joint_callback(self, msg, arm_id):
        try:
            conn_flag = msg.position[0] if len(msg.position) > 0 else 0.0
            is_connected = "AVAILABLE" if conn_flag == 1.0 else "OFFLINE"
            
            if arm_id in self.arm_statuses:
                self.arm_statuses[arm_id]["connection"] = is_connected
                self.arm_statuses[arm_id]["conn_flag"] = conn_flag
        except Exception as e:
            self.get_logger().error(f'[{arm_id}] 解析 joint_status 失败: {e}')

    def status_callback(self, msg, arm_id):
        try:
            zh_status = self.status_translation.get(msg.data, msg.data)
            if arm_id in self.arm_statuses:
                self.arm_statuses[arm_id]["arm_status"] = zh_status
        except Exception as e:
            self.get_logger().error(f'[{arm_id}] 解析 arm_status 失败: {e}')

    def publish_global_status(self):
        try:
            # 1. 尝试触发异步获取在线机械臂列表的请求
            self.trigger_async_registry_query()

            # 2. 直接将内存中的最新状态打包发给 GUI（实现真正的非阻塞运行）
            msg = String()
            msg.data = json.dumps(self.arm_statuses)
            self.global_status_pub.publish(msg)
        except Exception as e:
            self.get_logger().error(f"打包发布全局状态发生异常: {e}")

    def trigger_async_registry_query(self):
        """
        以完全非阻塞的方式发起异步服务呼叫。
        如果服务未准备好或上一次呼叫还没结束，直接跳过，绝不卡死线程。
        """
        if self.waiting_for_registry:
            return

        if not self.registry_client.service_is_ready():
            # 注册中心服务还没准备好，静默跳过，等待其上线
            return

        self.waiting_for_registry = True
        req = Trigger.Request()
        
        # 异步调用并注册回调函数，当服务响应时会自动进入该回调
        future = self.registry_client.call_async(req)
        future.add_done_callback(self.registry_service_callback)

    def registry_service_callback(self, future):
        """
        处理注册中心异步返回的数据
        """
        self.waiting_for_registry = False
        try:
            result = future.result()
            if result and result.success:
                arms_dict = json.loads(result.message)
                # 在这里更新你的 active 机械臂状态基础信息
                for sn, info in arms_dict.items():
                    arm_id = info.get('name')
                    if arm_id and arm_id not in self.arm_statuses:
                        self.arm_statuses[arm_id] = {
                            "connection": "OFFLINE",
                            "conn_flag": 0.0,
                            "arm_status": "未知"
                        }
            else:
                self.get_logger().warn("异步请求注册中心成功，但其返回失败状态。")
        except Exception as e:
            self.get_logger().error(f"异步解析注册中心数据失败: {e}")


def main(args=None):
    rclpy.init(args=args)
    node = PlanningMonitorNode()
    
    # 异步架构下，即使使用默认的单线程执行器（SingleThreadedExecutor）也会非常流畅稳定
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()