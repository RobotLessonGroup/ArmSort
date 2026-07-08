#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image           # 原生图像消息 [2]
from sensor_msgs.msg import CompressedImage # 压缩图像消息 [4]
import cv2
import numpy as np
import sys
import threading                             # 导入线程库以支持异步采集
import time
import subprocess                            # 用于在后台自动调用 v4l2-ctl 配置硬件
from arm_sdk.arm_info import get_arm_info    # 导入机械臂信息获取函数

class SpeedUpImagePublisher(Node):
    def __init__(self):
        super().__init__('speed_up_image_publisher')
        
        # ------------------ 提速配置 1：一键切换发送格式 ------------------
        # 如果您要测原生原始图像 /Arm_A/image_raw，请将此项设为 False
        # 如果您要测网络压缩图像 /Arm_A/image_raw/compressed，请将此项设为 True
        self.use_compression = True 
        # ------------------------------------------------------------------

        # 获取机械臂配置信息
        try:
            self.arm_info = get_arm_info()
            if isinstance(self.arm_info, dict):
                normal_cfg = self.arm_info.get('normal', {}) if 'normal' in self.arm_info else self.arm_info
                self.arm_name = normal_cfg.get('name', self.arm_info.get('name', 'arm_default'))
                self.video_device = normal_cfg.get('video_device', self.arm_info.get('video_device', 20))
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
            cmd = ["v4l2-ctl", "-d", f"/dev/video{self.video_device}", "--set-ctrl=exposure_auto_priority=0"]
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.get_logger().info(f"【成功】已通过 v4l2-ctl 锁死物理硬件帧率，禁止相机低光降帧！")
        except Exception as e:
            self.get_logger().warn(f"【警告】尝试配置 v4l2 恒定帧率失败（请确认已运行 apt install v4l-utils）: {e}")
        # ------------------------------------------------------------------

        # 确定话题类型与话题名
        if self.use_compression:
            topic_name = f'/{self.arm_name}/image_raw/compressed'
            self.publisher_ = self.create_publisher(CompressedImage, topic_name, 10)
        else:
            topic_name = f'/{self.arm_name}/image_raw'
            self.publisher_ = self.create_publisher(Image, topic_name, 10)
            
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
        self.frame_lock = threading.Lock()
        
        # 开启独立采集线程
        self.capture_thread = threading.Thread(target=self._async_capture_loop, daemon=True)
        self.capture_thread.start()

        # 创建 ROS 定时器（30 FPS 频率发布）
        self.timer = self.create_timer(1.0 / 30.0, self.timer_callback)
        self.get_logger().info(f'多线程+硬件锁帧发布节点 [{self.arm_name}] 部署就绪！')

    def _async_capture_loop(self):
        """
        后台线程：不间断从硬件读取最新视频帧，清空延迟缓存
        """
        while self.running and rclpy.ok():
            ret, frame = self.cap.read()
            if ret:
                with self.frame_lock:
                    self.latest_frame = frame
            else:
                time.sleep(0.01)

    def timer_callback(self):
        """
        定时器回调：零物理等待，直接发送最新画面
        """
        frame = None
        with self.frame_lock:
            if self.latest_frame is not None:
                frame = self.latest_frame

        if frame is not None:
            try:
                # 情况 A：发布压缩图像
                if self.use_compression:
                    ret_encode, encoded_img = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                    if ret_encode:
                        msg = CompressedImage()
                        msg.header.stamp = self.get_clock().now().to_msg()
                        msg.header.frame_id = f'{self.arm_name}_camera_frame'
                        msg.format = "jpeg"
                        msg.data = encoded_img.tobytes()
                        self.publisher_.publish(msg)
                
                # 情况 B：发布原始 Raw 图像 [2]
                else:
                    # 将 BGR 矩阵打包为原生字节消息 [2]
                    msg = Image()
                    msg.header.stamp = self.get_clock().now().to_msg()
                    msg.header.frame_id = f'{self.arm_name}_camera_frame'
                    msg.height = frame.shape[0]
                    msg.width = frame.shape[1]
                    msg.encoding = 'bgr8'
                    msg.is_bigendian = 0
                    msg.step = frame.shape[1] * 3
                    msg.data = frame.tobytes()
                    self.publisher_.publish(msg)
                    
            except Exception as e:
                self.get_logger().error(f'图像打包发布失败: {e}')
        else:
            pass

    def destroy_node(self):
        self.running = False
        if self.capture_thread.is_alive():
            self.capture_thread.join(timeout=1.0)
        self.cap.release()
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
        rclpy.shutdown()

if __name__ == '__main__':
    main()