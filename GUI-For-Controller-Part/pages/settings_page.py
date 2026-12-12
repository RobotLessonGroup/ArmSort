"""
系统设置页
- 读取 ~/.smartarm/config.yml 的 model_path
- 用户可浏览选择 ONNX 模型，保存到配置文件
- 加载模型并应用到检测器
- 页面刷新间隔设置
"""
import os
import yaml
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGroupBox, QFileDialog, QComboBox, QLineEdit, QSpinBox,
)
from PyQt5.QtCore import pyqtSignal

# 配置文件路径
CONFIG_PATH = os.path.expanduser("~/.smartarm/config.yml")        # ONNX 模型（MainPart 共用）
GUI_CONFIG_PATH = os.path.expanduser("~/.smartarm/gui_config.yml") # GUI 专属设置

# SDK 模型加载
from interfaces.YOLO.predict_single_image import load_model as sdk_load_model
# 检测器工厂
from detectors.detector_factory import DetectorFactory


class SettingsPage(QWidget):
    """系统设置：模型配置 + 检测器切换"""

    detector_change_requested = pyqtSignal(str, str)  # (type, model_path)
    refresh_interval_changed = pyqtSignal(int)          # (seconds)
    shutdown_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._config_data = {}
        self._model_loaded = False
        self._resolved_model_path = ""

        self._load_config()
        self._resolve_model_path()
        self._build_ui()
        self._init_gui_settings()
        self._refresh_model_ui()

    def _init_gui_settings(self):
        """从 gui_config.yml 恢复 GUI 设置 UI 状态"""
        # 主题
        theme = str(self._gui_config.get("theme", "dark"))
        idx = self.theme_combo.findText(theme)
        if idx >= 0:
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentIndex(idx)
            self.theme_combo.blockSignals(False)
        # 检测器类型
        det_type = self._gui_config.get("detector_type", "")
        if isinstance(det_type, str) and det_type:
            idx = self.detector_combo.findText(det_type)
            if idx >= 0:
                self.detector_combo.blockSignals(True)
                self.detector_combo.setCurrentIndex(idx)
                self.detector_combo.blockSignals(False)

    # ================================================================
    # 配置读写
    # ================================================================
    def _load_config(self):
        """读取 config.yml（仅 ONNX 模型路径）+ gui_config.yml（其余 GUI 设置）"""
        # ONNX 模型路径 → config.yml
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    self._config_data = yaml.safe_load(f) or {}
                if not isinstance(self._config_data, dict):
                    self._config_data = {}
            except Exception as e:
                self._config_data = {"_error": str(e)}
        else:
            self._config_data = {}

        # GUI 设置 → gui_config.yml
        self._gui_config = {}
        if os.path.exists(GUI_CONFIG_PATH):
            try:
                with open(GUI_CONFIG_PATH, "r", encoding="utf-8") as f:
                    self._gui_config = yaml.safe_load(f) or {}
                if not isinstance(self._gui_config, dict):
                    self._gui_config = {}
            except Exception:
                pass

    def _save_config(self):
        """仅保存 ONNX 模型路径到 config.yml"""
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            yaml.safe_dump(self._config_data, f, allow_unicode=True, default_flow_style=False)

    def _save_gui_config(self):
        """保存 GUI 设置到 gui_config.yml"""
        os.makedirs(os.path.dirname(GUI_CONFIG_PATH), exist_ok=True)
        with open(GUI_CONFIG_PATH, "w", encoding="utf-8") as f:
            yaml.safe_dump(self._gui_config, f, allow_unicode=True, default_flow_style=False)

    @property
    def _config_model_path(self) -> str:
        value = self._config_data.get("model_path")
        return value if isinstance(value, str) else ""

    def _resolve_model_path(self):
        raw = self._config_model_path
        if not raw:
            self._resolved_model_path = ""
            return
        raw = os.path.expanduser(raw)
        if os.path.isabs(raw):
            self._resolved_model_path = raw
        else:
            project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            self._resolved_model_path = os.path.join(project_root, raw)

    # ================================================================
    # UI
    # ================================================================
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        title = QLabel("系统设置")
        title.setObjectName("PageHeader")
        layout.addWidget(title)

        desc = QLabel(f"配置文件 · {CONFIG_PATH}")
        desc.setObjectName("PageDesc")
        layout.addWidget(desc)

        body = QVBoxLayout()
        body.setContentsMargins(24, 12, 24, 12)
        body.setSpacing(12)

        # ---- ONNX 模型配置 ----
        model_box = QGroupBox("ONNX 模型配置")
        model_layout = QVBoxLayout()

        # 模型路径输入 + 浏览
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("模型路径:"))
        self.model_path_edit = QLineEdit()
        self.model_path_edit.setPlaceholderText("如 ~/.smartarm/best.onnx 或 model/best.onnx")
        self.model_path_edit.setText(self._config_model_path)
        row1.addWidget(self.model_path_edit, 1)

        browse_btn = QPushButton("浏览...")
        browse_btn.clicked.connect(self._browse_model)
        row1.addWidget(browse_btn)
        model_layout.addLayout(row1)

        # 解析后的绝对路径
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("解析路径:"))
        self.resolved_path_label = QLabel("-")
        self.resolved_path_label.setStyleSheet("color: #6c7086; font-size: 11px;")
        self.resolved_path_label.setWordWrap(True)
        row2.addWidget(self.resolved_path_label, 1)
        model_layout.addLayout(row2)

        # 操作按钮
        row3 = QHBoxLayout()
        self.save_btn = QPushButton("保存到配置")
        self.save_btn.setObjectName("PrimaryBtn")
        self.save_btn.clicked.connect(self._save_model_path)
        row3.addWidget(self.save_btn)

        self.load_btn = QPushButton("加载模型")
        self.load_btn.clicked.connect(self._load_model)
        row3.addWidget(self.load_btn)

        self.model_status = QLabel("未加载")
        self.model_status.setStyleSheet("color: #6c7086;")
        row3.addWidget(self.model_status)
        row3.addStretch()
        model_layout.addLayout(row3)

        model_box.setLayout(model_layout)
        body.addWidget(model_box)

        # ---- 检测器类型 ----
        det_box = QGroupBox("检测器类型")
        det_layout = QHBoxLayout()
        det_layout.addWidget(QLabel("当前:"))
        self.detector_combo = QComboBox()
        self.detector_combo.addItems(DetectorFactory.available_types())
        self.detector_combo.currentTextChanged.connect(self._on_detector_type_changed)
        det_layout.addWidget(self.detector_combo)
        det_layout.addStretch()
        det_box.setLayout(det_layout)
        body.addWidget(det_box)

        # ---- 页面刷新间隔 ----
        refresh_box = QGroupBox("页面刷新间隔")
        refresh_layout = QHBoxLayout()
        refresh_layout.addWidget(QLabel("数据页面刷新间隔:"))
        self.refresh_spin = QSpinBox()
        self.refresh_spin.setRange(1, 60)
        self.refresh_spin.setSingleStep(1)
        self.refresh_spin.setSuffix(" 秒")
        default_interval = self._gui_config.get("refresh_interval", 5)
        try:
            self.refresh_spin.setValue(max(1, min(60, int(default_interval))))
        except (TypeError, ValueError, OverflowError):
            self.refresh_spin.setValue(5)
        self.refresh_spin.valueChanged.connect(self._on_refresh_interval_changed)
        refresh_layout.addWidget(self.refresh_spin)
        refresh_layout.addStretch()
        refresh_box.setLayout(refresh_layout)
        body.addWidget(refresh_box)

        # ---- 主题 ----
        theme_box = QGroupBox("界面主题")
        theme_layout = QHBoxLayout()
        theme_layout.addWidget(QLabel("当前模式:"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["dark", "light"])
        self.theme_combo.currentTextChanged.connect(self._on_theme_changed)
        theme_layout.addWidget(self.theme_combo)
        theme_layout.addStretch()
        theme_box.setLayout(theme_layout)
        body.addWidget(theme_box)

        # ---- 抓拍保存路径 ----
        snap_box = QGroupBox("抓拍保存路径")
        snap_layout = QHBoxLayout()
        snap_layout.addWidget(QLabel("保存到:"))
        self.snap_path_edit = QLineEdit()
        self.snap_path_edit.setPlaceholderText("如 ~/Pictures/snapshots")
        self.snap_path_edit.setText(str(self._config_data.get("snapshot_path", "~/Pictures/snapshots")))
        snap_layout.addWidget(self.snap_path_edit, 1)
        snap_browse = QPushButton("浏览...")
        snap_browse.clicked.connect(self._browse_snap_path)
        snap_layout.addWidget(snap_browse)
        snap_box.setLayout(snap_layout)
        body.addWidget(snap_box)

        body.addStretch()
        layout.addLayout(body, 1)

    def _refresh_model_ui(self):
        """根据当前 _resolved_model_path 刷新路径显示和按钮状态"""
        self.resolved_path_label.setText(
            self._resolved_model_path if self._resolved_model_path else "(未设置)"
        )
        has_path = bool(self._resolved_model_path)
        self.load_btn.setEnabled(has_path)

    # ================================================================
    # 模型路径操作
    # ================================================================
    def _browse_model(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 ONNX 模型", os.path.expanduser("~"),
            "ONNX 模型 (*.onnx);;所有文件 (*)"
        )
        if not path:
            return
        # 写入编辑框（存为 ~/... 格式方便可读）
        home = os.path.expanduser("~")
        if path.startswith(home):
            display_path = "~" + path[len(home):]
        else:
            display_path = path
        self.model_path_edit.setText(display_path)

    def _save_model_path(self):
        """保存 model_path 到 ~/.smartarm/config.yml"""
        new_path = self.model_path_edit.text().strip()
        if not new_path:
            self.model_status.setText("路径为空，未保存")
            self.model_status.setStyleSheet("color: #f38ba8;")
            return
        # 写入 config
        if not os.path.isabs(os.path.expanduser(new_path)):
            # 后端与 GUI 工作目录不同，写入可由两边解析的路径。
            new_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", new_path))
        self._config_data["model_path"] = new_path
        try:
            self._save_config()
            self.model_status.setText(f"已保存: {new_path}")
            self.model_status.setStyleSheet("color: #a6e3a1;")
        except Exception as e:
            self.model_status.setText(f"保存失败: {e}")
            self.model_status.setStyleSheet("color: #f38ba8;")
            return
        # 重新解析
        self._resolve_model_path()
        self._refresh_model_ui()

    # ================================================================
    # 模型加载
    # ================================================================
    def _load_model(self):
        if not self._resolved_model_path:
            self.model_status.setText("请先设置并保存模型路径")
            self.model_status.setStyleSheet("color: #f38ba8;")
            return
        if not os.path.exists(self._resolved_model_path):
            msg = f"模型文件不存在:\n{self._resolved_model_path}"
            self.model_status.setText("文件不存在")
            self.model_status.setStyleSheet("color: #f38ba8;")
            from PyQt5.QtWidgets import QMessageBox
            QMessageBox.warning(self, "模型加载失败", msg)
            return
        try:
            sdk_load_model(self._resolved_model_path)
            from interfaces.YOLO.labels import try_load_labels_from_model_dir
            try_load_labels_from_model_dir(self._resolved_model_path)
            self._model_loaded = True
            self.model_status.setText(f"● 已加载 ({os.path.basename(self._resolved_model_path)})")
            self.model_status.setStyleSheet("color: #a6e3a1; font-weight: 600;")
            self._apply_detector()
        except Exception as e:
            self._model_loaded = False
            self.model_status.setText(f"加载失败: {e}")
            self.model_status.setStyleSheet("color: #f38ba8;")
            from PyQt5.QtWidgets import QMessageBox
            QMessageBox.warning(self, "模型加载失败", f"ONNX 模型加载出错:\n{e}")

    def _apply_detector(self):
        det_type = self.detector_combo.currentText()
        model_path = self._resolved_model_path if det_type == "yolo" else ""
        self.detector_change_requested.emit(det_type, model_path)

    def _on_detector_type_changed(self, _type: str):
        self._gui_config["detector_type"] = _type
        self._save_gui_config()
        self._apply_detector()

    def _on_refresh_interval_changed(self, seconds: int):
        """刷新间隔变更 → 保存到 gui_config.yml + 通知主窗口"""
        self._gui_config["refresh_interval"] = seconds
        self._save_gui_config()
        self.refresh_interval_changed.emit(seconds)

    def _on_theme_changed(self, mode: str):
        from style.theme_manager import ThemeManager
        ThemeManager.apply(mode)

    def set_theme_mode(self, mode: str):
        self.theme_combo.blockSignals(True)
        self.theme_combo.setCurrentText(mode)
        self.theme_combo.blockSignals(False)

    def _browse_snap_path(self):
        path = QFileDialog.getExistingDirectory(self, "选择抓拍保存目录", os.path.expanduser("~"))
        if not path:
            return
        home = os.path.expanduser("~")
        display = "~" + path[len(home):] if path.startswith(home) else path
        self.snap_path_edit.setText(display)
        self._config_data["snapshot_path"] = display
        self._save_config()

    def get_snapshot_path(self) -> str:
        """返回解析后的抓拍保存绝对路径"""
        raw = self._config_data.get("snapshot_path", "~/Pictures/snapshots")
        return os.path.expanduser(raw)

    def _on_model_auto_loaded(self, resolved_path: str):
        """主窗口启动时自动加载模型后，同步设置页 UI"""
        self._resolved_model_path = resolved_path
        self._model_loaded = True
        self._refresh_model_ui()
        self.model_status.setText(f"● 启动时自动加载 ({os.path.basename(resolved_path)})")
        self.model_status.setStyleSheet("color: #a6e3a1; font-weight: 600;")
        # 切换检测器类型为 yolo
        idx = self.detector_combo.findText("yolo")
        if idx >= 0:
            self.detector_combo.blockSignals(True)
            self.detector_combo.setCurrentIndex(idx)
            self.detector_combo.blockSignals(False)
