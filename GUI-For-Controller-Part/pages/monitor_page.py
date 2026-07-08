"""
实时监控页（合并视觉检测）

- 上半：状态卡片网格（每台机械臂一张）
- 下半：实时视频流 + 目标检测（YOLO/Mock 多态） + 检测结果表
"""
import time
import cv2
import numpy as np
from datetime import datetime
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QGridLayout, QFrame,
    QComboBox, QPushButton, QGroupBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QDoubleSpinBox, QSpinBox, QFileDialog,
)
from PyQt5.QtCore import Qt, QTimer

# SDK 接口
from interfaces.Communication.status_controller import GlobalStatusController
from interfaces.Communication.image_controller import get_latest_frame
# 控件
from widgets.status_card import StatusCard
from widgets.video_widget import VideoWidget
# 检测器
from detectors.detector_factory import DetectorFactory


class MonitorPage(QWidget):
    """实时监控：状态卡片 + 视频流 + 目标检测"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.status_ctrl = None
        self.detector = None
        self.status_cards: dict = {}
        self.current_arm: str = ""
        self._class_names: list = []

        self._init_status_ctrl()
        self._build_ui()
        self._switch_detector("mock")
        self._start_timers()

    # ================================================================
    # 初始化
    # ================================================================
    def _init_status_ctrl(self):
        try:
            self.status_ctrl = GlobalStatusController()
            self._ros_ok = True
        except Exception as e:
            print(f"[MonitorPage] 状态控制器初始化失败: {e}")
            self.status_ctrl = None
            self._ros_ok = False

    def _switch_detector(self, detector_type: str, model_path: str = ""):
        """工厂方法创建检测器（多态）"""
        try:
            self.detector = DetectorFactory.create(
                detector_type, model_path=model_path,
                conf_threshold=self.conf_spin.value(),
                min_area=self.area_spin.value(),
            )
            self._class_names = getattr(self.detector, "class_names", [])
            if self.detector.is_loaded:
                self.detector_label.setText(f"● {self.detector.name}")
                self.detector_label.setObjectName("StatusOn")
            else:
                self.detector_label.setText(f"○ {self.detector.name} 未加载")
                self.detector_label.setObjectName("StatusOff")
            self.detector_label.style().unpolish(self.detector_label)
            self.detector_label.style().polish(self.detector_label)
        except Exception as e:
            print(f"[MonitorPage] 检测器切换失败: {e}")

    # ================================================================
    # UI 构建
    # ================================================================
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ---- 标题行 ----
        header = QHBoxLayout()
        header.setContentsMargins(24, 8, 24, 4)
        title = QLabel("实时监控")
        title.setObjectName("PageHeader")
        header.addWidget(title)
        desc = QLabel("  ·  订阅 /global_arm_status + 视频流 + 目标检测")
        desc.setObjectName("PageDesc")
        header.addWidget(desc)
        header.addStretch()
        self.detector_label = QLabel("● 检测器")
        self.detector_label.setObjectName("StatusOn")
        header.addWidget(self.detector_label)
        layout.addLayout(header)

        # ---- 状态卡片网格 ----
        cards_label = QLabel("▶ 机械臂状态")
        cards_label.setStyleSheet(
            "color: #00d9ff; font-weight: 600; padding: 4px 24px; font-size: 13px;"
        )
        layout.addWidget(cards_label)
        self.cards_container = QWidget()
        self.cards_layout = QGridLayout(self.cards_container)
        self.cards_layout.setContentsMargins(24, 2, 24, 4)
        self.cards_layout.setSpacing(8)
        layout.addWidget(self.cards_container)

        # ---- 视频 + 检测主体 ----
        video_header = QHBoxLayout()
        video_header.setContentsMargins(24, 6, 24, 2)
        video_header.addWidget(QLabel("▶ 实时视频 · 目标检测"))
        video_header.addStretch()
        video_header.addWidget(QLabel("机械臂:"))
        self.video_arm_combo = QComboBox()
        self.video_arm_combo.setMinimumWidth(140)
        self.video_arm_combo.currentTextChanged.connect(self._on_arm_changed)
        video_header.addWidget(self.video_arm_combo)
        layout.addLayout(video_header)

        # 检测参数
        ctrl_bar = QHBoxLayout()
        ctrl_bar.setContentsMargins(24, 2, 24, 4)
        ctrl_bar.addWidget(QLabel("置信度:"))
        self.conf_spin = QDoubleSpinBox()
        self.conf_spin.setRange(0.1, 0.99)
        self.conf_spin.setSingleStep(0.05)
        self.conf_spin.setValue(0.35)
        self.conf_spin.setMaximumWidth(80)
        ctrl_bar.addWidget(self.conf_spin)

        ctrl_bar.addWidget(QLabel("最小面积:"))
        self.area_spin = QSpinBox()
        self.area_spin.setRange(100, 100000)
        self.area_spin.setSingleStep(500)
        self.area_spin.setValue(1000)
        self.area_spin.setMaximumWidth(100)
        ctrl_bar.addWidget(self.area_spin)

        self.snap_btn = QPushButton("抓拍保存")
        self.snap_btn.setObjectName("PrimaryBtn")
        self.snap_btn.clicked.connect(self._snapshot)
        ctrl_bar.addWidget(self.snap_btn)
        ctrl_bar.addStretch()
        layout.addLayout(ctrl_bar)

        # 视频 + 结果表（左右分栏）
        body = QHBoxLayout()
        body.setContentsMargins(24, 4, 24, 12)
        body.setSpacing(12)

        video_container = QFrame()
        video_container.setObjectName("VideoFrame")
        video_container.setMinimumHeight(380)
        vc_layout = QVBoxLayout(video_container)
        vc_layout.setContentsMargins(0, 0, 0, 0)
        self.video_widget = VideoWidget("Monitor")
        vc_layout.addWidget(self.video_widget)
        body.addWidget(video_container, 3)

        # 右侧：检测结果表
        right_panel = QVBoxLayout()
        right_panel.addWidget(QLabel("检测结果"))
        self.result_table = QTableWidget(0, 4)
        self.result_table.setHorizontalHeaderLabels(
            ["#", "名称", "置信度", "中心坐标"]
        )
        self.result_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.result_table.setMaximumWidth(320)
        right_panel.addWidget(self.result_table, 1)
        body.addLayout(right_panel, 1)

        layout.addLayout(body, 1)

    # ================================================================
    # 定时器
    # ================================================================
    def _start_timers(self):
        # 状态刷新 1Hz
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(1000)
        self.status_timer.timeout.connect(self._refresh_status)
        self.status_timer.start()
        # 视频 + 检测刷新 ~10Hz
        self.video_timer = QTimer(self)
        self.video_timer.setInterval(100)
        self.video_timer.timeout.connect(self._refresh_video)
        self.video_timer.start()

    # ================================================================
    # 外部接口
    # ================================================================
    def set_arm_list(self, arm_list: list):
        current = self.video_arm_combo.currentText()
        self.video_arm_combo.blockSignals(True)
        self.video_arm_combo.clear()
        self.video_arm_combo.addItems(arm_list if arm_list else ["(暂无)"])
        if current and current in arm_list:
            self.video_arm_combo.setCurrentText(current)
        self.video_arm_combo.blockSignals(False)
        self.current_arm = self.video_arm_combo.currentText()

    def set_detector(self, detector_type: str, model_path: str = ""):
        """供设置页调用：切换检测器"""
        self._switch_detector(detector_type, model_path)

    # ================================================================
    # 数据刷新
    # ================================================================
    def _on_arm_changed(self, name: str):
        self.current_arm = name

    def _refresh_status(self):
        if not self.status_ctrl:
            return
        try:
            statuses = self.status_ctrl.get_all_statuses()
        except Exception:
            return
        for arm_id, card in list(self.status_cards.items()):
            if arm_id not in statuses:
                card.setVisible(False)
        for i, (arm_id, st) in enumerate(statuses.items()):
            if arm_id not in self.status_cards:
                card = StatusCard(arm_id)
                self.status_cards[arm_id] = card
                self.cards_layout.addWidget(card, i // 4, i % 4)
            self.status_cards[arm_id].update_status(st)
            self.status_cards[arm_id].setVisible(True)

    def _refresh_video(self):
        """视频取流 + 目标检测"""
        if not self.current_arm or self.current_arm == "(暂无)":
            return
        try:
            frame = get_latest_frame(self.current_arm)
        except Exception:
            frame = None
        if frame is None:
            self.video_widget.set_placeholder(f"等待 {self.current_arm} 视频流...")
            return

        # 目标检测
        results = []
        cost_ms = 0.0
        if self.detector:
            self.detector.update_params(
                conf_threshold=self.conf_spin.value(),
                min_area=self.area_spin.value(),
            )
            if self.detector.is_loaded:
                t0 = time.time()
                results = self.detector.predict(frame)
                cost_ms = (time.time() - t0) * 1000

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
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                        (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(display, label, (cx + 8, cy - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                        (0, 255, 255), 1, cv2.LINE_AA)

        # OSD
        online = ""
        if self.status_ctrl:
            st = self.status_ctrl.get_arm_status(self.current_arm)
            online = st.get("connection", "-")
        self.video_widget.set_frame(
            display,
            osd={
                "Arm": self.current_arm,
                "Conn": online,
                "Detector": self.detector.name if self.detector else "None",
                "Objects": len(results),
                "Cost": f"{cost_ms:.1f}ms",
                "FPS": f"{self.video_widget._fps:.1f}",
            }
        )

        # 检测结果表
        self.result_table.setRowCount(len(results))
        for i, obj in enumerate(results):
            cid = obj["class_id"]
            cname = (self._class_names[cid]
                     if cid < len(self._class_names) else f"cls_{cid}")
            self.result_table.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            self.result_table.setItem(i, 1, QTableWidgetItem(cname))
            self.result_table.setItem(i, 2, QTableWidgetItem(f"{obj['score']:.3f}"))
            self.result_table.setItem(i, 3, QTableWidgetItem(str(obj["center"])))

    def _snapshot(self):
        if not self.current_arm or self.current_arm == "(暂无)":
            return
        try:
            frame = get_latest_frame(self.current_arm)
        except Exception:
            return
        if frame is None:
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path, _ = QFileDialog.getSaveFileName(
            self, "保存抓拍", f"snapshot_{self.current_arm}_{ts}.jpg",
            "Images (*.jpg *.png)"
        )
        if path:
            cv2.imwrite(path, frame)
            print(f"[MonitorPage] 抓拍已保存: {path}")

    # ================================================================
    # 清理
    # ================================================================
    def close(self):
        self.status_timer.stop()
        self.video_timer.stop()
        if self.status_ctrl:
            try:
                self.status_ctrl.destroy()
            except Exception:
                pass
