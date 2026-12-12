import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage  # 修改点 1: 改为订阅压缩图像消息
import cv2
import numpy as np
import sys

#=========================================================================
# 全局变量：供主控机其他算法、决策或监控脚本实时导入读取
#=========================================================================
latest_cv_image = None  # 提供解码后的 OpenCV 格式 BGR 图像
current_image = None    # 存储压缩的原始字节数据 (bytes)

class ImageSubscriber(Node):
    def __init__(self, topic_name=None, arm_id=None):
        super().__init__('image_subscriber')

        # 1. 声明参数
        self.declare_parameter('show_gui', True)
        self.show_gui = self.get_parameter('show_gui').get_parameter_value().bool_value

        # 2. 确定机械臂 ID
        if arm_id:
            self.arm_id = arm_id
        else:
            self.declare_parameter('arm_id', 'arm_default')
            self.arm_id = self.get_parameter('arm_id').get_parameter_value().string_value

        # 3. 自动构建对应的话题名称（必须与发布端完全一致）
        if topic_name is None:
            self.topic_name = f'/{self.arm_id}/image_raw/compressed'
        else:
            self.topic_name = topic_name

        # 修改点 2: 订阅 CompressedImage 类型，不再使用 CvBridge
        self.subscription = self.create_subscription(
            CompressedImage, 
            self.topic_name, 
            self.image_callback,
            QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
        )
        self.get_logger().info(f'已订阅压缩图像话题: {self.topic_name}')

    def image_callback(self, msg):
        global latest_cv_image, current_image
        try:
            # 修改点 3: 手动解码压缩图像
            # 将原始字节数据 msg.data 转换为 numpy 数组
            np_arr = np.frombuffer(msg.data, np.uint8)
            # 使用 OpenCV 解码为 BGR 图像
            cv_image = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
            
            if cv_image is not None:
                # 实时更新全局变量
                latest_cv_image = cv_image
                current_image = msg.data  # 存储压缩字节流
            else:
                self.get_logger().warn('图像解码失败')
            
        except Exception as e:
            self.get_logger().error(f'处理压缩图像失败: {e}')

def main(args=None):
    rclpy.init(args=args)

    # 5. 提示用户手动输入机械臂名称
    user_arm_id = None
    if sys.stdin.isatty():
        try:
            print("\n==================================================")
            user_input = input("请输入机械臂的名字 (直接回车将使用默认值 'arm_default'): ").strip()
            print("==================================================\n")
            if user_input:
                user_arm_id = user_input
        except (KeyboardInterrupt, EOFError):
            pass
    
    minimal_subscriber = ImageSubscriber(arm_id=user_arm_id)

    try:
        if minimal_subscriber.show_gui:
            displayed = None
            while rclpy.ok():
                # 使用 rclpy.spin_once 配合 waitKey 渲染窗口
                rclpy.spin_once(minimal_subscriber, timeout_sec=0.1)
                
                if latest_cv_image is not None and latest_cv_image is not displayed:
                    displayed = latest_cv_image
                    try:
                        # 加上窗口标题，方便区分多机
                        cv2.imshow(f"ROS2 View [{minimal_subscriber.arm_id}]", latest_cv_image)
                        if cv2.waitKey(1) & 0xFF == ord('q'):
                            break
                    except Exception as e:
                        minimal_subscriber.get_logger().warn(f'窗口渲染失败: {e}')
                        break
        else:
            rclpy.spin(minimal_subscriber)

    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        minimal_subscriber.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()

if __name__ == '__main__':
    main()