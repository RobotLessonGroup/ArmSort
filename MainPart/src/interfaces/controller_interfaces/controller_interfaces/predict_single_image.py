import os
import cv2
import numpy as np
import yaml  # 需要提前通过 pip install pyyaml 安装

# 默认的配置文件与模型存储路径（统一指向用户家目录下的 .smartarm）
DEFAULT_DIR = os.path.join(os.path.expanduser("~"), ".smartarm")
DEFAULT_CONFIG_PATH = os.path.join(DEFAULT_DIR, "config.yml")
DEFAULT_MODEL_PATH = os.path.join(DEFAULT_DIR, "best.onnx")

# 定义全局变量，用于缓存加载后的模型，避免每次调用函数时都重复读取模型文件导致变慢
_MODEL_NET = None


def get_model_path_from_config(config_file=None):
    """
    解析 config.yml 并尝试获取模型路径。
    如果获取到的是相对路径（如 "best.onnx"），会将其补全为相对于该配置文件目录的绝对路径。
    """
    if config_file is None:
        config_file = DEFAULT_CONFIG_PATH

    if not os.path.exists(config_file):
        return None

    try:
        with open(config_file, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f)

        if not config or not isinstance(config, dict):
            return None

        path = None
        # 尝试读取格式 A (model_path: "...")
        if "model_path" in config:
            path = config["model_path"]
        # 尝试读取格式 B (model -> path: "...")
        elif "model" in config and isinstance(config["model"], dict):
            path = config["model"].get("path")

        if path:
            # 展开家目录符号 ~
            path = os.path.expanduser(str(path))
            # 如果是相对路径，则解析为相对于配置文件所在目录的绝对路径
            if not os.path.isabs(path):
                config_dir = os.path.dirname(os.path.abspath(config_file))
                path = os.path.abspath(os.path.join(config_dir, path))
            return path

    except Exception as e:
        print(f"警告：读取或解析配置文件 {config_file} 时发生错误: {e}")

    return None


def load_model(config_file=None):
    """
    加载模型函数（单例模式，避免重复加载）
    加载顺序：
    1. 尝试从 config_file (默认 ~/.smartarm/config.yml) 中获取配置路径并加载
    2. 降级尝试：若配置文件不存在或没有路径，自动检索家目录下的 ~/.smartarm/best.onnx
    """
    global _MODEL_NET
    if _MODEL_NET is None:
        if config_file is None:
            config_file = DEFAULT_CONFIG_PATH

        # 1. 尝试从 config.yml 获取路径
        model_path = get_model_path_from_config(config_file)

        if model_path:
            print(f"已从 {config_file} 读取并解析到模型路径: {model_path}")
        else:
            # 2. 未读到配置，自动使用 ~/.smartarm/best.onnx
            model_path = DEFAULT_MODEL_PATH

        # 3. 检查最终确定的路径是否存在
        if not os.path.exists(model_path):
            raise FileNotFoundError(
                f"未能在路径找到模型文件：'{model_path}'\n"
                f"请检查 {config_file} 配置，或将模型放置于：\n"
                f"{DEFAULT_MODEL_PATH}"
            )

        print(f"正在加载模型文件: {model_path}")
        _MODEL_NET = cv2.dnn.readNetFromONNX(model_path)
    return _MODEL_NET


def predict_single_image1(img, model, min_area=20000, conf_threshold=0.75):
    """
    对单张传入的图片进行预测，并返回物体对应的四个角及中心点坐标。
    """
    height, width = img.shape[:2]
    length = max(height, width)

    # 计算缩放比例，用于后续边界框坐标在原图上的缩放
    scale = length / 640

    # 创建一个黑色正方形空白图像，尺寸为边长较大的一边（高宽比对齐填充）
    image = np.zeros((length, length, 3), np.uint8)
    image[0:height, 0:width] = img

    # 生成网络输入的 blob
    blob = cv2.dnn.blobFromImage(
        image, scalefactor=1 / 255, size=(640, 640), swapRB=True
    )
    model.setInput(blob)
    outputs = model.forward()

    # 调整输出维度，转换成转置后的坐标行
    outputs = np.array([cv2.transpose(outputs[0])])
    rows = outputs.shape[1]

    boxes = []
    scores = []
    class_ids = []
    output = outputs[0]

    # 解析检测结果候选框
    for i in range(rows):
        classes_scores = output[i][4:]

        maxClassIndex = int(np.argmax(classes_scores))
        maxScore = float(classes_scores[maxClassIndex])

        if maxScore >= conf_threshold:
            box = [
                output[i][0] - 0.5 * output[i][2],
                output[i][1] - 0.5 * output[i][3],
                output[i][2],
                output[i][3],
            ]
            boxes.append(box)
            scores.append(maxScore)
            class_ids.append(maxClassIndex)

    # 非极大值抑制（NMS）合并重叠框
    result_boxes = cv2.dnn.NMSBoxes(boxes, scores, 0.25, 0.45, 0.5)

    detected_objects = []

    # 处理并过滤最终保留下来的边界框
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

        # 计算并获取 4 个角点坐标
        top_left = (xmin, ymin)
        top_right = (xmax, ymin)
        bottom_right = (xmax, ymax)
        bottom_left = (xmin, ymax)
        corners = [top_left, top_right, bottom_right, bottom_left]

        # 计算中心点坐标
        cx = round((xmin + xmax) / 2)
        cy = round((ymin + ymax) / 2)
        center = (cx, cy)

        # 将结果存入字典
        detected_objects.append(
            {
                "corners": corners,
                "center": center,
                "class_id": int(class_ids[idx]),
                "score": float(scores[idx]),
            }
        )

    return detected_objects


# ==================== 本地运行测试 ====================
if __name__ == "__main__":
    print("正在构造一张 1280x1024 尺寸的虚拟测试图片...")
    test_img = np.zeros((1024, 1280, 3), dtype=np.uint8)

    # 模拟画一些几何图形
    cv2.rectangle(test_img, (200, 200), (400, 400), (0, 0, 255), -1)

    print("正在运行单张图片推理功能...")
    try:
        # load_model 无需再传参，其内部默认直接寻找家目录下的 ~/.smartarm/config.yml
        model_instance = load_model()

        results = predict_single_image1(
            img=test_img,
            model=model_instance,
            min_area=1000,
            conf_threshold=0.15,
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
        print(f"\n模型加载或推理失败，错误详情如下:\n{e}")