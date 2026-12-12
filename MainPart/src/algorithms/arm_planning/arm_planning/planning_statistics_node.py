#!/usr/bin/env python3
import os
import json
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String

# =========================================================================
# 导入服务接口（若采用途径 B 快速验证，请取消下面 example_interfaces 的注释并注释掉 arm_interfaces）
# =========================================================================
from arm_interfaces.srv import AddClassCount
# from example_interfaces.srv import AddTwoInts as AddClassCount

class StatisticsNode(Node):

    def __init__(self):
        super().__init__('statistics_node')
        self.get_logger().info("全局服务动态统计中心启动中...")

        # 1. 活跃机械臂信息维护表
        # 结构: { robot_name: { "serial_no": str, "statistics": dict, "service": Service, "db_path": str } }
        self.active_arms = {}

        # 2. 本地持久化配置目录
        self.db_dir = os.path.join(os.path.expanduser('~'), '.smartarm')
        os.makedirs(self.db_dir, exist_ok=True)

        # 3. 初始化全局累计计数与文件
        self.global_db_path = os.path.join(self.db_dir, 'class_statistics_global.json')
        self.global_statistics = self.load_statistics(self.global_db_path)

        # 4. 创建【唯一】的全局统计数据发布者 Topic
        self.topic_name = '/class_statistics_summary'
        self.stats_pub = self.create_publisher(
            String,
            self.topic_name,
            10
        )
        self.get_logger().info(f"全局统计广播话题创建成功: {self.topic_name}")

        # 5. 订阅注册中心发来的“新发现机械臂”通知（动态创建专属服务端）
        self.discovered_sub = self.create_subscription(
            String,
            '/arm_discovered',
            self.arm_discovered_callback,
            10
        )

        self.registry_sub = self.create_subscription(
            String, '/registered_arms_list', self.registry_callback,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))

        # 6. 订阅设备离线通知话题（用于动态释放专属服务端资源）
        self.offline_sub = self.create_subscription(
            String,
            '/arm_offline',
            self.arm_offline_callback,
            10
        )

        # 7. 定时发布定时器（每 2.0 秒自动广播一次最新全局统计，保障新上线节点正常同步状态）
        self.timer = self.create_timer(2.0, self.publish_statistics_callback)

    def registry_callback(self, msg):
        """统计节点重启后，从保留快照恢复服务。"""
        try:
            for info in json.loads(msg.data).values():
                if info.get("status") == "online" and info.get("name") not in self.active_arms:
                    self.arm_discovered_callback(String(data=json.dumps(info)))
        except (ValueError, AttributeError, TypeError) as exc:
            self.get_logger().warn(f"解析设备列表失败: {exc}")

    def arm_discovered_callback(self, msg):
        """
        接收新设备通知，动态开辟专属的 Service 服务端
        """
        try:
            data = json.loads(msg.data)
            robot_name = data.get("name")
            serial_no = data.get("serial_no")

            if not robot_name or not serial_no:
                return

            if robot_name in self.active_arms:
                return

            self.get_logger().info(f"【🎉 发现机械臂】: 检测到 [{robot_name}] 上线，开始动态建立专属统计服务。")

            # A. 为该机械臂加载或初始化其专属本地数据库
            db_path = os.path.join(self.db_dir, f'class_statistics_{robot_name}.json')
            statistics = self.load_statistics(db_path)

            # B. 动态创建专属 Service 服务端（如 /Arm_A/add_class_count）
            # 使用 lambda 闭包将当前 robot_name 绑定到回调函数中
            service_topic = f'/{robot_name}/add_class_count'
            service_server = self.create_service(
                AddClassCount,
                service_topic,
                lambda req, resp, name=robot_name: self.add_class_count_callback(req, resp, name)
            )

            # C. 记入活跃列表 (不再单独创建发布者)
            self.active_arms[robot_name] = {
                "serial_no": serial_no,
                "statistics": statistics,
                "service": service_server,
                "db_path": db_path
            }

            self.get_logger().info(f"[{robot_name}] 统计服务端创建成功！")
            
            # 立即发布一次最新的全局统计数据，并在控制台输出
            self.publish_statistics_callback()
            self.print_statistics(robot_name)

        except Exception as e:
            self.get_logger().error(f"动态初始化新机械臂统计服务失败: {e}")

    def arm_offline_callback(self, msg):
        """
        接收设备离线通知，释放对应 Service 服务端，但保留全局与单机本地数据
        """
        try:
            data = json.loads(msg.data)
            robot_name = data.get("name")

            if robot_name in self.active_arms:
                self.get_logger().warn(f"【🔴 机械臂下线通知】: 释放 [{robot_name}] 专属统计服务资源。")
                info = self.active_arms[robot_name]

                # 仅销毁并释放服务，全局发布者不受影响
                self.destroy_service(info["service"])

                # 从活跃设备列表中移除
                del self.active_arms[robot_name]

        except Exception as e:
            self.get_logger().error(f"处理机械臂下线统计清理失败: {e}")

    def load_statistics(self, db_path):
        """从本地 JSON 加载现有的历史计数"""
        if os.path.exists(db_path):
            try:
                with open(db_path, 'r') as f:
                    data = json.load(f)
                    return {int(k): int(v) for k, v in data.items()}
            except Exception as e:
                self.get_logger().error(f"读取本地统计文件 {db_path} 失败: {e}，将初始化空数据。")
        return {}

    def save_statistics(self, robot_name):
        """将当前设备的计数保存到对应的本地 JSON 中"""
        arm_info = self.active_arms.get(robot_name)
        if not arm_info:
            return
        try:
            with open(arm_info["db_path"], 'w') as f:
                json.dump(arm_info["statistics"], f, indent=4)
        except Exception as e:
            self.get_logger().error(f"[{robot_name}] 本地统计保存失败: {e}")

    def save_global_statistics(self):
        """将全局累计计数保存到本地 JSON 中"""
        try:
            with open(self.global_db_path, 'w') as f:
                json.dump(self.global_statistics, f, indent=4)
        except Exception as e:
            self.get_logger().error(f"全局累计统计保存失败: {e}")

    def publish_statistics_callback(self):
        """将【全局】统计数据序列化并发布到唯一的全局 Topic 中"""
        msg = String()
        # 将整型 Key 序列化为 JSON 字符串
        msg.data = json.dumps(self.global_statistics)
        self.stats_pub.publish(msg)

    def add_class_count_callback(self, request, response, robot_name):
        """处理加算服务请求的回调函数"""
        # 如果是途径 B，请将下面的 request.class_id 改为 request.a，request.increment 改为 request.b
        class_id = request.class_id
        increment = request.increment

        arm_info = self.active_arms.get(robot_name)
        if not arm_info:
            self.get_logger().error(f"收到未在活跃表中的机械臂 [{robot_name}] 统计请求！")
            response.success = False
            return response

        # 1. 更新并保存单台机械臂的统计
        statistics = arm_info["statistics"]
        if class_id not in statistics:
            statistics[class_id] = 0
        statistics[class_id] += increment
        self.save_statistics(robot_name)

        # 2. 更新并保存全局累计统计
        if class_id not in self.global_statistics:
            self.global_statistics[class_id] = 0
        self.global_statistics[class_id] += increment
        self.save_global_statistics()

        # 3. 立即对外广播最新的【全局】数据
        self.publish_statistics_callback()

        self.get_logger().info(f"【计数统计】[{robot_name}] 类别 {class_id} 成功抓取，当前计数值累加 +{increment}")
        self.print_statistics(robot_name)

        # 填充反馈（如果是途径 B，response.success 不需填充，且 response.current_count 改为 response.sum）
        response.success = True
        response.current_count = statistics[class_id]
        return response

    def print_statistics(self, robot_name):
        """在控制台输出当前机械臂及全局的抓取数据"""
        arm_info = self.active_arms.get(robot_name)
        if not arm_info:
            return

        self.get_logger().info("================ 物品抓取成功统计数据 ================")
        
        # 打印单机数据
        statistics = arm_info["statistics"]
        self.get_logger().info(f"  >>> 机械臂 [{robot_name}] 累计抓取:")
        if not statistics:
            self.get_logger().info("      [暂无数据记录]")
        else:
            for cid, count in sorted(statistics.items()):
                self.get_logger().info(f"      物品类别 ID {cid:02d}: {count} 次")

        # 打印全局总累计数据
        self.get_logger().info("  >>> 全局（所有机械臂）总计抓取:")
        if not self.global_statistics:
            self.get_logger().info("      [暂无全局数据记录]")
        else:
            for cid, count in sorted(self.global_statistics.items()):
                self.get_logger().info(f"      物品类别 ID {cid:02d}: {count} 次")
                
        self.get_logger().info("==========================================================")


def main(args=None):
    rclpy.init(args=args)
    node = StatisticsNode()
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