"""
视频显示控件（OpenCV BGR -> QImage -> QPixmap）
支持自动缩放保持比例，在画面上叠加 OSD 信息
"""
import cv2
import numpy as np
import time
from PyQt5.QtWidgets import QLabel, QFrame, QVBoxLayout
from PyQt5.QtGui import QImage, QPixmap, QPainter, QColor, QFont
from PyQt5.QtCore import Qt


class VideoWidget(QFrame):
    """统一的视频显示控件"""

    def __init__(self, title: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("VideoFrame")
        self._title = title
        self._last_fps_time = time.time()
        self._frame_count = 0
        self._fps = 0.0
        self._osd_lines: list = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setText(f"等待 {title} 视频流...")
        self.image_label.setStyleSheet("color: #6c7086; font-size: 14px;")
        layout.addWidget(self.image_label)

    def set_frame(self, bgr_frame: np.ndarray, osd: dict = None):
        """
        设置一帧 BGR 图像
        osd: 可选，叠加显示信息 dict，如 {"fps": 28, "model": "YOLO", "count": 3}
        """
        if bgr_frame is None:
            return

        # FPS 统计
        self._frame_count += 1
        now = time.time()
        if now - self._last_fps_time >= 1.0:
            self._fps = self._frame_count / (now - self._last_fps_time)
            self._frame_count = 0
            self._last_fps_time = now

        # BGR -> RGB
        rgb = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        qimg = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888).copy()

        # 叠加 OSD
        if osd:
            self._draw_osd(qimg, osd)

        pix = QPixmap.fromImage(qimg)
        # 缩放至控件大小（保持比例）
        scaled = pix.scaled(
            self.image_label.size(),
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation
        )
        self.image_label.setPixmap(scaled)

    def _draw_osd(self, qimg: QImage, osd: dict):
        """在 QImage 左上角绘制 OSD 信息"""
        painter = QPainter(qimg)
        painter.setRenderHint(QPainter.Antialiasing)
        font = QFont("Consolas", 12, QFont.Bold)
        painter.setFont(font)
        painter.setPen(QColor(0, 0, 0))

        y = 18
        for key, val in osd.items():
            text = f"{key}: {val}"
            # 黑色描边
            for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                painter.drawText(11 + dx, y + dy, text)
            # 青色前景
            painter.setPen(QColor(0, 217, 255))
            painter.drawText(11, y, text)
            painter.setPen(QColor(0, 0, 0))
            y += 20
        painter.end()

    def set_placeholder(self, text: str):
        """显示占位文本（无视频时）"""
        self.image_label.clear()
        self.image_label.setText(text)

    def clear(self):
        self.image_label.clear()
        self._frame_count = 0
        self._fps = 0.0
