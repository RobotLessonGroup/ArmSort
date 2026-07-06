#!/usr/bin/env python3
import os
import json
import rclpy
from rclpy.node import Node
from std_msgs.msg import String  # 引入标准 String 消息类型

# =========================================================================
# 导入服务接口（若采用途径 B 快速验证，请取消下面 example_interfaces 的注释并注释掉 arm_interfaces）
# =========================================================================
from arm_interfaces.srv import AddClassCount
# from example_interfaces.srv import AddTwoInts as AddClassCount

class StatisticsNode(Node):

    def __init__(self):
        super().__init__('statistics_node')

        # 1. 获取机械臂名字前缀
        self.declare_parameter('arm_id', 'arm_default')
        self.arm_id = self.get_parameter('arm_id').get_parameter_value().string_value

        # 2. 配置文件本地持久化，防止节点关闭后计数清零
        self.db_dir = os.path.join(os.path.expanduser('~'), '.smartarm')
        os.makedirs(self.db_dir, exist_ok=True)
        self.db_path = os.path.join(self.db_dir, f'class_statistics_{self.arm_id}.json')

        # 载入或初始化本地字典
        self.statistics = self.load_statistics()

        # 3. 创建 Service 服务端
        service_topic = f'/{self.arm_id}/add_class_count'
        self.srv = self.create_service(
            AddClassCount,
            service_topic,
            self.add_class_count_callback
        )
        self.get_logger().info(f"统计服务启动成功，监听话题为: {service_topic}")

        # 4. 创建统计数据发布者 Topic
        # 采用 std_msgs/String 将统计字典序列化为 JSON 发布，高度兼容、免编译
        self.topic_name = f'/{self.arm_id}/class_statistics_summary'
        self.stats_pub = self.create_publisher(
            String,
            self.topic_name,
            10
        )
        self.get_logger().info(f"统计数据广播话题创建成功: {self.topic_name}")

        # 5. 创建定时发布定时器（每 2.0 秒自动广播一次最新统计，保障新上线节点正常同步状态）
        self.timer = self.create_timer(2.0, self.publish_statistics_callback)

        self.print_statistics()

    def load_statistics(self):
        """从本地 JSON 加载现有的历史计数"""
        if os.path.exists(self.db_path):
            try:
                with open(self.db_path, 'r') as f:
                    data = json.load(f)
                    # JSON 中的 Key 默认为 String，需转化为 Int 类型
                    return {int(k): int(v) for k, v in data.items()}
            except Exception as e:
                self.get_logger().error(f"读取本地统计文件失败: {e}，将使用空数据初始化。")
        return {}

    def save_statistics(self):
        """将当前计数保存到本地 JSON 中"""
        try:
            with open(self.db_path, 'w') as f:
                json.dump(self.statistics, f, indent=4)
        except Exception as e:
            self.get_logger().error(f"本地统计文件保存失败: {e}")

    def publish_statistics_callback(self):
        """将统计数据序列化并发布到 Topic 中"""
        msg = String()
        # 由于字典 Key 是整数，json.dumps 序列化后 Key 会变成字符串
        msg.data = json.dumps(self.statistics)
        self.stats_pub.publish(msg)

    def add_class_count_callback(self, request, response):
        """处理加算服务请求的回调函数"""
        # 如果是途径 B，请将下面的 request.class_id 改为 request.a，request.increment 改为 request.b
        class_id = request.class_id
        increment = request.increment

        # 加算操作
        if class_id not in self.statistics:
            self.statistics[class_id] = 0
        self.statistics[class_id] += increment

        # 保存持久化数据并立即对外广播最新数据
        self.save_statistics()
        self.publish_statistics_callback()

        self.get_logger().info(f"【计数统计】类别 {class_id} 成功抓取，当前计数值累加 +{increment}")
        self.print_statistics()

        # 填充反馈（如果是途径 B，response.success 不需填充，且 response.current_count 改为 response.sum）
        response.success = True
        response.current_count = self.statistics[class_id]
        return response

    def print_statistics(self):
        """在控制台输出当前的抓取数据"""
        self.get_logger().info("================ 当前物品抓取成功统计数据 ================")
        if not self.statistics:
            self.get_logger().info("  [暂无数据记录]")
        else:
            for cid, count in sorted(self.statistics.items()):
                self.get_logger().info(f"  物品类别 ID {cid:02d}: 共成功抓取 {count} 次")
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
        rclpy.shutdown()


if __name__ == '__main__':
    main()