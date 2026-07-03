"""
系统设置页
- 检测器切换（多态演示）
- 模型路径管理
- 运行参数
- 危险操作（关闭所有图像控制器 / 退出）
- 关于（接口清单）
"""
import os
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QGroupBox, QFileDialog, QDoubleSpinBox, QSpinBox, QTextEdit,
    QComboBox, QMessageBox
)
from PyQt5.QtCore import Qt, pyqtSignal

# 调用 SDK 接口
from ...Communication.image_controller import shutdown_all_image_controllers
from ...YOLO.predict_single_image import load_model as sdk_load_model
# 多态
from ..detectors.detector_factory import DetectorFactory


class SettingsPage(QWidget):
    """系统设置：检测器、模型、参数、危险操作、SDK 接口清单"""

    detector_change_requested = pyqtSignal(str, str)  # (type, model_path)
    shutdown_requested = pyqtSignal()  # 请求主窗口退出

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 标题
        title = QLabel("系统设置")
        title.setObjectName("PageHeader")
        desc = QLabel("检测器配置 · 运行参数 · 资源管理")
        desc.setObjectName("PageDesc")
        layout.addWidget(title)
        layout.addWidget(desc)

        # 主体
        body = QVBoxLayout()
        body.setContentsMargins(24, 8, 24, 8)
        body.setSpacing(12)

        # ---- 检测器配置 ----
        det_box = QGroupBox("检测器配置（多态切换）")
        det_layout = QVBoxLayout()

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("检测器类型:"))
        self.detector_combo = QComboBox()
        self.detector_combo.addItems(DetectorFactory.available_types())
        row1.addWidget(self.detector_combo)

        row1.addWidget(QLabel("模型路径:"))
        self.model_path_edit = QLineEdit()
        self.model_path_edit.setPlaceholderText("如 model/best.onnx（Mock 留空）")
        default_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "model", "best.onnx"
        )
        if os.path.exists(default_path):
            self.model_path_edit.setText(default_path)
        row1.addWidget(self.model_path_edit, 1)

        browse_btn = QPushButton("浏览")
        browse_btn.clicked.connect(self._browse_model)
        row1.addWidget(browse_btn)
        det_layout.addLayout(row1)

        row2 = QHBoxLayout()
        self.apply_det_btn = QPushButton("应用切换")
        self.apply_det_btn.setObjectName("PrimaryBtn")
        self.apply_det_btn.clicked.connect(self._apply_detector)
        row2.addWidget(self.apply_det_btn)
        row2.addStretch()
        det_layout.addLayout(row2)
        det_box.setLayout(det_layout)
        body.addWidget(det_box)

        # ---- 主题模式 ----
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

        # ---- 运行参数 ----
        param_box = QGroupBox("默认运行参数")
        param_layout = QHBoxLayout()
        param_layout.addWidget(QLabel("默认置信度:"))
        self.default_conf = QDoubleSpinBox()
        self.default_conf.setRange(0.1, 0.99)
        self.default_conf.setValue(0.35)
        param_layout.addWidget(self.default_conf)
        param_layout.addWidget(QLabel("默认最小面积:"))
        self.default_area = QSpinBox()
        self.default_area.setRange(100, 1000000)
        self.default_area.setValue(1000)
        param_layout.addWidget(self.default_area)
        param_layout.addWidget(QLabel("视频刷新间隔(ms):"))
        self.fps_spin = QSpinBox()
        self.fps_spin.setRange(20, 500)
        self.fps_spin.setValue(100)
        param_layout.addWidget(self.fps_spin)
        param_layout.addStretch()
        param_box.setLayout(param_layout)
        body.addWidget(param_box)

        # ---- SDK 接口清单 ----
        sdk_box = QGroupBox("SDK 接口清单（已全部接入 GUI）")
        sdk_layout = QVBoxLayout()
        self.sdk_list = QTextEdit()
        self.sdk_list.setReadOnly(True)
        self.sdk_list.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        self.sdk_list.setPlainText(self._build_sdk_doc())
        sdk_layout.addWidget(self.sdk_list)
        sdk_box.setLayout(sdk_layout)
        body.addWidget(sdk_box, 1)

        # ---- 危险操作 ----
        danger_box = QGroupBox("危险操作区")
        danger_layout = QHBoxLayout()
        warn = QLabel("以下操作不可恢复，请确认后执行")
        warn.setStyleSheet("color: #f38ba8;")
        danger_layout.addWidget(warn)
        danger_layout.addStretch()
        self.stop_image_btn = QPushButton("停止所有图像控制器")
        self.stop_image_btn.setObjectName("DangerBtn")
        self.stop_image_btn.clicked.connect(self._shutdown_images)
        danger_layout.addWidget(self.stop_image_btn)

        self.exit_btn = QPushButton("退出应用")
        self.exit_btn.setObjectName("DangerBtn")
        self.exit_btn.clicked.connect(self._request_exit)
        danger_layout.addWidget(self.exit_btn)
        danger_box.setLayout(danger_layout)
        body.addWidget(danger_box)

        layout.addLayout(body, 1)

    def _browse_model(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 ONNX 模型", "", "ONNX 模型 (*.onnx);;所有文件 (*)"
        )
        if path:
            self.model_path_edit.setText(path)

    def _apply_detector(self):
        det_type = self.detector_combo.currentText()
        model_path = self.model_path_edit.text().strip()
        self.detector_change_requested.emit(det_type, model_path)

    def _on_theme_changed(self, mode: str):
        """设置页切换主题"""
        from ..style.theme_manager import ThemeManager
        ThemeManager.apply(mode)

    def set_theme_mode(self, mode: str):
        """主窗口同步当前主题到下拉框"""
        self.theme_combo.blockSignals(True)
        self.theme_combo.setCurrentText(mode)
        self.theme_combo.blockSignals(False)

    def _shutdown_images(self):
        ret = QMessageBox.warning(
            self, "确认", "将停止所有后台图像接收线程，是否继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if ret == QMessageBox.Yes:
            try:
                shutdown_all_image_controllers()
                QMessageBox.information(self, "完成", "所有图像控制器已停止")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"停止失败: {e}")

    def _request_exit(self):
        self.shutdown_requested.emit()

    def _build_sdk_doc(self) -> str:
        return """\
================================================================
  interfaces 包 - 已被 GUI 全部接入的接口
================================================================

[ Communication/action_controller.py ]
  - ActionController                    [动作控制页: 长连接模式]
  - send_quick_command                  [动作控制页: 一次性模式]

[ Communication/register_controller.py ]
  - get_registered_arms                 [设备管理页: 列表]
  - get_machine_details                 [设备管理页: 详情弹窗]
  - is_machine_online                   [设备管理页: 在线状态]

[ Communication/image_controller.py ]
  - ImageSubscriberNode                 [由 get_latest_frame 内部实例化]
  - ImageController                     [由 get_latest_frame 内部实例化]
  - get_latest_frame                    [实时监控页 + 视觉检测页]
  - shutdown_all_image_controllers      [系统设置页: 危险操作]

[ Communication/status_controller.py ]
  - GlobalStatusController              [实时监控页: 状态卡片]

[ YOLO/predict_single_image.py ]
  - load_model                          [YOLODetector: 模型加载]
  - predict_single_image1               [YOLODetector: 推理]

[ GUI 多态检测器 ]
  - BaseDetector (abstract)             [detectors/base_detector.py]
  - YOLODetector(BaseDetector)          [detectors/yolo_detector.py]
  - MockDetector(BaseDetector)          [detectors/mock_detector.py]
  - DetectorFactory                     [detectors/detector_factory.py]
  - DetectorFactory.register(name, cls) [扩展点: 注册新检测器]
================================================================
"""
