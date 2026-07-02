#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import CompressedImage  # 核心修改 1：恢复为 CompressedImage [4]
import cv2
import numpy as np
import threading
import time

class ImageSubscriberNode(Node):
    """
    内部订阅节点：在后台线程中不间断地接收并手动解码 JPEG 压缩图像
    """
    def __init__(self, arm_id, topic_name=None):
        super().__init__(f'image_controller_sub_{arm_id}')
        self.arm_id = arm_id
        
        # 核心修改 2：默认监听下位机 29 FPS 的压缩话题
        self.topic_name = topic_name if topic_name else f'/{arm_id}/image_raw/compressed'

        self.latest_cv_image = None
        self.latest_raw_bytes = None

        # 核心修改 3：订阅的消息类型恢复为 CompressedImage [4]
        self.subscription = self.create_subscription(
            CompressedImage,
            self.topic_name,
            self.image_callback,
            10
        )
        self.get_logger().info(f"图像后台节点已创建，监听压缩图像话题: {self.topic_name}")

    def image_callback(self, msg):
        try:
            # 核心修改 4：对于压缩图像，直接使用 NumPy 和 OpenCV 解码
            # 这比通过 CvBridge 转换效率更高，且 100% 避免了 CvBridge 库的路径兼容问题
            np_arr = np.frombuffer(msg.data, dtype=np.uint8)
            cv_image = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
            
            if cv_image is not None:
                self.latest_cv_image = cv_image
                self.latest_raw_bytes = msg.data
            else:
                self.get_logger().error("压缩图像解码结果为空")
        except Exception as e:
            self.get_logger().error(f"压缩图像解码失败: {e}")


# =========================================================================
# 2. 长连接图像管理器
# =========================================================================
class ImageController:
    """
    管理后台接收线程，确保单线程执行器（SingleThreadedExecutor）流畅运行
    """
    def __init__(self, arm_id, topic_name=None):
        if not rclpy.ok():
            rclpy.init()

        self.arm_id = arm_id
        self.node = ImageSubscriberNode(arm_id, topic_name)
        
        # 启动后台线程执行 rclpy.spin，确保图像刷新不阻塞主算法循环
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
        """返回最新解码后的 OpenCV 格式图像"""
        return self.node.latest_cv_image

    def destroy(self):
        """安全停止并注销节点"""
        self._stop_event.set()
        if self._spin_thread.is_alive():
            self._spin_thread.join(timeout=1.0)
        self.node.destroy_node()


# =========================================================================
# 3. 极简函数调用接口（单例池设计）
# =========================================================================
_active_controllers = {}

def get_latest_frame(arm_id: str) -> np.ndarray:
    """
    【极简接口】：通过该函数直接获取图像。
    首次调用时会自动为对应机械臂开启后台长连接接收线程，后续调用直接返回内存中的最新图像帧。
    
    :param arm_id: 机器名称，例如 'Arm_A'
    :return: OpenCV 格式的 BGR 图像 (NumPy 数组)，如未获取到则返回 None
    """
    global _active_controllers
    if arm_id not in _active_controllers:
        # 首次调用，初始化长连接
        _active_controllers[arm_id] = ImageController(arm_id)
        # 短暂等待以建立连接
        time.sleep(0.3)
        
    return _active_controllers[arm_id].get_image()


def shutdown_all_image_controllers():
    """
    系统关闭时释放后台线程
    """
    global _active_controllers
    for ctrl in list(_active_controllers.values()):
        ctrl.destroy()
    _active_controllers.clear()
    if rclpy.ok():
        rclpy.shutdown()