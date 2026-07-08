"""
检测器抽象基类（多态核心）
所有具体检测算法（YOLO / Mock / 未来的 RT-DETR 等）都需继承此类。
GUI 层只依赖此接口，不直接依赖任何具体实现。
"""
from abc import ABC, abstractmethod
from typing import List, Dict, Tuple, Any, Optional


class BaseDetector(ABC):
    """检测器抽象基类"""

    def __init__(self, model_path: str = "", **kwargs: Any):
        self._model_path = model_path
        self._loaded = False
        # 推理相关默认参数（子类可覆盖）
        self.conf_threshold: float = float(kwargs.get("conf_threshold", 0.5))
        self.min_area: int = int(kwargs.get("min_area", 2000))
        self._input_size: Tuple[int, int] = (640, 640)
        try:
            self._load_model()
            self._loaded = True
        except Exception as e:
            # 加载失败不抛异常，由 is_loaded 暴露给上层
            self._last_error = str(e)
            self._loaded = False

    # ---------------- 抽象方法：子类必须实现 ----------------
    @abstractmethod
    def _load_model(self) -> None:
        """加载具体的模型文件/资源"""

    @abstractmethod
    def predict(self, image, **kwargs) -> List[Dict[str, Any]]:
        """
        对单张图像执行检测
        返回结构（统一约定）:
        [
            {
                "corners": [(x1,y1),(x2,y2),(x3,y3),(x4,y4)],  # 四角点（左上/右上/右下/左下）
                "center": (cx, cy),
                "class_id": int,
                "score": float
            },
            ...
        ]
        """

    @property
    @abstractmethod
    def name(self) -> str:
        """检测器显示名（用于下拉框/日志）"""

    # ---------------- 通用属性/方法 ----------------
    @property
    def input_size(self) -> Tuple[int, int]:
        return self._input_size

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    @property
    def model_path(self) -> str:
        return self._model_path

    @property
    def last_error(self) -> str:
        return getattr(self, "_last_error", "")

    def update_params(self, conf_threshold: Optional[float] = None,
                      min_area: Optional[int] = None) -> None:
        """运行时更新参数（供 GUI 滑块回调）"""
        if conf_threshold is not None:
            self.conf_threshold = float(conf_threshold)
        if min_area is not None:
            self.min_area = int(min_area)
