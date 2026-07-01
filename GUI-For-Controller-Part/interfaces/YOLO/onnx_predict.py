import cv2
import time
import numpy as np


def extract_points_from_onnx(boxes, result_boxes, scale, min_area=20000):
    """
    从 ONNX 预测结果中提取所有合格物体的四个角坐标和一个中心点坐标。
    
    参数:
        boxes: 模型推理出的原始边界框列表 (NMS 处理前)
        result_boxes: 经过 NMS 过滤后的边界框索引列表
        scale: 缩放比例
        min_area: 过滤噪声的最小面积阈值 (默认 20000)
        
    返回:
        一个列表，其中每个元素代表一个识别到的物体，结构如下：
        [
            {
                "corners": [(左上x, 左上y), (右上x, 右上y), (右下x, 右下y), (左下x, 左下y)],
                "center": (中心x, 中心y)
            },
            ...
        ]
    """
    detected_points = []
    
    for index in result_boxes:
        if isinstance(index, (list, np.ndarray)):
            idx = index[0]
        else:
            idx = index
            
        box = boxes[idx]
        
        # 将坐标映射回原图尺寸
        xmin = round(box[0] * scale)
        ymin = round(box[1] * scale)
        xmax = round((box[0] + box[2]) * scale)
        ymax = round((box[1] + box[3]) * scale)
        
        box_width = xmax - xmin
        box_height = ymax - ymin
        area = box_width * box_height
        
        # 面积过滤
        if area < min_area:
            continue
            
        # 1. 计算 4 个角
        top_left = (xmin, ymin)
        top_right = (xmax, ymin)
        bottom_right = (xmax, ymax)
        bottom_left = (xmin, ymax)
        corners = [top_left, top_right, bottom_right, bottom_left]
        
        # 2. 计算中心点 (四舍五入保留整数像素坐标)
        cx = round((xmin + xmax) / 2)
        cy = round((ymin + ymax) / 2)
        center = (cx, cy)
        
        # 3. 组合并存入属性中
        detected_points.append({
            "corners": corners,
            "center": center
        })
        
    return detected_points


def run_prediction_loop(callback=None):
    """
    主推理循环。
    如果传入了 callback 函数，每次检测到物体都会把坐标字典列表传给它。
    """
    model: cv2.dnn.Net = cv2.dnn.readNetFromONNX("runs/detect/train/weights/best.onnx")
    names = "1;2;3;4;5;6;7;8;9".split(";")

    # 读取图像
    cap = cv2.VideoCapture(5)  # 打开摄像头

    height, width = 1024, 1280
    length = max(height, width)
    # 计算缩放比例，用于后续边界框坐标的缩放
    scale = length / 640

    # 设置摄像头的宽度和高度
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)

    while True:
        ret, img = cap.read()  # 读取摄像头帧图像
        if ret:
            # 创建一个空白图像，尺寸为正方形，边长为较大的一边
            image = np.zeros((length, length, 3), np.uint8)
            # 将原始图像复制到空白图像中心
            image[0:height, 0:width] = img
            t1 = time.monotonic()
            # 生成网络输入的blob
            blob = cv2.dnn.blobFromImage(image, scalefactor=1 / 255, size=(640, 640), swapRB=True)
            # 将blob设置为模型的输入
            model.setInput(blob)
            # 前向传播，获取输出
            outputs = model.forward()
            
            # 显示结果
            outputs = np.array([cv2.transpose(outputs[0])])
            rows = outputs.shape[1]

            boxes = []
            scores = []
            class_ids = []
            output = outputs[0]
            for i in range(rows):
                # 提取每个边界框的类别概率
                classes_scores = output[i][4:]
                # 获取最大概率的类别索引和概率
                minScore, maxScore, minClassLoc, (x, maxClassIndex) = cv2.minMaxLoc(classes_scores)
                # 如果概率大于等于0.25，则保存边界框信息
                if maxScore >= 0.75:
                    box = [output[i][0] - 0.5 * output[i][2], output[i][1] - 0.5 * output[i][3],
                        output[i][2], output[i][3]]
                    boxes.append(box)
                    scores.append(maxScore)
                    class_ids.append(maxClassIndex)
            
            # 使用非最大抑制（NMS）合并重叠的边界框
            result_boxes = cv2.dnn.NMSBoxes(boxes, scores, 0.25, 0.45, 0.5)
            
            # 提取并暴露数据 
            detected_objects = extract_points_from_onnx(boxes, result_boxes, scale, min_area=20000)
            if callback is not None:
                # 如果外部传入了回调函数，就把检测到的5个点数据实时抛出去
                callback(detected_objects)
            
            # 输出结果
            for index in result_boxes:
                box = boxes[index]
                box_out = [round(box[0]*scale), round(box[1]*scale),
                        round((box[0] + box[2])*scale), round((box[1] + box[3])*scale)]
                box_width = box_out[2] - box_out[0]
                box_height = box_out[3] - box_out[1]

                # 计算矩形框的面积
                area = box_width * box_height
                if area < 20000:
                    continue
                # print("矩形:", names[class_ids[index]], scores[index], box_out)
                class_name = names[class_ids[index]]
                score = scores[index]
                # 在图像上绘制矩形框
                cv2.rectangle(img, (box_out[0], box_out[1]), (box_out[2], box_out[3]), (0, 0, 255), 5)
                # 在矩形框上方显示类别和置信度
                cv2.putText(img, f'{class_name}: {score:.2f}', (box_out[0], box_out[1] - 15),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 0, 255), 5)
            print("dT:", time.monotonic() - t1)

            cv2.imshow('Result', img)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
                    
    cv2.destroyAllWindows()


# 独立运行时的入口 
if __name__ == "__main__":
    # 当直接在终端输入 `python onnx_predict.py` 运行时，会执行这个分支，保持原有的摄像头画面和绘制不变。
    run_prediction_loop()