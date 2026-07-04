# demo_image_controller.py
import cv2
import time
# 导入我们刚写的 image_controller 模块
from Communication.image_controller import shutdown_all_image_controllers, get_latest_frame

def ai_inference_loop():
    print("开始进入 AI 决策/视觉算法循环...")
    target_robot = "Arm_A"

    try:
        while True:
            # 1. 核心调用：直接通过函数获取指定机器的实时图像 (NumPy 格式)
            # 无需写 thread, 无需写 spin, 瞬间返回
            frame = get_latest_frame(target_robot)

            if frame is not None:
                # 2. 模拟您的视觉算法（例如槽位检测、YOLO 预测等）
                h, w, _ = frame.shape
                cv2.putText(frame, "Processing Live Stream...", (20, 40), 
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
                
                # 在窗口展示处理后的图像
                cv2.imshow(f"Inference Frame [{target_robot}]", frame)
                
                # 按 'q' 键退出
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break
            else:
                print(f"正在等待机器 [{target_robot}] 的第一帧画面传入...")
                time.sleep(0.5)

    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        # 3. 优雅退出后台线程
        print("正在清理后台图像接收线程...")
        shutdown_all_image_controllers()
        print("清理完成。")

if __name__ == '__main__':
    ai_inference_loop()