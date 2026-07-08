import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import json
import threading

class StatusSubscriberNode(Node):
    """
    内部订阅节点：后台自动接收和解析全局聚合状态数据
    """
    def __init__(self, callback_on_update=None):
        super().__init__('gui_status_subscriber_node')
        self.latest_status = {}
        self.callback_on_update = callback_on_update

        # 订阅由监控聚合节点发布的统一全局状态话题
        self.sub = self.create_subscription(
            String,
            '/global_arm_status',
            self.status_callback,
            10
        )
        self.get_logger().info("GUI 状态控制器已创建，订阅话题: /global_arm_status")

    def status_callback(self, msg):
        try:
            # 解析最新的所有机器人状态字典
            data = json.loads(msg.data)
            self.latest_status = data
            
            # 如果注册了外部回调函数，则进行通知
            if self.callback_on_update:
                self.callback_on_update(data)
        except Exception as e:
            self.get_logger().error(f"解析全局聚合状态数据失败: {e}")


class GlobalStatusController:
    """
    【核心控制器接口】：专供 GUI 调用的接口包装器
    """
    def __init__(self, callback_on_update=None):
        # 1. 确保 rclpy 环境就绪
        if not rclpy.ok():
            rclpy.init()

        # 2. 实例化后台节点
        self.node = StatusSubscriberNode(callback_on_update)
        
        # 3. 启动后台独立线程，防止阻塞 GUI 渲染主线程
        self._stop_event = threading.Event()
        self._spin_thread = threading.Thread(target=self._spin_loop, daemon=True)
        self._spin_thread.start()

    def _spin_loop(self):
        """后台轮询循环"""
        executor = rclpy.executors.SingleThreadedExecutor()
        executor.add_node(self.node)
        while rclpy.ok() and not self._stop_event.is_set():
            executor.spin_once(timeout_sec=0.01)
        executor.remove_node(self.node)

    def get_all_statuses(self) -> dict:
        """
        【GUI 查询接口 1】：获取当前所有在线机械臂的状态信息字典
        :return: 字典格式，如 {"Arm_A": {"connection": "ONLINE", "conn_flag": 1.0, "arm_status": "🟢 上线"}}
        """
        return self.node.latest_status

    def get_arm_status(self, arm_id: str) -> dict:
        """
        【GUI 查询接口 2】：获取指定机械臂的详细状态
        :return: 字典格式，如 {"connection": "ONLINE", "conn_flag": 1.0, "arm_status": "🟢 上线"}。若不存在返回 {}
        """
        return self.node.latest_status.get(arm_id, {})

    def is_arm_online(self, arm_id: str) -> bool:
        """
        【GUI 查询接口 3】：快速判断指定机械臂是否在线
        """
        arm_data = self.get_arm_status(arm_id)
        # MainPart planning_monitor_node 中 connection 值为 "AVAILABLE" / "OFFLINE"
        return arm_data.get("connection") == "AVAILABLE"

    def destroy(self):
        """
        【生命周期接口】：关闭界面时，安全退出后台 ROS 2 监听线程
        """
        self._stop_event.set()
        if self._spin_thread.is_alive():
            self._spin_thread.join(timeout=1.0)
        self.node.destroy_node()