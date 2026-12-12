"""
YOLO 检测器实现
包装 SDK 内 YOLO.predict_single_image.load_model + predict_single_image1
"""
import os
from typing import List, Dict, Any
from .base_detector import BaseDetector

# 复用 SDK 中已有的 YOLO 推理函数（保持行为与 demo5 一致）
from interfaces.YOLO.predict_single_image import load_model as _sdk_load_model
from interfaces.YOLO.predict_single_image import predict_single_image1 as _sdk_predict
from interfaces.YOLO.labels import get_labels, try_load_labels_from_model_dir
from interfaces.YOLO.predict_single_image import DEFAULT_MODEL_PATH


class YOLODetector(BaseDetector):
    """基于 ONNX 的 YOLO 检测器（多态实现一）"""

    DEFAULT_MODEL_PATH = str(DEFAULT_MODEL_PATH)

    def _load_model(self) -> None:
        # 优先使用用户指定路径；为空时使用 SDK 默认路径
        path = self._model_path or self.DEFAULT_MODEL_PATH
        if not os.path.exists(path):
            raise FileNotFoundError(f"YOLO 模型文件不存在: {path}")
        # SDK 的 load_model 内部单例缓存
        self._net = _sdk_load_model(path)
        try_load_labels_from_model_dir(path)
        self._labels = get_labels()
        self._input_size = (640, 640)

    def predict(self, image, **kwargs) -> List[Dict[str, Any]]:
        if not self.is_loaded:
            return []
        conf = kwargs.get("conf_threshold", self.conf_threshold)
        area = kwargs.get("min_area", self.min_area)
        return _sdk_predict(
            img=image,
            model=self._net,
            min_area=area,
            conf_threshold=conf,
        )

    @property
    def name(self) -> str:
        return "YOLO ONNX"

    @property
    def class_names(self) -> list:
        return getattr(self, "_labels", [])
