import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from arm_planning.registry import RegistryWatcher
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

        self.registry = RegistryWatcher(self, self._sync_registry)
        self.global_status_pub = self.create_publisher(String, '/global_arm_status', 1)
        self.timer = self.create_timer(0.5, self.publish_global_status)

    def _sync_registry(self, registry):
        """话题和服务使用同一个注册表快照。断联时清除最后一帧的在线状态。"""
        arms = {info['name']: info for info in registry.values() if info.get('name')}
        for arm_id in set(self.arm_statuses) - arms.keys():
            del self.arm_statuses[arm_id]
        for arm_id, info in arms.items():
            status = self.arm_statuses.setdefault(arm_id, {
                "connection": "OFFLINE", "conn_flag": 0.0, "arm_status": "未知"
            })
            status["types_of_robotic_arms"] = info.get("types_of_robotic_arms") or ""
            if info.get("status") == "offline":
                status.update(connection="OFFLINE", conn_flag=0.0, arm_status="OFFLINE")
                continue
            if arm_id not in self.subs:
                self.subs[arm_id] = {
                    "joint": self.create_subscription(
                        JointState, f'/{arm_id}/joint_states',
                        lambda msg, aid=arm_id: self.joint_callback(msg, aid), 10),
                    "status": self.create_subscription(
                        String, f'/{arm_id}/arm_status',
                        lambda msg, aid=arm_id: self.status_callback(msg, aid), 10),
                }

        for arm_id in list(self.subs):
            if arm_id not in arms or arms[arm_id].get("status") == "offline":
                for sub in self.subs.pop(arm_id).values():
                    self.destroy_subscription(sub)

    def joint_callback(self, msg, arm_id):
        if arm_id not in self.subs:
            return
        status = self.arm_statuses[arm_id]
        flag = msg.position[0] if msg.position else 0.0
        status["conn_flag"] = flag
        # 兼容旧驱动在 BUSY 时也发送 0 的情况，不能将忙碌设备判成断联。
        if status["arm_status"] == "BUSY":
            status["connection"] = "BUSY"
        else:
            status["connection"] = "AVAILABLE" if flag == 1.0 else "OFFLINE"

    def status_callback(self, msg, arm_id):
        if arm_id not in self.subs:
            return
        status = self.arm_statuses[arm_id]
        raw = msg.data.strip()
        if raw == "5":
            raw = "BUSY"
        status["arm_status"] = self.status_translation.get(raw, raw)
        if raw == "BUSY":
            status["connection"] = "BUSY"
        elif raw in ("AVAILABLE", "ONLINE", "1") and status["conn_flag"] == 1.0:
            status["connection"] = "AVAILABLE"
        else:
            status["connection"] = "OFFLINE"

    def publish_global_status(self):
        if self.global_status_pub.get_subscription_count():
            msg = String()
            msg.data = json.dumps(self.arm_statuses, ensure_ascii=False)
            self.global_status_pub.publish(msg)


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
        if rclpy.ok():
            rclpy.shutdown()

if __name__ == '__main__':
    main()