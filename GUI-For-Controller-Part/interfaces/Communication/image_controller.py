import rclpy
from rclpy.node import Node
from sensor_msgs.msg import CompressedImage
import cv2
import numpy as np
import threading
import time

class ImageSubscriberNode(Node):
    """
    内部订阅节点：在后台线程中不间断地接收并手动解码 JPEG 图像
    """
    def __init__(self, arm_id, topic_name=None):
        super().__init__(f'image_controller_sub_{arm_id}')
        self.arm_id = arm_id
        
        # =========================================================================
        # 核心修改点：将默认监听的话题名改为带 /compressed 的压缩图像话题
        # =========================================================================
        self.topic_name = topic_name if topic_name else f'/{arm_id}/image_raw'

        self.latest_cv_image = None
        self.latest_raw_bytes = None

        # 订阅压缩图像消息
        self.subscription = self.create_subscription(
            CompressedImage,
            self.topic_name,
            self.image_callback,
            10
        )
        self.get_logger().info(f"图像后台节点已创建，监听话题: {self.topic_name}")

    def image_callback(self, msg):
        try:
            # 手动解析，避免使用 cv_bridge
            np_arr = np.frombuffer(msg.data, np.uint8)
            cv_image = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
            
            if cv_image is not None:
                self.latest_cv_image = cv_image
                self.latest_raw_bytes = msg.data
        except Exception as e:
            self.get_logger().error(f"图像解码失败: {e}")


class ImageController:
    """
    长连接图像控制器：管理后台接收线程
    """
    def __init__(self, arm_id, topic_name=None):
        if not rclpy.ok():
            rclpy.init()

        self.arm_id = arm_id
        self.node = ImageSubscriberNode(arm_id, topic_name)
        
        # 启动后台线程执行 rclpy.spin，确保图像不间断刷新
        self._stop_event = threading.Event()
        self._spin_thread = threading.Thread(target=self._spin_loop, daemon=True)
        self._spin_thread.start()

    def _spin_loop(self):
        executor = rclpy.executors.SingleThreadedExecutor()
        executor.add_node(self.node)
        while rclpy.ok() and not self._stop_event.is_set():
            executor.spin_once(timeout_sec=0.01)
        executor.remove_node(self.node)

    def get_image(self):
        """
        核心接口：返回当前最新的 OpenCV 格式图像 (NumPy 数组)
        """
        return self.node.latest_cv_image

    def get_raw_bytes(self):
        """
        辅助接口：返回当前最新的未解码原始 JPEG 字节数据
        """
        return self.node.latest_raw_bytes

    def destroy(self):
        """
        安全退出：停止后台线程并销毁 ROS 2 节点
        """
        self._stop_event.set()
        if self._spin_thread.is_alive():
            self._spin_thread.join(timeout=1.0)
        self.node.destroy_node()


# =========================================================================
# 【免实例化全局管理器】（单例池设计）
# =========================================================================
_active_controllers = {}

def get_latest_frame(arm_id: str) -> np.ndarray:
    """
    【推荐函数接口】：传入机器名，直接获取实时图片。
    第一次调用该函数时，后台会自动为该设备创建长连接和解码线程。
    
    :param arm_id: 机器名称，例如 'Arm_A'
    :return: OpenCV 格式图片 (NumPy 数组)，若暂无图像则返回 None
    """
    global _active_controllers
    if arm_id not in _active_controllers:
        # 第一次被调用，初始化该机器的监听线程
        _active_controllers[arm_id] = ImageController(arm_id)
        # 短暂等待首帧建立匹配
        time.sleep(0.3)
        
    return _active_controllers[arm_id].get_image()


def shutdown_all_image_controllers():
    """
    程序退出前调用，优雅地关闭所有的后台图像订阅线程
    """
    global _active_controllers
    for ctrl in list(_active_controllers.values()):
        ctrl.destroy()
    _active_controllers.clear()
    if rclpy.ok():
        rclpy.shutdown()