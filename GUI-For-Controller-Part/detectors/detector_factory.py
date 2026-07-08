"""
检测器工厂（多态注册中心）
新增算法只需：1) 继承 BaseDetector  2) 在本工厂注册  3) 业务代码零改动
"""
from typing import Dict, Type
from .base_detector import BaseDetector
from .yolo_detector import YOLODetector
from .mock_detector import MockDetector


class DetectorFactory:
    _registry: Dict[str, Type[BaseDetector]] = {
        "yolo": YOLODetector,
        "mock": MockDetector,
    }

    @classmethod
    def create(cls, detector_type: str, **kwargs) -> BaseDetector:
        """
        工厂方法：返回具体检测器实例（对外暴露为 BaseDetector 抽象类型）
        这是多态的核心入口：调用方只持有 BaseDetector 引用，
        实际调用 predict() 时由具体子类决定行为。
        """
        key = detector_type.lower().strip()
        if key not in cls._registry:
            raise ValueError(
                f"未知检测器类型: '{detector_type}'. 可用: {cls.available_types()}"
            )
        return cls._registry[key](**kwargs)

    @classmethod
    def available_types(cls) -> list:
        return list(cls._registry.keys())

    @classmethod
    def register(cls, name: str, detector_cls: Type[BaseDetector]) -> None:
        """注册自定义检测器（扩展点）"""
        if not issubclass(detector_cls, BaseDetector):
            raise TypeError("检测器必须继承 BaseDetector")
        cls._registry[name.lower()] = detector_cls
