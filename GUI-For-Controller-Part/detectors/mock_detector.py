"""
Mock 检测器实现（多态实现二）
无需模型文件，用于无 ROS 2 / 无 YOLO 环境下演示 GUI 流程。
在图像中随机生成 N 个检测框，模拟 YOLO 输出格式。
"""
import random
import cv2
import numpy as np
from typing import List, Dict, Any
from .base_detector import BaseDetector


class MockDetector(BaseDetector):
    """随机生成检测结果的演示检测器"""

    CLASS_NAMES = ["part_a", "part_b", "part_c", "screw", "bracket"]

    def _load_model(self) -> None:
        # 无需加载任何模型
        self._input_size = (640, 640)

    def predict(self, image, **kwargs) -> List[Dict[str, Any]]:
        if image is None:
            return []
        h, w = image.shape[:2]
        conf = kwargs.get("conf_threshold", self.conf_threshold)
        min_area = kwargs.get("min_area", self.min_area)

        results: List[Dict[str, Any]] = []
        # 随机生成 0~5 个目标
        for _ in range(random.randint(0, 5)):
            bw = random.randint(int(w * 0.08), int(w * 0.25))
            bh = random.randint(int(h * 0.08), int(h * 0.25))
            x1 = random.randint(0, max(1, w - bw))
            y1 = random.randint(0, max(1, h - bh))
            x2, y2 = x1 + bw, y1 + bh
            if (x2 - x1) * (y2 - y1) < min_area:
                continue
            score = round(random.uniform(max(conf, 0.5), 0.99), 3)
            results.append({
                "corners": [(x1, y1), (x2, y1), (x2, y2), (x1, y2)],
                "center": ((x1 + x2) // 2, (y1 + y2) // 2),
                "class_id": random.randint(0, len(self.CLASS_NAMES) - 1),
                "score": score,
            })
        return results

    @property
    def name(self) -> str:
        return "Mock 演示"

    @property
    def class_names(self) -> list:
        return list(self.CLASS_NAMES)
