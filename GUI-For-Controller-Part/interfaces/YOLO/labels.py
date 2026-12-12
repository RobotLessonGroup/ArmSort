"""
YOLO 标签管理

- 默认 MODEL_LABELS 为硬编码标签
- 支持从 ONNX 模型目录读取 labels.txt / classes.txt / data.yaml
- get_labels() 返回当前活跃的标签列表
"""
import os
import yaml

# 默认硬编码标签（后备）
MODEL_LABELS = [
    'cat', 'dog', 'lion', 'rabbit', 'banana', 'Grape', 'cherry', 'pitaya',
    'eggplant', 'garlic', 'pumpkin', 'tomato', 'volkswagen', 'BMW',
    'lamborghini', 'SUZUKI', 'zero', 'one', 'two', 'nine',
    'A', 'B', 'E', 'F',
    'num1', 'num2', 'num3', 'num4', 'num5', 'num6', 'num7', 'num8', 'num9'
]

_active_labels = list(MODEL_LABELS)
_active_source = "默认"


def get_labels() -> list:
    """返回当前活跃的标签列表"""
    return list(_active_labels)


def get_label(class_id: int) -> str:
    """class_id → label 名称"""
    labels = get_labels()
    if 0 <= class_id < len(labels):
        return labels[class_id]
    return f"class_{class_id}"


def class_id_from_label(label: str) -> int:
    """label 名称 → class_id，找不到返回 -1"""
    labels = get_labels()
    try:
        return labels.index(label)
    except ValueError:
        # 不区分大小写再试
        lower = label.lower()
        for i, lbl in enumerate(labels):
            if lbl.lower() == lower:
                return i
        return -1


def get_label_source() -> str:
    """返回当前标签来源描述"""
    return _active_source


def try_load_labels_from_model_dir(model_path: str) -> bool:
    """
    尝试从 ONNX 模型所在目录加载标签文件。
    支持: labels.txt, classes.txt (每行一个标签), data.yaml (YOLO 格式 names 键)

    返回 True 表示成功加载。
    """
    global _active_labels, _active_source

    reset_to_default()
    if not model_path or not os.path.exists(model_path):
        return False

    model_dir = os.path.dirname(os.path.abspath(model_path))

    # 1) 尝试 labels.txt
    for candidate in ["labels.txt", "classes.txt"]:
        candidate_path = os.path.join(model_dir, candidate)
        if os.path.exists(candidate_path):
            try:
                with open(candidate_path, "r", encoding="utf-8") as f:
                    lines = [line.strip() for line in f if line.strip()]
                if lines:
                    _active_labels = lines
                    _active_source = f"ONNX模型目录: {candidate_path}"
                    print(f"[labels] 从 {candidate} 加载了 {len(lines)} 个标签")
                    return True
            except Exception:
                pass

    # 2) 尝试 data.yaml / dataset.yaml（YOLO 导出格式）
    for candidate in ["data.yaml", "dataset.yaml"]:
        candidate_path = os.path.join(model_dir, candidate)
        if os.path.exists(candidate_path):
            try:
                with open(candidate_path, "r", encoding="utf-8") as f:
                    data = yaml.safe_load(f)
                if isinstance(data, dict):
                    # YOLO data.yaml 中 names 可能是 list 或 dict
                    names = data.get("names")
                    if isinstance(names, list) and names:
                        _active_labels = [str(n) for n in names]
                        _active_source = f"ONNX模型目录: {candidate_path}"
                        print(f"[labels] 从 {candidate} 加载了 {len(names)} 个标签")
                        return True
                    elif isinstance(names, dict) and names:
                        # {0: 'cat', 1: 'dog'} 格式
                        indexed = {int(k): str(v) for k, v in names.items()}
                        if set(indexed) != set(range(len(indexed))):
                            continue
                        _active_labels = [indexed[i] for i in range(len(indexed))]
                        _active_source = f"ONNX模型目录: {candidate_path}"
                        print(f"[labels] 从 {candidate} 加载了 {len(_active_labels)} 个标签")
                        return True
            except Exception:
                pass

    return False


def reset_to_default():
    """重置为默认硬编码标签"""
    global _active_labels, _active_source
    _active_labels = list(MODEL_LABELS)
    _active_source = "默认"
