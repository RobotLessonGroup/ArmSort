import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image  # 使用原生 Image 消息类型
from cv_bridge import CvBridge     # 用于原生 Image 转换为 OpenCV 类型
import cv2
import numpy as np
from arm_sdk.arm_info import get_arm_info  # 导入机械臂信息获取函数

# =========================================================================
# 全局变量：供主控机其他算法、决策或监控脚本实时导入读取
# 【⚠️ 避坑指南】：其他脚本读取时，必须使用 import arm_planning.planning_video_node as pvn
# 然后读取 pvn.latest_cv_image，以保证数据在 Python 命名空间中实时动态更新。
# =========================================================================
latest_cv_image = None   # 提供转换后的 OpenCV 格式 BGR 图像 (numpy 数组)
current_image = None     # 原生图像的原始字节数据 (bytes)

class ImageSubscriber(Node):
    def __init__(self, topic_name=None):
        super().__init__('image_subscriber')
        
        # 1. 声明模式切换参数：show_gui
        self.declare_parameter('show_gui', True)
        self.show_gui = self.get_parameter('show_gui').get_parameter_value().bool_value

        if self.show_gui:
            self.get_logger().info('检测到【测试模式】：图像转换后将直接进行弹窗显示。')
        else:
            self.get_logger().info('检测到【正常模式】：图像转换后将作为图片数据提供，后台静默运行。')

        # 获取机械臂配置信息
        try:
            self.arm_info = get_arm_info()
            if isinstance(self.arm_info, dict):
                self.arm_id = self.arm_info.get('arm_id', 'arm_default')
            else:
                self.arm_id = getattr(self.arm_info, 'arm_id', 'arm_default')
        except Exception as e:
            self.get_logger().error(f'获取机械臂配置失败: {e}，将使用默认命名。')
            self.arm_id = 'arm_default'

        # 2. 如果没有显式指定 topic_name，则根据机械臂 ID 自动构建对应的话题
        if topic_name is None:
            topic_name = f'/{self.arm_id}/image_raw'

        # 初始化 CvBridge 转换工具
        self.bridge = CvBridge()

        # 3. 订阅原生 Image 话题
        self.subscription = self.create_subscription(
            Image, 
            topic_name, 
            self.image_callback, 
            10
        )
        self.get_logger().info(f'已成功订阅原生图像话题: {topic_name}，正在等待数据...')

    def image_callback(self, msg):
        global latest_cv_image, current_image
        try:
            # 4. 使用 cv_bridge 高效地将 ROS 图像转换为 OpenCV 格式 (BGR8)
            cv_image = self.bridge.imgmsg_to_cv2(msg, desired_encoding="bgr8")
            
            if cv_image is not None:
                # 实时更新全局变量
                latest_cv_image = cv_image
                current_image = msg.data  # 存储原生数据字节流
            else:
                self.get_logger().warn('图像转换失败，数据可能损坏')
            
        except Exception as e:
            self.get_logger().error(f'原生图像转换失败: {e}')


def main(args=None):
    rclpy.init(args=args)
    minimal_subscriber = ImageSubscriber()

    try:
        # 如果是测试模式，则在主线程非阻塞循环渲染窗口
        if minimal_subscriber.show_gui:
            while rclpy.ok():
                rclpy.spin_once(minimal_subscriber, timeout_sec=0.01)
                
                if latest_cv_image is not None:
                    try:
                        cv2.imshow(f"ROS2 Native Image View [{minimal_subscriber.arm_id}]", latest_cv_image)
                        key = cv2.waitKey(1) & 0xFF
                        if key == ord('q') or key == 27:
                            break
                    except Exception as e:
                        minimal_subscriber.get_logger().warn(f'OpenCV 窗口显示失败（可能处于无 GUI/SSH 终端环境）: {e}')
                        minimal_subscriber.get_logger().info('自动切换为无弹窗正常静默运行模式。')
                        minimal_subscriber.show_gui = False
        else:
            # 正常运行情况：使用标准的阻塞式 spin
            rclpy.spin(minimal_subscriber)

    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        minimal_subscriber.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()