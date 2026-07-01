import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image  # 使用原生 Image 消息类型
from cv_bridge import CvBridge     # 导入 cv_bridge 用于 cv2 与 ROS 图像转换
import cv2
import numpy as np
import sys
from arm_sdk.arm_info import get_arm_info  # 导入机械臂信息获取函数

class DirectImagePublisher(Node):
    def __init__(self):
        super().__init__('direct_image_publisher')
        
        # 1. 获取机械臂配置信息以支持多台机器
        try:
            self.arm_info = get_arm_info()
            if isinstance(self.arm_info, dict):
                # 兼容嵌套的 'normal' 节点结构（例如 normal.name）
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
            
        # 根据机械臂 ID 动态构建原生图像话题，避免多机冲突
        topic_name = f'/{self.arm_name}/image_raw'
        
        # 初始化 CvBridge 转换工具
        self.bridge = CvBridge()
        
        # 创建原生图像发布者
        self.publisher_ = self.create_publisher(Image, topic_name, 10)
        self.get_logger().info(f'已创建原生图像发布话题: {topic_name}')
        
        # 打开对应的摄像头设备
        self.cap = cv2.VideoCapture(self.video_device)
        if not self.cap.isOpened():
            self.get_logger().error(f'无法打开视频设备 /dev/video{self.video_device}')
            exit(1)
            
        # 强制设置分辨率和帧率
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.cap.set(cv2.CAP_PROP_FPS, 30)
        
        # 创建定时器（控制发布频率在30 FPS）
        self.timer = self.create_timer(1.0 / 30.0, self.timer_callback)
        self.get_logger().info(f'高速图像直接发布节点 [{self.arm_name}] 已启动！')

    def timer_callback(self):
        ret, frame = self.cap.read()
        if ret:
            try:
                # 直接将原始采集到的图像帧转换为 ROS 2 图像消息
                msg = self.bridge.cv2_to_imgmsg(frame, encoding="bgr8")
                msg.header.stamp = self.get_clock().now().to_msg()
                msg.header.frame_id = f'{self.arm_name}_camera_frame'
                
                # 发布图像
                self.publisher_.publish(msg)
            except Exception as e:
                self.get_logger().error(f'图像格式转换或发布失败: {e}')
        else:
            self.get_logger().warn('读取相机帧失败')

    def destroy_node(self):
        self.cap.release()
        super().destroy_node()

def main(args=None):
    rclpy.init(args=args)

    # 尝试预读取配置文件中的默认名字，作为终端提示选项
    default_arm_name = 'arm_default'
    try:
        arm_info = get_arm_info()
        if isinstance(arm_info, dict):
            normal_cfg = arm_info.get('normal', {}) if 'normal' in arm_info else arm_info
            default_arm_name = normal_cfg.get('name', arm_info.get('name', 'arm_default'))
    except Exception:
        pass

    node = DirectImagePublisher()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()