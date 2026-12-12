#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import CompressedImage  # 核心修改 1：恢复为 CompressedImage [4]
import cv2
import numpy as np
from .executor import GuiExecutor
import time
from rclpy.qos import QoSProfile, ReliabilityPolicy

class ImageSubscriberNode(Node):
    """
    内部订阅节点：只保留最新 JPEG，按显示需求解码
    """
    def __init__(self, arm_id, topic_name=None):
        super().__init__(f'image_controller_sub_{arm_id}')
        self.arm_id = arm_id
        
        # 核心修改 2：默认监听下位机 29 FPS 的压缩话题
        self.topic_name = topic_name if topic_name else f'/{arm_id}/image_raw/compressed'

        self._latest = None
        self._decoded = None
        self._decoded_message = None

        # 核心修改 3：订阅的消息类型恢复为 CompressedImage [4]
        self.subscription = self.create_subscription(
            CompressedImage,
            self.topic_name,
            self.image_callback,
            QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
        )
        self.get_logger().info(f"图像后台节点已创建，监听压缩图像话题: {self.topic_name}")

    def image_callback(self, msg):
        self._latest = (msg, time.monotonic())

    @property
    def latest_raw_bytes(self):
        latest = self._latest
        return latest[0].data if latest else None

    @property
    def latest_cv_image(self):
        latest = self._latest
        if latest is None or time.monotonic() - latest[1] > 2.0:
            return None
        msg = latest[0]
        if msg is not self._decoded_message:
            try:
                self._decoded = cv2.imdecode(np.frombuffer(msg.data, np.uint8), cv2.IMREAD_COLOR)
            except (cv2.error, ValueError, TypeError) as exc:
                self.get_logger().error(f"压缩图像解码失败: {exc}")
                self._decoded = None
            self._decoded_message = msg
        return self._decoded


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
        self._runner = GuiExecutor.attach(self.node)

    def get_image(self):
        """返回最新解码后的 OpenCV 格式图像"""
        return self.node.latest_cv_image

    def destroy(self):
        """安全停止并注销节点"""
        self._runner.detach(self.node)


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
        
    return _active_controllers[arm_id].get_image()


def release_image_controller(arm_id):
    controller = _active_controllers.pop(arm_id, None)
    if controller is not None:
        controller.destroy()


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