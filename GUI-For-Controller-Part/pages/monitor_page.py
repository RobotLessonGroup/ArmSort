"""
实时监控页（合并视觉检测）
- 上半：状态卡片网格
- 下半：实时视频流 + 目标检测 + 检测结果表
"""
import os
import yaml
import time
import cv2
import numpy as np
from datetime import datetime
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QComboBox, QPushButton, QTableWidget, QTableWidgetItem,
    QHeaderView, QSplitter,
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QColor

from interfaces.Communication.status_controller import GlobalStatusController
from interfaces.Communication.image_controller import get_latest_frame, release_image_controller
from widgets.status_card import StatusCard
from widgets.video_widget import VideoWidget
from detectors.detector_factory import DetectorFactory


TABLE_STYLE = """
    QTableWidget { background: #ffffff; border: 1px solid #f0f0f0; border-radius: 8px; gridline-color: #f5f5f5; font-size: 12px; }
    QTableWidget::item { padding: 6px 10px; border-bottom: 1px solid #fafafa; }
    QHeaderView::section { background: #fafafa; color: #8c8c8c; border: none; border-bottom: 1px solid #f0f0f0; padding: 8px 10px; font-size: 11px; font-weight: 600; }
"""


class MonitorPage(QWidget):
    """实时监控：状态卡片 + 视频流 + 目标检测"""

    def __init__(self, parent=None, *, status_ctrl=None):
        super().__init__(parent)
        self.status_ctrl = status_ctrl
        self._owns_status = status_ctrl is None
        self._last_frame = None
        self.detector = None
        self.current_arm: str = ""
        self._class_names: list = []

        if self._owns_status:
            self._init_status_ctrl()
        self._build_ui()
        self._switch_detector("mock")
        self._start_timers()

    def _init_status_ctrl(self):
        try:
            self.status_ctrl = GlobalStatusController()
        except Exception as e:
            print(f"[MonitorPage] 状态控制器初始化失败: {e}")
            self.status_ctrl = None

    def _switch_detector(self, detector_type: str, model_path: str = ""):
        try:
            self._last_frame = None
            self.detector = DetectorFactory.create(
                detector_type, model_path=model_path,
                conf_threshold=0.35, min_area=1000,
            )
            self._class_names = getattr(self.detector, "class_names", [])
            if self.detector.is_loaded:
                self.detector_label.setText(f"● {self.detector.name}")
                self.detector_label.setStyleSheet("color: #52c41a; font-weight: 600; font-size: 12px; background: transparent;")
            else:
                self.detector_label.setText(f"○ {self.detector.name} 未加载")
                self.detector_label.setStyleSheet("color: #8c8c8c; font-size: 12px; background: transparent;")
        except Exception as e:
            print(f"[MonitorPage] 检测器切换失败: {e}")

    # ══════════════════════════════════════════════════════════
    # UI
    # ══════════════════════════════════════════════════════════
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        # ── 标题行 ──
        header = QHBoxLayout()
        title = QLabel("实时监控")
        title.setFont(self._f(22, 700))
        title.setStyleSheet("color: #262626; background: transparent;")
        header.addWidget(title)
        sep = QLabel("·")
        sep.setFont(self._f(14, 400))
        sep.setStyleSheet("color: #bfbfbf; padding: 0 8px; background: transparent;")
        header.addWidget(sep)
        desc = QLabel("订阅 /global_arm_status + 视频流 + 目标检测")
        desc.setFont(self._f(13, 400))
        desc.setStyleSheet("color: #8c8c8c; background: transparent;")
        header.addWidget(desc)
        header.addStretch()
        self.detector_label = QLabel("● 检测器")
        self.detector_label.setStyleSheet("color: #52c41a; font-weight: 600; font-size: 12px; background: transparent;")
        header.addWidget(self.detector_label)
        layout.addLayout(header)

        # ── 视频 + 右侧面板 ──
        video_header = QHBoxLayout()
        video_header.addWidget(QLabel("实时视频 · 目标检测"))
        video_header.itemAt(0).widget().setFont(self._f(13, 600))
        video_header.itemAt(0).widget().setStyleSheet("color: #262626; background: transparent;")
        video_header.addStretch()
        video_header.addWidget(QLabel("机械臂:"))
        video_header.itemAt(video_header.count()-1).widget().setStyleSheet("color: #8c8c8c; background: transparent; font-size: 13px;")
        self.video_arm_combo = QComboBox()
        self.video_arm_combo.setMinimumWidth(140)
        self.video_arm_combo.setStyleSheet("""
            QComboBox { background: #ffffff; border: 1px solid #e8e8e8; border-radius: 8px; padding: 6px 10px; font-size: 13px; color: #262626; }
            QComboBox:focus { border-color: #1890ff; }
            QComboBox::drop-down { border: none; width: 20px; }
        """)
        self.video_arm_combo.currentTextChanged.connect(self._on_arm_changed)
        video_header.addWidget(self.video_arm_combo)
        layout.addLayout(video_header)

        # 抓拍按钮
        ctrl_bar = QHBoxLayout()
        ctrl_bar.addStretch()
        self.snap_btn = QPushButton("抓拍保存")
        self.snap_btn.setStyleSheet("""
            QPushButton { background: #1890ff; color: #ffffff; border: none; border-radius: 8px; padding: 8px 16px; font-size: 12px; font-weight: 600; }
            QPushButton:hover { background: #40a9ff; }
        """)
        self.snap_btn.clicked.connect(self._snapshot)
        ctrl_bar.addWidget(self.snap_btn)
        layout.addLayout(ctrl_bar)

        # 视频（左） + 状态&检测结果（右），可拖拽调整大小
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(6)
        splitter.setStyleSheet("QSplitter::handle { background: #e8e8e8; border-radius: 2px; }")

        video_card = QFrame()
        video_card.setStyleSheet("QFrame { background: #ffffff; border: 1px solid #f0f0f0; border-radius: 12px; }")
        vcl = QVBoxLayout(video_card); vcl.setContentsMargins(0, 0, 0, 0)
        self.video_widget = VideoWidget("Monitor")
        vcl.addWidget(self.video_widget)
        splitter.addWidget(video_card)

        # 右侧：当前机械臂状态卡片 + 检测结果（垂直可拖拽）
        v_splitter = QSplitter(Qt.Vertical)
        v_splitter.setHandleWidth(6)
        v_splitter.setStyleSheet("QSplitter::handle { background: #e8e8e8; border-radius: 2px; }")

        # 当前机械臂状态卡片
        self.current_status_card = StatusCard("")
        self.current_status_card.setMinimumWidth(280)
        self.current_status_card.setVisible(False)
        v_splitter.addWidget(self.current_status_card)

        # 检测结果卡片
        result_card = QFrame()
        result_card.setStyleSheet("QFrame { background: #ffffff; border: 1px solid #f0f0f0; border-radius: 12px; }")
        result_card.setMinimumWidth(280)
        rcl = QVBoxLayout(result_card)
        rcl.setContentsMargins(14, 12, 14, 12)
        rcl.setSpacing(8)
        rlbl = QLabel("检测结果")
        rlbl.setFont(self._f(13, 600))
        rlbl.setStyleSheet("color: #262626; background: transparent; border: none;")
        rcl.addWidget(rlbl)
        self.result_table = QTableWidget(0, 3)
        self.result_table.setHorizontalHeaderLabels(["名称", "置信度", "中心坐标"])
        self.result_table.setStyleSheet(TABLE_STYLE)
        self.result_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.result_table.setShowGrid(False)
        rcl.addWidget(self.result_table, 1)
        v_splitter.addWidget(result_card)
        v_splitter.setSizes([100, 300])

        splitter.addWidget(v_splitter)
        splitter.setSizes([650, 350])

        layout.addWidget(splitter, 1)

    # ══════════════════════════════════════════════════════════
    # 定时器
    # ══════════════════════════════════════════════════════════
    def _start_timers(self):
        self.status_timer = QTimer(self); self.status_timer.setInterval(1000); self.status_timer.timeout.connect(self._refresh_status)
        self.video_timer = QTimer(self); self.video_timer.setInterval(100); self.video_timer.timeout.connect(self._refresh_video)

    # ══════════════════════════════════════════════════════════
    # 外部接口
    # ══════════════════════════════════════════════════════════
    def set_arm_list(self, arm_list: list):
        current = self.video_arm_combo.currentText()
        self.video_arm_combo.blockSignals(True)
        self.video_arm_combo.clear()
        self.video_arm_combo.addItems(arm_list if arm_list else ["(暂无)"])
        if current and current in arm_list:
            self.video_arm_combo.setCurrentText(current)
        self.video_arm_combo.blockSignals(False)
        self._on_arm_changed(self.video_arm_combo.currentText())

    def set_detector(self, detector_type: str, model_path: str = ""):
        self._switch_detector(detector_type, model_path)

    # ══════════════════════════════════════════════════════════
    # 数据刷新
    # ══════════════════════════════════════════════════════════
    def _on_arm_changed(self, name: str):
        if name != self.current_arm:
            self._release_video()
            self.current_arm = name
        self._refresh_status()

    def _refresh_status(self):
        """只显示当前选中机械臂的状态"""
        if not self.status_ctrl or not self.current_arm:
            self.current_status_card.setVisible(False)
            return
        try:
            arm_data = self.status_ctrl.get_arm_status(self.current_arm)
        except Exception:
            self.current_status_card.setVisible(False)
            return

        if not arm_data:
            self.current_status_card.setVisible(False)
            return

        self.current_status_card.arm_id = self.current_arm
        self.current_status_card.name_label.setText(self.current_arm)
        self.current_status_card.update_status(arm_data)
        self.current_status_card.setVisible(True)

    def _release_video(self):
        release_image_controller(self.current_arm)
        self._last_frame = None
        self.result_table.setRowCount(0)
        self.video_widget.set_placeholder("等待视频流...")

    def hideEvent(self, event):
        self.video_timer.stop()
        self.status_timer.stop()
        self._release_video()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.status_timer.start()
        self.video_timer.start()
        self._refresh_status()

    def _refresh_video(self):
        if not self.isVisible() or not self.current_arm or self.current_arm == "(暂无)":
            return
        try:
            frame = get_latest_frame(self.current_arm)
        except Exception:
            frame = None
        if frame is None:
            self.video_widget.set_placeholder(f"等待 {self.current_arm} 视频流...")
            return

        if frame is self._last_frame:
            return
        self._last_frame = frame
        results = []
        cost_ms = 0.0
        if self.detector:
            self.detector.update_params(conf_threshold=0.35, min_area=1000)
            if self.detector.is_loaded:
                t0 = time.time()
                results = self.detector.predict(frame)
                cost_ms = (time.time() - t0) * 1000

        display = frame.copy()
        for obj in results:
            corners = obj["corners"]
            cv2.polylines(display, [np.array(corners, dtype=np.int32)], isClosed=True, color=(0, 255, 0), thickness=2)
            cx, cy = obj["center"]
            cv2.circle(display, (cx, cy), 4, (0, 0, 255), -1)
            cid = obj["class_id"]
            cname = self._class_names[cid] if cid < len(self._class_names) else f"cls_{cid}"
            label = f"{cname} {obj['score']:.2f}"
            cv2.putText(display, label, (cx + 8, cy - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(display, label, (cx + 8, cy - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA)

        online = "—"
        if self.status_ctrl:
            st = self.status_ctrl.get_arm_status(self.current_arm)
            online = st.get("connection", "—")
        self.video_widget.set_frame(display, osd={"Arm": self.current_arm, "Conn": online, "Detector": self.detector.name if self.detector else "None", "Objects": len(results), "Cost": f"{cost_ms:.1f}ms", "FPS": f"{self.video_widget._fps:.1f}"})

        self.result_table.setRowCount(len(results))
        for i, obj in enumerate(results):
            cid = obj["class_id"]
            cname = self._class_names[cid] if cid < len(self._class_names) else f"cls_{cid}"
            self.result_table.setItem(i, 0, QTableWidgetItem(cname))
            self.result_table.setItem(i, 1, QTableWidgetItem(f"{obj['score']:.3f}"))
            self.result_table.setItem(i, 2, QTableWidgetItem(str(obj["center"])))

    def _snapshot(self):
        if not self.current_arm or self.current_arm == "(暂无)":
            return
        try:
            frame = get_latest_frame(self.current_arm)
        except Exception:
            return
        if frame is None:
            return
        # 读取配置的抓拍保存路径
        config_yml = os.path.expanduser("~/.smartarm/config.yml")
        save_dir = os.path.expanduser("~/Pictures/snapshots")
        if os.path.exists(config_yml):
            try:
                with open(config_yml, "r") as f:
                    cfg = yaml.safe_load(f) or {}
                if cfg.get("snapshot_path"):
                    save_dir = os.path.expanduser(cfg["snapshot_path"])
            except Exception:
                pass
        os.makedirs(save_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(save_dir, f"{self.current_arm}_{ts}.jpg")
        cv2.imwrite(path, frame)
        print(f"[MonitorPage] 抓拍已保存: {path}")

    # ══════════════════════════════════════════════════════════
    def _f(self, size, weight=400):
        f = QFont("Inter, PingFang SC, Microsoft YaHei UI", size)
        f.setWeight(weight)
        return f

    def close(self):
        self.status_timer.stop()
        self.video_timer.stop()
        self._release_video()
        if self._owns_status and self.status_ctrl:
            try:
                self.status_ctrl.destroy()
            except Exception:
                pass
