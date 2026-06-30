import rclpy
from rclpy.node import Node
from sensor_msgs.msg import CompressedImage
import cv2
import numpy as np

class DirectCompressedPublisher(Node):
    def __init__(self):
        super().__init__('direct_compressed_publisher')
        # 创建和发布压缩图像话题
        self.publisher_ = self.create_publisher(CompressedImage, '/image_raw/compressed', 10)
        
        # 打开摄像头设备 20
        self.cap = cv2.VideoCapture(20)
        if not self.cap.isOpened():
            self.get_logger().error('无法打开 /dev/video20')
            exit(1)
            
        # 强制设置分辨率和帧率
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.cap.set(cv2.CAP_PROP_FPS, 30)
        
        # 定义黄色的 LAB 颜色范围 (移植自 aa.py)
        self.lower_yellow_lab = np.array([0, 110, 150])
        self.upper_yellow_lab = np.array([255, 140, 215])

        # ==========================================
        # 核心设置：自定义虚拟槽位分界线 (以 640x480 画面为基准)
        self.custom_mid_x = 230  # 左右槽位的分界竖线位置
        self.custom_mid_y = 220  # 上下槽位的分界横线位置
        # ==========================================
        
        # 创建定时器，以约 30 FPS (33毫秒) 的频率触发
        self.timer = self.create_timer(1.0 / 30.0, self.timer_callback)
        self.get_logger().info('优化版三曝光融合定位与图像发布节点已启动！')

    def timer_callback(self):
        ret, frame = self.cap.read()
        if ret:
            h, w, _ = frame.shape
            
            # --- 性能优化核心 1：对图像进行 4 倍下采样 (缩至 320x240)，处理速度直接起飞 ---
            # 使用 cv2.INTER_NEAREST 插值，它是 OpenCV 中运行开销最低的缩放算法
            frame_small = cv2.resize(frame, (320, 240), interpolation=cv2.INTER_NEAREST)
            
            # 缩放后，小图的分界线和面积阈值也对应减半
            mid_x_small = self.custom_mid_x // 2
            mid_y_small = self.custom_mid_y // 2
            area_threshold_small = 2500  # 640x480 的面积 10000 对应 320x240 的面积 2500

            # 1. 静态绘制：画出我们当前微调后的槽位分界线（在原始大图上画，保证观感）
            cv2.line(frame, (self.custom_mid_x, 0), (self.custom_mid_x, h), (128, 128, 128), 1)
            cv2.line(frame, (0, self.custom_mid_y), (w, self.custom_mid_y), (128, 128, 128), 1)

            # ==========================================
            # 2. 核心算法：在 320x240 小图上生成“三曝光仿真图像”
            # ==========================================
            # 2.1 正常光线小图
            frame_normal = frame_small 
            # 2.2 强曝光小图
            frame_bright = cv2.convertScaleAbs(frame_small, alpha=1.4, beta=30)
            # 2.3 压光（弱曝光）小图
            frame_dark = cv2.convertScaleAbs(frame_small, alpha=0.5, beta=-10)

            # ==========================================
            # 3. 对小图进行 LAB 色彩过滤，并进行并集融合 (速度极快，开销微乎其微)
            # ==========================================
            lab_normal = cv2.cvtColor(frame_normal, cv2.COLOR_BGR2LAB)
            mask_normal = cv2.inRange(lab_normal, self.lower_yellow_lab, self.upper_yellow_lab)

            lab_bright = cv2.cvtColor(frame_bright, cv2.COLOR_BGR2LAB)
            mask_bright = cv2.inRange(lab_bright, self.lower_yellow_lab, self.upper_yellow_lab)

            lab_dark = cv2.cvtColor(frame_dark, cv2.COLOR_BGR2LAB)
            mask_dark = cv2.inRange(lab_dark, self.lower_yellow_lab, self.upper_yellow_lab)

            mask_combined = cv2.bitwise_or(mask_normal, mask_bright)
            mask_combined = cv2.bitwise_or(mask_combined, mask_dark)

            # ==========================================
            # 4. 后期降噪与轮廓处理 (小图上的滤波和形态学开销同样降低了数倍)
            # ==========================================
            # 320x240 尺度下，中值滤波核缩减到 5，开运算结构元素缩减到 3x3，在提速的同时保证效果
            image_aft_ft_np = cv2.medianBlur(mask_combined, 5)
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
            image_op_np = cv2.morphologyEx(image_aft_ft_np, cv2.MORPH_OPEN, kernel, iterations=1)
            
            # 寻找小图上的轮廓
            cts, _ = cv2.findContours(image_op_np, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            
            for contour in cts:
                area = cv2.contourArea(contour)
                if area < area_threshold_small:
                    continue
                
                # 计算外接矩形
                rctg_min_area = cv2.minAreaRect(contour)
                box_points_np = cv2.boxPoints(rctg_min_area)
                box_points_np = np.int32(box_points_np)
                box_points_np = np.maximum(box_points_np, 0)
                
                # 提取小图上的顶点
                list_x_coordinate = [box_points_np[0, 0], box_points_np[1, 0], box_points_np[2, 0], box_points_np[3, 0]]
                list_y_coordinate = [box_points_np[0, 1], box_points_np[1, 1], box_points_np[2, 1], box_points_np[3, 1]]
                
                x_cdnt_min = min(list_x_coordinate)
                x_cdnt_max = max(list_x_coordinate)
                y_cdnt_min = min(list_y_coordinate)
                y_cdnt_max = max(list_y_coordinate)
                
                x_center_cdnt_small = (x_cdnt_min + x_cdnt_max) // 2
                y_center_cdnt_small = (y_cdnt_min + y_cdnt_max) // 2
                
                # 在缩小的空间中进行条件判定 (分类边界更灵敏且占用算力极低)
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

                # ==========================================
                # 5. 性能优化核心 2：将坐标乘 2，映射回 640x480 的高清原图进行渲染
                # ==========================================
                if slot_id != -1:
                    box_points_large = box_points_np * 2
                    x_center_large = x_center_cdnt_small * 2
                    y_center_large = y_center_cdnt_small * 2
                    
                    x_min_large = x_cdnt_min * 2
                    y_min_large = y_cdnt_min * 2
                    
                    # 在 640x480 原图上进行精美绘制
                    cv2.drawContours(frame, [box_points_large], 0, (0, 0, 255), 2)
                    cv2.circle(frame, (x_center_large, y_center_large), 5, (255, 0, 0), -1)
                    
                    font = cv2.FONT_HERSHEY_SIMPLEX
                    cv2.rectangle(frame, (x_min_large, y_min_large - 35), (x_min_large + 150, y_min_large), (0, 0, 255), -1)
                    cv2.putText(frame, slot_name, (x_min_large + 5, y_min_large - 20), font, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
                    
                    coord_text = f"C:({x_center_large},{y_center_large})"
                    cv2.putText(frame, coord_text, (x_min_large + 5, y_min_large - 5), font, 0.4, (255, 255, 255), 1, cv2.LINE_AA)

            # 6. 对画好线和标签的高画质原图进行 JPEG 压缩并发布
            _, jpeg_data = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
            
            msg = CompressedImage()
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.header.frame_id = 'camera_frame'
            msg.format = 'jpeg'
            msg.data = jpeg_data.tobytes()
            
            self.publisher_.publish(msg)
        else:
            self.get_logger().warn('读取相机帧失败')

    def destroy_node(self):
        self.cap.release()
        super().destroy_node()

def main(args=None):
    rclpy.init(args=args)
    node = DirectCompressedPublisher()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()