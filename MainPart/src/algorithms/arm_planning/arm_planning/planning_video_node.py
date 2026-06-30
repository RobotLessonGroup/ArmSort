import rclpy
from rclpy.node import Node
from sensor_msgs.msg import CompressedImage
import cv2
import numpy as np

# =========================================================================
# 全局变量：正常情况下供主控机其他算法、决策或监控脚本实时导入读取
# 【⚠️ 避坑指南】：其他脚本读取时，必须使用 import arm_planning.planning_video_node as pvn
# 然后读取 pvn.latest_cv_image，以保证数据在 Python 命名空间中实时动态更新。
# =========================================================================
latest_cv_image = None   # 正常情况：提供解码后的 OpenCV 格式 BGR 图像 (numpy 数组)
current_image = None     # 压缩的原始 JPEG 字节流 (bytes)

class CompressedImageSubscriber(Node):
    def __init__(self, topic_name):
        super().__init__('compressed_image_subscriber')
        
        # 1. 声明模式切换参数：show_gui
        # - True  : 测试模式（测试时直接显示视频内容，弹窗）
        # - False : 正常模式（不弹窗，仅静默解码并高频更新全局变量中的图片）
        self.declare_parameter('show_gui', True)
        self.show_gui = self.get_parameter('show_gui').get_parameter_value().bool_value

        if self.show_gui:
            self.get_logger().info('检测到【测试模式】：图像解码后将直接进行弹窗显示。')
        else:
            self.get_logger().info('检测到【正常模式】：图像解码后将作为图片数据提供，后台静默运行。')

        # 2. 订阅 CompressedImage
        self.subscription = self.create_subscription(
            CompressedImage, 
            topic_name, 
            self.image_callback, 
            10
        )
        self.get_logger().info(f'已成功订阅压缩图像话题: {topic_name}，正在等待数据...')

    def image_callback(self, msg):
        global latest_cv_image, current_image
        try:
            # 3. 性能优化：使用 numpy 直接高速解码 jpeg 字节流
            np_arr = np.frombuffer(msg.data, np.uint8)
            cv_image = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
            
            if cv_image is not None:
                # 正常情况：高频更新全局变量，供外部程序随时读取最新的图像帧
                latest_cv_image = cv_image
                current_image = bytes(msg.data)
            else:
                self.get_logger().warn('解码视频帧失败，数据可能损坏')
            
        except Exception as e:
            self.get_logger().error(f'图像解码失败: {e}')


def main(args=None):
    rclpy.init(args=args)
    minimal_subscriber = CompressedImageSubscriber('/image_raw/compressed')

    try:
        # 如果是测试模式，则在主线程非阻塞循环流畅渲染窗口
        if minimal_subscriber.show_gui:
            while rclpy.ok():
                rclpy.spin_once(minimal_subscriber, timeout_sec=0.01)
                
                if latest_cv_image is not None:
                    try:
                        cv2.imshow("ROS2 WiFi Compressed View", latest_cv_image)
                        key = cv2.waitKey(1) & 0xFF
                        if key == ord('q') or key == 27:
                            break
                    except Exception as e:
                        # 如果没有 X11 图形界面（通过 SSH 运行），捕获异常防止崩溃
                        minimal_subscriber.get_logger().warn(f'OpenCV 窗口弹窗失败（可能处于无 X11 终端环境）: {e}')
                        minimal_subscriber.get_logger().info('自动切换为无弹窗正常静默运行模式。')
                        minimal_subscriber.show_gui = False
        else:
            # 正常运行情况：不需要弹窗，使用标准的高性能 spin 阻塞执行
            rclpy.spin(minimal_subscriber)

    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        minimal_subscriber.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()