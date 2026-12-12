import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import json
import time
from .executor import GuiExecutor

class StatusSubscriberNode(Node):
    """
    内部订阅节点：后台自动接收和解析全局聚合状态数据
    """
    def __init__(self, callback_on_update=None):
        super().__init__('gui_status_subscriber_node')
        self.latest_status = {}
        self.received_at = None
        self.callback_on_update = callback_on_update

        # 订阅由监控聚合节点发布的统一全局状态话题
        self.sub = self.create_subscription(
            String,
            '/global_arm_status',
            self.status_callback,
            1
        )
        self.get_logger().info("GUI 状态控制器已创建，订阅话题: /global_arm_status")

    def status_callback(self, msg):
        try:
            # 解析最新的所有机器人状态字典
            data = json.loads(msg.data)
            if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
                return
            self.latest_status = data
            self.received_at = time.monotonic()
            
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
        self._controls = {}
        
        # 3. 启动后台独立线程，防止阻塞 GUI 渲染主线程
        self._runner = GuiExecutor.attach(self.node)

    def prepare_controls(self, arms):
        """设备上线时预先完成 DDS 发现，按钮回调无需休眠等待。"""
        names = {name for name in arms if name}
        for name in self._controls.keys() - names:
            self.node.destroy_publisher(self._controls.pop(name))
        for name in names - self._controls.keys():
            self._controls[name] = self.node.create_publisher(
                String, f'/{name}/arm_status_control', 10)

    def publish_control(self, name, code):
        pub = self._controls.get(name)
        if pub is None or not pub.get_subscription_count():
            raise RuntimeError(f"未发现 {name} 的状态控制订阅者，未发送指令")
        pub.publish(String(data=code))

    def get_all_statuses(self) -> dict:
        """
        【GUI 查询接口 1】：获取当前所有在线机械臂的状态信息字典
        :return: 字典格式，如 {"Arm_A": {"connection": "ONLINE", "conn_flag": 1.0, "arm_status": "🟢 上线"}}
        """
        if self.node.received_at is None or time.monotonic() - self.node.received_at > 3.0:
            return {}
        return self.node.latest_status

    def get_arm_status(self, arm_id: str) -> dict:
        """
        【GUI 查询接口 2】：获取指定机械臂的详细状态
        :return: 字典格式，如 {"connection": "ONLINE", "conn_flag": 1.0, "arm_status": "🟢 上线"}。若不存在返回 {}
        """
        return self.get_all_statuses().get(arm_id, {})

    def is_arm_online(self, arm_id: str) -> bool:
        """
        【GUI 查询接口 3】：快速判断指定机械臂是否在线
        """
        arm_data = self.get_arm_status(arm_id)
        # MainPart planning_monitor_node 中 connection 值为 "AVAILABLE" / "OFFLINE"
        return arm_data.get("connection") in ("AVAILABLE", "BUSY")

    def destroy(self):
        """
        【生命周期接口】：关闭界面时，安全退出后台 ROS 2 监听线程
        """
        self._runner.detach(self.node)