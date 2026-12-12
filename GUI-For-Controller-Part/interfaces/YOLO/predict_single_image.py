from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[2] / "model/best.onnx"


@lru_cache(maxsize=1)
def _read_model(path, modified_ns, size):
    return cv2.dnn.readNetFromONNX(path)


def load_model(model_path=DEFAULT_MODEL_PATH):
    """按文件路径和版本缓存，切换或替换模型时重新加载。"""
    path = Path(model_path).expanduser().resolve()
    stat = path.stat()
    return _read_model(str(path), stat.st_mtime_ns, stat.st_size)


def predict_single_image1(img, model, min_area=20000, conf_threshold=0.75):
    """
    对单张传入的图片进行预测，并返回物体对应的四个角及中心点坐标。
    
    参数:
        img: 输入的图像（OpenCV 读取的 Numpy 数组，BGR 格式）
        model: 已加载的 YOLO 模型
        min_area: 过滤检测框的最小面积阈值
        conf_threshold: 置信度阈值
        
    返回:
        一个列表，其中每个元素代表一个检测到的物体：
        [
            {
                "corners": [(左上x, 左上y), (右上x, 右上y), (右下x, 右下y), (左下x, 左下y)],
                "center": (中心x, 中心y),
                "class_id": 类别索引ID,
                "score": 置信度分数
            },
            ...
        ]
    """
    
    # 2. 动态获取传入图像的高度和宽度
    height, width = img.shape[:2]
    length = max(height, width)
    
    # 计算缩放比例，用于后续边界框坐标在原图上的缩放
    scale = length / 640
    
    # 3. 创建一个黑色正方形空白图像，尺寸为边长较大的一边（高宽比对齐填充）
    image = np.zeros((length, length, 3), np.uint8)
    # 将原始图像复制到黑色空白图像的左上角
    image[0:height, 0:width] = img
    
    # 4. 生成网络输入的 blob
    blob = cv2.dnn.blobFromImage(image, scalefactor=1 / 255, size=(640, 640), swapRB=True)
    model.setInput(blob)
    outputs = model.forward()
    
    # 5. 调整输出维度，转换成转置后的坐标行
    outputs = np.array([cv2.transpose(outputs[0])])
    rows = outputs.shape[1]

    boxes = []
    scores = []
    class_ids = []
    output = outputs[0]
    
    # ------------------ 纠错修改 1：解析检测结果候选框 ------------------
    for i in range(rows):
        classes_scores = output[i][4:]
        
        # 使用 NumPy 的 argmax 安全快速地获取最大概率值的列索引（即真正的 Class ID）
        maxClassIndex = int(np.argmax(classes_scores))
        maxScore = float(classes_scores[maxClassIndex])
        
        if maxScore >= conf_threshold:
            # 转换为 [xmin, ymin, width, height] 格式，供 NMS 算法使用
            box = [
                output[i][0] - 0.5 * output[i][2], 
                output[i][1] - 0.5 * output[i][3],
                output[i][2], 
                output[i][3]
            ]
            boxes.append(box)
            scores.append(maxScore)
            class_ids.append(maxClassIndex) # 此时写入 class_ids 中的将是真实的类别
            
    # 7. 非极大值抑制（NMS）合并重叠框
    result_boxes = cv2.dnn.NMSBoxes(boxes, scores, 0.25, 0.45, 0.5)
    
    detected_objects = []
    
    # 8. 处理并过滤最终保留下来的边界框
    for index in result_boxes:
        if isinstance(index, (list, np.ndarray)):
            idx = index[0]
        else:
            idx = index
            
        box = boxes[idx]
        
        # 还原坐标到原图的分辨率尺寸
        xmin = round(box[0] * scale)
        ymin = round(box[1] * scale)
        xmax = round((box[0] + box[2]) * scale)
        ymax = round((box[1] + box[3]) * scale)
        
        box_width = xmax - xmin
        box_height = ymax - ymin
        area = box_width * box_height
        
        # 面积阈值过滤
        if area < min_area:
            continue
            
        # 9. 计算并获取 4 个角点坐标
        top_left = (xmin, ymin)
        top_right = (xmax, ymin)
        bottom_right = (xmax, ymax)
        bottom_left = (xmin, ymax)
        corners = [top_left, top_right, bottom_right, bottom_left]
        
        # 10. 计算中心点坐标
        cx = round((xmin + xmax) / 2)
        cy = round((ymin + ymax) / 2)
        center = (cx, cy)
        
        # 11. 将结果存入字典
        detected_objects.append({
            "corners": corners,
            "center": center,
            "class_id": int(class_ids[idx]),
            "score": float(scores[idx])
        })
        
    return detected_objects


# ==================== 本地运行测试 ====================
if __name__ == "__main__":
    # 为了保证代码可以直接运行测试，这里使用 numpy 构造一张 1280x1024 尺寸的纯黑色虚拟图片
    print("正在构造一张 1280x1024 尺寸的虚拟测试图片...")
    test_img = np.zeros((1024, 1280, 3), dtype=np.uint8)
    
    # 模拟在图上画一些红色的几何图形，好让模型有像素可以分析
    cv2.rectangle(test_img, (200, 200), (400, 400), (0, 0, 255), -1)
    
    print("正在运行单张图片推理功能...")
    # 核心纠错 2：测试运行时，必须传入已载入的模型实例，不能直接传路径字符串
    try:
        model_path = "runs/detect/train/weights/best.onnx"
        # 先加载模型对象
        model_instance = load_model(model_path)
        
        results = predict_single_image1(
            img=test_img, 
            model=model_instance,  # 传入载入后的模型对象
            min_area=1000,         # 测试时调小面积，方便更容易捕捉模拟图形
            conf_threshold=0.15    # 测试时调低置信度
        )
        
        print("\n=== 推理测试运行成功 ===")
        print(f"共检测到符合要求的物体数量: {len(results)}")
        for i, obj in enumerate(results):
            print(f"目标 {i+1}:")
            print(f"  - 类别 ID: {obj['class_id']}")
            print(f"  - 置信度: {obj['score']:.4f}")
            print(f"  - 四个角坐标: {obj['corners']}")
            print(f"  - 中心点坐标: {obj['center']}")
            
    except Exception as e:
        print(f"\n未找到对应的模型文件或推理失败，错误详情如下:\n{e}")
        print("提示: 实际部署时请确保 'runs/detect/train/weights/best.onnx' 路径下的模型文件已存在。")