#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image           # 原生图像消息 [2]
from sensor_msgs.msg import CompressedImage  # 压缩图像消息 [4]
import cv2
from rclpy.qos import QoSProfile, ReliabilityPolicy
import sys
import threading                             # 导入线程库以支持异步采集
import time
import subprocess                            # 用于在后台自动调用 v4l2-ctl 配置硬件
from arm_sdk.arm_info import get_arm_info    # 导入机械臂信息获取函数


class SpeedUpImagePublisher(Node):
    def __init__(self):
        super().__init__('speed_up_image_publisher')

        self.use_compression = self.declare_parameter('use_compression', True).value
        fps = self.declare_parameter('video_fps', 30).value
        self.jpeg_quality = self.declare_parameter('jpeg_quality', 80).value
        if not 1 <= fps <= 30 or not 1 <= self.jpeg_quality <= 100:
            raise ValueError('video_fps 应为 1 到 30，jpeg_quality 应为 1 到 100')
        reliable = self.declare_parameter('video_reliable', True).value
        qos = QoSProfile(depth=1, reliability=(
            ReliabilityPolicy.RELIABLE if reliable else ReliabilityPolicy.BEST_EFFORT))

        # 获取机械臂配置信息
        try:
            self.arm_info = get_arm_info()
            if isinstance(self.arm_info, dict):
                normal_cfg = (
                    self.arm_info.get('normal', {})
                    if 'normal' in self.arm_info
                    else self.arm_info
                )
                self.arm_name = normal_cfg.get('name', self.arm_info.get('name', 'arm_default'))
                self.video_device = normal_cfg.get(
                    'video_device', self.arm_info.get('video_device', 20)
                )
            else:
                self.arm_name = getattr(self.arm_info, 'name', 'arm_default')
                self.video_device = getattr(self.arm_info, 'video_device', 20)
        except Exception as e:
            self.get_logger().error(f'获取机械臂配置失败: {e}，将使用默认配置。')
            self.arm_name = 'arm_default'
            self.video_device = 20

        # ------------------ 提速配置 2：V4L2 硬件降帧锁解除 ------------------
        # 调用系统 v4l2-ctl 工具，强行关闭低光降帧优先权，锁定恒定 30 FPS 输出
        try:
            cmd = [
                "v4l2-ctl",
                "-d",
                f"/dev/video{self.video_device}",
                "--set-ctrl=exposure_auto_priority=0",
            ]
            subprocess.run(cmd, capture_output=True, check=True, timeout=3)
            self.get_logger().info('已关闭相机低光自动降帧')
        except Exception as e:
            self.get_logger().warn(f"【警告】尝试配置 v4l2 恒定帧率失败（请确认已运行 apt install v4l-utils）: {e}")
        # ------------------------------------------------------------------

        # 确定话题类型与话题名
        if self.use_compression:
            topic_name = f'/{self.arm_name}/image_raw/compressed'
            self.publisher_ = self.create_publisher(CompressedImage, topic_name, qos)
        else:
            topic_name = f'/{self.arm_name}/image_raw'
            self.publisher_ = self.create_publisher(Image, topic_name, qos)

        self.get_logger().info(f'图像发布通道已建立: {topic_name}')

        # 打开摄像头并强制指定 V4L2 后端
        self.cap = cv2.VideoCapture(self.video_device, cv2.CAP_V4L2)
        if not self.cap.isOpened():
            self.get_logger().error(f'无法打开视频设备 /dev/video{self.video_device}')
            sys.exit(1)

        # 硬件级提速：强制使用 MJPG 硬件解码传输，绕开带宽限制
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.cap.set(cv2.CAP_PROP_FPS, 30)

        # 多线程异步采集设置 (解耦 I/O 阻塞)
        self.latest_frame = None
        self.running = True
        self.request_frame = threading.Event()
        self.frame_lock = threading.Lock()

        # 开启独立采集线程
        self.capture_thread = threading.Thread(target=self._async_capture_loop, daemon=True)
        self.capture_thread.start()

        self.timer = self.create_timer(1.0 / fps, self.timer_callback)
        self.get_logger().info(f'相机 {self.arm_name} 发布上限为 {fps} FPS')

    def _async_capture_loop(self):
        """持续排空相机缓存。仅在下游请求新帧时，才将 MJPEG 解码为 BGR."""
        try:
            while self.running and rclpy.ok():
                if not self.cap.grab():
                    time.sleep(0.05)
                    continue
                if not self.request_frame.is_set():
                    continue
                self.request_frame.clear()
                ok, frame = self.cap.retrieve()
                if ok:
                    with self.frame_lock:
                        self.latest_frame = frame
        finally:
            self.cap.release()

    def timer_callback(self):
        with self.frame_lock:
            frame, self.latest_frame = self.latest_frame, None
        if not self.publisher_.get_subscription_count():
            self.request_frame.clear()
            return
        self.request_frame.set()
        if frame is None:
            return

        try:
            if self.use_compression:
                ok, encoded = cv2.imencode(
                    '.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_quality]
                )
                if not ok:
                    return
                msg = CompressedImage()
                msg.format = "jpeg"
                msg.data = encoded.tobytes()
            else:
                msg = Image()
                msg.height, msg.width = frame.shape[:2]
                msg.encoding = 'bgr8'
                msg.step = msg.width * 3
                msg.data = frame.tobytes()

            msg.header.stamp = self.get_clock().now().to_msg()
            msg.header.frame_id = f'{self.arm_name}_camera_frame'
            self.publisher_.publish(msg)
        except Exception as e:
            self.get_logger().error(f'图像打包发布失败: {e}')

    def destroy_node(self):
        self.running = False
        self.capture_thread.join(timeout=1.0)
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = SpeedUpImagePublisher()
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
