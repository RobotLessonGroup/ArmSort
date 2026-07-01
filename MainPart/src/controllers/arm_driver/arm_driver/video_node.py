import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image  # 使用原生 Image 消息类型
from cv_bridge import CvBridge     # 导入 cv_bridge 用于 cv2 与 ROS 图像转换
import cv2
import numpy as np
from arm_sdk.arm_info import get_arm_info  # 导入机械臂信息获取函数

class DirectImagePublisher(Node):
    def __init__(self):
        super().__init__('direct_image_publisher')
        
        # 1. 获取机械臂配置信息以支持多台机器
        try:
            self.arm_info = get_arm_info()
            if isinstance(self.arm_info, dict):
                self.arm_id = self.arm_info.get('arm_id', 'arm_default')
                self.video_device = self.arm_info.get('video_device', 20)
            else:
                self.arm_id = getattr(self.arm_info, 'arm_id', 'arm_default')
                self.video_device = getattr(self.arm_info, 'video_device', 20)
        except Exception as e:
            self.get_logger().error(f'获取机械臂配置失败: {e}，将使用默认配置。')
            self.arm_id = 'arm_default'
            self.video_device = 20

        # 根据机械臂 ID 动态构建原生图像话题，避免多机冲突
        topic_name = f'/{self.arm_id}/image_raw'
        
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
        
        # 定义黄色的 LAB 颜色范围
        self.lower_yellow_lab = np.array([0, 110, 150])
        self.upper_yellow_lab = np.array([255, 140, 215])

        # 自定义虚拟槽位分界线 (以 640x480 画面为基准)
        self.custom_mid_x = 230  
        self.custom_mid_y = 220  
        
        # 创建定时器
        self.timer = self.create_timer(1.0 / 30.0, self.timer_callback)
        self.get_logger().info(f'优化版三曝光融合定位与原生图像发布节点 [{self.arm_id}] 已启动！')

    def timer_callback(self):
        ret, frame = self.cap.read()
        if ret:
            h, w, _ = frame.shape
            
            # --- 下采样 (缩至 320x240) ---
            frame_small = cv2.resize(frame, (320, 240), interpolation=cv2.INTER_NEAREST)
            
            mid_x_small = self.custom_mid_x // 2
            mid_y_small = self.custom_mid_y // 2
            area_threshold_small = 2500  

            # 1. 静态绘制分界线
            cv2.line(frame, (self.custom_mid_x, 0), (self.custom_mid_x, h), (128, 128, 128), 1)
            cv2.line(frame, (0, self.custom_mid_y), (w, self.custom_mid_y), (128, 128, 128), 1)

            # 2. 三曝光仿真
            frame_normal = frame_small 
            frame_bright = cv2.convertScaleAbs(frame_small, alpha=1.4, beta=30)
            frame_dark = cv2.convertScaleAbs(frame_small, alpha=0.5, beta=-10)

            # 3. LAB 过滤与融合
            lab_normal = cv2.cvtColor(frame_normal, cv2.COLOR_BGR2LAB)
            mask_normal = cv2.inRange(lab_normal, self.lower_yellow_lab, self.upper_yellow_lab)

            lab_bright = cv2.cvtColor(frame_bright, cv2.COLOR_BGR2LAB)
            mask_bright = cv2.inRange(lab_bright, self.lower_yellow_lab, self.upper_yellow_lab)

            lab_dark = cv2.cvtColor(frame_dark, cv2.COLOR_BGR2LAB)
            mask_dark = cv2.inRange(lab_dark, self.lower_yellow_lab, self.upper_yellow_lab)

            mask_combined = cv2.bitwise_or(mask_normal, mask_bright)
            mask_combined = cv2.bitwise_or(mask_combined, mask_dark)

            # 4. 滤波与形态学处理
            image_aft_ft_np = cv2.medianBlur(mask_combined, 5)
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
            image_op_np = cv2.morphologyEx(image_aft_ft_np, cv2.MORPH_OPEN, kernel, iterations=1)
            
            cts, _ = cv2.findContours(image_op_np, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            
            for contour in cts:
                area = cv2.contourArea(contour)
                if area < area_threshold_small:
                    continue
                
                rctg_min_area = cv2.minAreaRect(contour)
                box_points_np = cv2.boxPoints(rctg_min_area)
                box_points_np = np.int32(box_points_np)
                box_points_np = np.maximum(box_points_np, 0)
                
                list_x_coordinate = [box_points_np[0, 0], box_points_np[1, 0], box_points_np[2, 0], box_points_np[3, 0]]
                list_y_coordinate = [box_points_np[0, 1], box_points_np[1, 1], box_points_np[2, 1], box_points_np[3, 1]]
                
                x_cdnt_min = min(list_x_coordinate)
                x_cdnt_max = max(list_x_coordinate)
                y_cdnt_min = min(list_y_coordinate)
                y_cdnt_max = max(list_y_coordinate)
                
                x_center_cdnt_small = (x_cdnt_min + x_cdnt_max) // 2
                y_center_cdnt_small = (y_cdnt_min + y_cdnt_max) // 2
                
                slot_id = -1
                slot_name = "Unknown"
                
                if (x_center_cdnt_small < mid_x_small) and (y_center_cdnt_small < mid_y_small):
                    slot_id = 0
                    slot_name = "Slot 0 (TL)"
                elif (x_center_cdnt_small > mid_x_small) and (y_center_cdnt_small < mid_y_small):
                    slot_id = 1
                    slot_name = "Slot 1 (TR)"
                elif (x_center_cdnt_small < mid_x_small) and (y_center_cdnt_small > mid_y_small):
                    slot_id = 2
                    slot_name = "Slot 2 (BL)"
                elif (x_center_cdnt_small > mid_x_small) and (y_center_cdnt_small > mid_y_small):
                    slot_id = 3
                    slot_name = "Slot 3 (BR)"

                # 5. 映射回 640x480 的高清原图进行渲染
                if slot_id != -1:
                    box_points_large = box_points_np * 2
                    x_center_large = x_center_cdnt_small * 2
                    y_center_large = y_center_cdnt_small * 2
                    
                    x_min_large = x_cdnt_min * 2
                    y_min_large = y_cdnt_min * 2
                    
                    cv2.drawContours(frame, [box_points_large], 0, (0, 0, 255), 2)
                    cv2.circle(frame, (x_center_large, y_center_large), 5, (255, 0, 0), -1)
                    
                    font = cv2.FONT_HERSHEY_SIMPLEX
                    cv2.rectangle(frame, (x_min_large, y_min_large - 35), (x_min_large + 150, y_min_large), (0, 0, 255), -1)
                    cv2.putText(frame, slot_name, (x_min_large + 5, y_min_large - 20), font, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
                    
                    coord_text = f"C:({x_center_large},{y_center_large})"
                    cv2.putText(frame, coord_text, (x_min_large + 5, y_min_large - 5), font, 0.4, (255, 255, 255), 1, cv2.LINE_AA)

            try:
                # 6. 使用 cv_bridge 直接将画好线和标签的 cv2 格式原图转换为 ROS 2 原生 Image 消息
                msg = self.bridge.cv2_to_imgmsg(frame, encoding="bgr8")
                msg.header.stamp = self.get_clock().now().to_msg()
                msg.header.frame_id = f'{self.arm_id}_camera_frame'
                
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