"""
视觉检测页 - 多态检测器架构演示
调用 get_latest_frame + BaseDetector.predict (多态)
"""
import time
import cv2
import numpy as np
from datetime import datetime
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QComboBox, QFileDialog, QDoubleSpinBox, QSpinBox
)
from PyQt5.QtCore import Qt, QTimer

# 调用 SDK 接口
from interfaces.Communication.image_controller import get_latest_frame
# 多态检测器
from detectors.detector_factory import DetectorFactory
from widgets.video_widget import VideoWidget


class VisionPage(QWidget):
    """视觉检测：实时画面 + YOLO/Mock 检测 + 结果表"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.detector = None
        self.current_arm: str = ""
        self._class_names: list = []
        self._build_ui()
        self._switch_detector("mock")
        self._start_timer()

    def _switch_detector(self, detector_type: str, model_path: str = ""):
        """工厂方法创建检测器（多态核心）"""
        try:
            self.detector = DetectorFactory.create(
                detector_type, model_path=model_path,
                conf_threshold=self.conf_spin.value(),
                min_area=self.area_spin.value(),
            )
            self._class_names = getattr(self.detector, "class_names", [])
            if self.detector.is_loaded:
                self.detector_status_label.setText(f"● {self.detector.name} 已加载")
                self.detector_status_label.setObjectName("StatusOn")
            else:
                self.detector_status_label.setText(
                    f"○ {self.detector.name} 加载失败 ({self.detector.last_error})"
                )
                self.detector_status_label.setObjectName("StatusOff")
            self.detector_status_label.style().unpolish(self.detector_status_label)
            self.detector_status_label.style().polish(self.detector_status_label)
        except Exception as e:
            self._log(f"[错误] 检测器切换失败: {e}")

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 标题
        title = QLabel("视觉检测")
        title.setObjectName("PageHeader")
        desc = QLabel("实时取流 + 检测器推理（多态：YOLO/Mock 可切换）")
        desc.setObjectName("PageDesc")
        layout.addWidget(title)
        desc_widget = QWidget()
        desc_layout = QHBoxLayout(desc_widget)
        desc_layout.setContentsMargins(24, 0, 24, 8)
        desc_layout.addWidget(desc)
        desc_layout.addStretch()
        self.detector_status_label = QLabel("初始化中...")
        self.detector_status_label.setObjectName("StatusOn")
        desc_layout.addWidget(self.detector_status_label)
        layout.addWidget(desc_widget)

        # 主体：左视频 / 右结果
        body = QHBoxLayout()
        body.setContentsMargins(24, 8, 24, 8)
        body.setSpacing(16)

        # 左侧
        left = QVBoxLayout()

        video_container = QFrame()
        video_container.setObjectName("VideoFrame")
        video_container.setMinimumHeight(420)
        vc_layout = QVBoxLayout(video_container)
        vc_layout.setContentsMargins(0, 0, 0, 0)
        self.video_widget = VideoWidget("Vision")
        vc_layout.addWidget(self.video_widget)
        left.addWidget(video_container, 1)

        # 控制区
        ctrl_box = QGroupBox("检测参数（运行时实时生效）")
        ctrl_layout = QHBoxLayout()
        ctrl_layout.addWidget(QLabel("置信度:"))
        self.conf_spin = QDoubleSpinBox()
        self.conf_spin.setRange(0.1, 0.99)
        self.conf_spin.setSingleStep(0.05)
        self.conf_spin.setValue(0.35)
        ctrl_layout.addWidget(self.conf_spin)

        ctrl_layout.addWidget(QLabel("最小面积:"))
        self.area_spin = QSpinBox()
        self.area_spin.setRange(100, 100000)
        self.area_spin.setSingleStep(500)
        self.area_spin.setValue(1000)
        ctrl_layout.addWidget(self.area_spin)

        ctrl_layout.addWidget(QLabel("机械臂:"))
        self.arm_combo = QComboBox()
        self.arm_combo.setMinimumWidth(140)
        self.arm_combo.addItems(["(暂无)"])
        self.arm_combo.currentTextChanged.connect(self._on_arm_changed)
        ctrl_layout.addWidget(self.arm_combo)

        self.snap_btn = QPushButton("抓拍保存")
        self.snap_btn.clicked.connect(self._snapshot)
        ctrl_layout.addWidget(self.snap_btn)
        ctrl_layout.addStretch()
        ctrl_box.setLayout(ctrl_layout)
        left.addWidget(ctrl_box)

        body.addLayout(left, 3)

        # 右侧
        right = QVBoxLayout()
        right.addWidget(QLabel("检测结果"))
        self.result_table = QTableWidget(0, 5)
        self.result_table.setHorizontalHeaderLabels(
            ["#", "Class ID", "名称", "置信度", "中心坐标"]
        )
        self.result_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setEditTriggers(QTableWidget.NoEditTriggers)
        right.addWidget(self.result_table, 1)

        self.log_view = QLabel("")
        self.log_view.setStyleSheet(
            "color: #6c7086; font-size: 12px; padding: 4px;"
        )
        self.log_view.setWordWrap(True)
        right.addWidget(self.log_view)
        body.addLayout(right, 2)

        layout.addLayout(body, 1)

    def _start_timer(self):
        self.timer = QTimer(self)
        self.timer.setInterval(100)  # 10Hz 检测循环
        self.timer.timeout.connect(self._refresh)
        self.timer.start()

    def _on_arm_changed(self, name: str):
        self.current_arm = name

    def set_arm_list(self, arm_list: list):
        current = self.arm_combo.currentText()
        self.arm_combo.blockSignals(True)
        self.arm_combo.clear()
        self.arm_combo.addItems(arm_list if arm_list else ["(暂无)"])
        if current and current in arm_list:
            self.arm_combo.setCurrentText(current)
        self.arm_combo.blockSignals(False)
        self.current_arm = self.arm_combo.currentText()

    def set_detector(self, detector_type: str, model_path: str = ""):
        """供设置页调用：切换检测器"""
        self._switch_detector(detector_type, model_path)

    def _refresh(self):
        if not self.current_arm or self.current_arm == "(暂无)":
            return
        try:
            frame = get_latest_frame(self.current_arm)
        except Exception:
            frame = None
        if frame is None:
            self.video_widget.set_placeholder(f"等待 {self.current_arm} 视频流...")
            return

        # 多态调用
        if self.detector:
            self.detector.update_params(
                conf_threshold=self.conf_spin.value(),
                min_area=self.area_spin.value(),
            )
            t0 = time.time()
            results = self.detector.predict(frame) if self.detector.is_loaded else []
            cost_ms = (time.time() - t0) * 1000
        else:
            results = []
            cost_ms = 0

        # 绘制检测框
        display = frame.copy()
        for obj in results:
            corners = obj["corners"]
            cv2.polylines(display, [np.array(corners, dtype=np.int32)],
                          isClosed=True, color=(0, 255, 0), thickness=2)
            cx, cy = obj["center"]
            cv2.circle(display, (cx, cy), 4, (0, 0, 255), -1)
            cid = obj["class_id"]
            cname = (self._class_names[cid]
                     if cid < len(self._class_names) else f"cls_{cid}")
            label = f"{cname} {obj['score']:.2f}"
            cv2.putText(display, label, (cx + 8, cy - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                        (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(display, label, (cx + 8, cy - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                        (0, 255, 255), 1, cv2.LINE_AA)

        self.video_widget.set_frame(
            display,
            osd={
                "Detector": self.detector.name if self.detector else "None",
                "Objects": len(results),
                "Cost": f"{cost_ms:.1f}ms",
                "FPS": f"{self.video_widget._fps:.1f}",
            }
        )

        self.result_table.setRowCount(len(results))
        for i, obj in enumerate(results):
            cid = obj["class_id"]
            cname = (self._class_names[cid]
                     if cid < len(self._class_names) else f"cls_{cid}")
            self.result_table.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            self.result_table.setItem(i, 1, QTableWidgetItem(str(cid)))
            self.result_table.setItem(i, 2, QTableWidgetItem(cname))
            self.result_table.setItem(i, 3, QTableWidgetItem(f"{obj['score']:.3f}"))
            self.result_table.setItem(i, 4, QTableWidgetItem(str(obj["center"])))

    def _snapshot(self):
        if not self.current_arm or self.current_arm == "(暂无)":
            return
        try:
            frame = get_latest_frame(self.current_arm)
        except Exception:
            frame = None
        if frame is None:
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"snapshot_{self.current_arm}_{ts}.jpg"
        path, _ = QFileDialog.getSaveFileName(
            self, "保存抓拍", default_name, "Images (*.jpg *.png)"
        )
        if path:
            cv2.imwrite(path, frame)
            self._log(f"抓拍已保存: {path}")

    def _log(self, msg: str):
        self.log_view.setText(
            f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
        )

    def close(self):
        if self.timer:
            self.timer.stop()
