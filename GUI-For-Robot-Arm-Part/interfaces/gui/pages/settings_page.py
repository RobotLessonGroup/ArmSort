"""
系统设置页
- 主题模式切换（日间/夜间）
- SDK 接口清单（列出 Robot 部分所有已接入接口）
- 危险操作（退出应用）
"""
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QGroupBox, QTextEdit, QMessageBox
)
from PyQt5.QtCore import Qt, pyqtSignal

from ..style.theme_manager import ThemeManager


class SettingsPage(QWidget):
    """系统设置：主题、SDK 接口清单、危险操作"""

    shutdown_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        title = QLabel("系统设置")
        title.setObjectName("PageHeader")
        desc = QLabel("界面主题 · SDK 接口清单 · 资源管理")
        desc.setObjectName("PageDesc")
        layout.addWidget(title)
        layout.addWidget(desc)

        body = QVBoxLayout()
        body.setContentsMargins(24, 8, 24, 8)
        body.setSpacing(12)

        # ---- 主题模式 ----
        theme_box = QGroupBox("界面主题（日间/夜间切换）")
        theme_layout = QHBoxLayout()
        theme_layout.addWidget(QLabel("当前模式:"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["dark", "light"])
        self.theme_combo.currentTextChanged.connect(self._on_theme_changed)
        theme_layout.addWidget(self.theme_combo)
        theme_layout.addStretch()
        theme_box.setLayout(theme_layout)
        body.addWidget(theme_box)

        # ---- SDK 接口清单 ----
        sdk_box = QGroupBox("SDK 接口清单（Robot 部分已全部接入 GUI）")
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
        warn.setObjectName("WarnLabel")
        danger_layout.addWidget(warn)
        danger_layout.addStretch()
        self.exit_btn = QPushButton("退出应用")
        self.exit_btn.setObjectName("DangerBtn")
        self.exit_btn.clicked.connect(self._request_exit)
        danger_layout.addWidget(self.exit_btn)
        danger_box.setLayout(danger_layout)
        body.addWidget(danger_box)

        layout.addLayout(body, 1)

    def _on_theme_changed(self, mode: str):
        ThemeManager.apply(mode)

    def set_theme_mode(self, mode: str):
        """主窗口同步当前主题到下拉框"""
        self.theme_combo.blockSignals(True)
        self.theme_combo.setCurrentText(mode)
        self.theme_combo.blockSignals(False)

    def _request_exit(self):
        self.shutdown_requested.emit()

    def _build_sdk_doc(self) -> str:
        return """\
================================================================
  Robot 部分接口清单 - 已被 GUI 全部接入
================================================================

[ SystemConfig/arm_info.py ]
  - get_arm_info                          [设备总览页: 读取本机配置]
  - get_raw_yaml_config                   [内部: 原始 YAML 加载]
  - flatten_list                          [内部: 列表字典扁平化]

[ SystemRegister/Register.py ]
  - get_lshw_serial                       [设备注册页: 自动获取序列号]
  - create_arm_config                     [设备注册页: 生成配置文件]

[ SystemStatus/status_manager.py ]
  - StatusManager (类)                    [机械臂控制页 / 任务监控页]
      .change_status(arm_id, status)      [发布 /{arm_id}/arm_status_control]
      .get_status(arm_id)                 [调用 /{arm_id}/get_arm_status 服务]
      .get_valid_statuses(include_hidden) [获取合法状态列表]
      .get_valid_codes(include_hidden)    [获取合法状态代号列表]
      .status_mapping                     [1=ONLINE 2=OFFLINE 3=MAINTENANCE 4=RECOVERY]
  - change_arm_status(node, arm_id, ...)  [函数式: 状态控制]
  - get_arm_status(node, arm_id, ...)     [函数式: 状态查询]

[ ROS 2 话题 / 服务 ]
  - /{arm_id}/arm_status                  [订阅: 状态反馈]
  - /{arm_id}/arm_status_control          [发布: 状态控制指令]
  - /{arm_id}/get_arm_status              [服务: 主动查询状态 (std_srvs/Trigger)]

[ GUI 层模拟 (非后端接口) ]
  - TaskSimulator                         [当前任务与执行进度模拟]
  - state.py 故障标记                     [后端无 FAULT 状态码, 故障仅 GUI 层模拟]
================================================================
"""
