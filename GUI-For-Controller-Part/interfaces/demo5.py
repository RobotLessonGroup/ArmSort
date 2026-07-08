# demo_image_controller.py
import cv2
import time
# 导入我们刚写的 image_controller 模块
from Communication.image_controller import shutdown_all_image_controllers, get_latest_frame
from YOLO.predict_single_image import load_model, predict_single_image1
import numpy as np
from Communication.action_controller import send_quick_command as actionControllerSendQuickCommand
from YOLO.labels import MODEL_LABELS

# 加载 ONNX 模型
model = load_model("./model/best.onnx")

actionControllerSendQuickCommand(command="0", robot_name="Arm_A")

def ai_inference_loop():
    print("开始进入 AI 决策/视觉算法循环...")
    target_robot = "Arm_A"

    try:
        while True:
            # 1. 核心调用：直接通过函数获取指定机器的实时图像 (NumPy 格式)
            frame = get_latest_frame(target_robot)

            # 核心修改点 1：必须在确认 frame 不为 None 时，再进行 AI 推理与画框
            if frame is not None:
                
                # 核心修改点 2：放宽 min_area(降至 1000) 和 conf_threshold(降至 0.35) 以便于调试排查
                res = predict_single_image1(frame, model=model, min_area=1000, conf_threshold=0.35)

                h, w, _ = frame.shape

                # 2. 遍历检测结果，绘制检测框与中心点
                for obj in res:
                    corners = obj["corners"]
                    center = obj["center"]
                    class_id = obj["class_id"]
                    score = obj["score"]

                    # 绘制检测多边形框
                    cv2.polylines(frame, [np.array(corners, dtype=np.int32)], isClosed=True, color=(0, 255, 0), thickness=2)
                    # 绘制中心点
                    cv2.circle(frame, center, radius=5, color=(0, 0, 255), thickness=-1)
               
                    # 提取要显示的文本内容
                    label_text = f"ID: {MODEL_LABELS[class_id]}, Score: {score:.2f}"
                    text_position = (center[0] + 10, center[1])

                    # 第一步：绘制底部的黑色粗边框（厚度设为 3，颜色为纯黑 (0, 0, 0)）
                    cv2.putText(frame, label_text, text_position, 
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3, cv2.LINE_AA)

                    # 第二步：在相同位置叠加绘制亮色前景（厚度设为 1，颜色这里使用高对比度的亮黄色 (0, 255, 255)）
                    cv2.putText(frame, label_text, text_position, 
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1, cv2.LINE_AA)
                
                # 在窗口展示处理和画框后的图像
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