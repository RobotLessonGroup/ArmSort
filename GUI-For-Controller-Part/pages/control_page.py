"""
动作控制页 - 调用 ActionController + send_quick_command
"""
import time
from datetime import datetime
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QTextEdit, QGroupBox, QGridLayout, QListWidget, QListWidgetItem,
    QButtonGroup, QRadioButton
)
from PyQt5.QtCore import Qt, QTimer

# 调用 SDK 接口
from interfaces.Communication.action_controller import (
    ActionController, send_quick_command
)
from widgets.action_button import ActionButton


class ControlPage(QWidget):
    """动作控制：长连接 / 一次性下发动作指令"""

    PRESET_ACTIONS = ["init", "bow", "reset"]
    NUM_ACTIONS = [str(i) for i in range(9)]  # 0-8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.action_controller: ActionController = None
        self._build_ui()
        self._init_action_controller()

    def _init_action_controller(self):
        """长连接 ActionController"""
        try:
            self.action_controller = ActionController()
        except Exception as e:
            print(f"[ControlPage] ActionController 初始化失败: {e}")
            self.action_controller = None

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 标题
        title = QLabel("动作控制")
        title.setObjectName("PageHeader")
        desc = QLabel("向下位机械臂发送动作指令（通过 /planning_command 话题）")
        desc.setObjectName("PageDesc")
        layout.addWidget(title)
        layout.addWidget(desc)

        # ---- 主体两栏 ----
        body = QHBoxLayout()
        body.setContentsMargins(24, 8, 24, 8)
        body.setSpacing(16)

        # 左侧：动作面板
        left = QVBoxLayout()

        # 目标机械臂
        arm_box = QGroupBox("目标机械臂")
        arm_layout = QHBoxLayout()
        self.arm_combo = QLineEdit()
        self.arm_combo.setPlaceholderText("如 Arm_A")
        self.arm_combo.setText("Arm_A")
        arm_layout.addWidget(QLabel("名称:"))
        arm_layout.addWidget(self.arm_combo)
        arm_box.setLayout(arm_layout)
        left.addWidget(arm_box)

        # 模式选择
        mode_box = QGroupBox("发送模式")
        mode_layout = QHBoxLayout()
        self.mode_group = QButtonGroup(self)
        self.radio_long = QRadioButton("长连接 (ActionController.send_command)")
        self.radio_long.setChecked(True)
        self.radio_once = QRadioButton("一次性 (send_quick_command)")
        self.mode_group.addButton(self.radio_long, 0)
        self.mode_group.addButton(self.radio_once, 1)
        mode_layout.addWidget(self.radio_long)
        mode_layout.addWidget(self.radio_once)
        mode_box.setLayout(mode_layout)
        left.addWidget(mode_box)

        # 预设动作
        preset_box = QGroupBox("预设动作")
        preset_layout = QHBoxLayout()
        for act in self.PRESET_ACTIONS:
            btn = ActionButton(act, act.upper())
            btn.clicked.connect(lambda _, c=act: self._send(c))
            preset_layout.addWidget(btn)
        preset_box.setLayout(preset_layout)
        left.addWidget(preset_box)

        # 数字动作 0-8
        num_box = QGroupBox("数字动作 (0 ~ 8)")
        num_layout = QGridLayout()
        num_layout.setSpacing(8)
        for i, act in enumerate(self.NUM_ACTIONS):
            btn = ActionButton(act)
            btn.clicked.connect(lambda _, c=act: self._send(c))
            num_layout.addWidget(btn, i // 5, i % 5)
        num_box.setLayout(num_layout)
        left.addWidget(num_box)

        # 自定义指令
        custom_box = QGroupBox("自定义指令")
        custom_layout = QHBoxLayout()
        self.custom_edit = QLineEdit()
        self.custom_edit.setPlaceholderText("输入自定义动作代号")
        self.custom_edit.returnPressed.connect(self._send_custom)
        self.send_btn = QPushButton("发送")
        self.send_btn.setObjectName("PrimaryBtn")
        self.send_btn.clicked.connect(self._send_custom)
        custom_layout.addWidget(self.custom_edit)
        custom_layout.addWidget(self.send_btn)
        custom_box.setLayout(custom_layout)
        left.addWidget(custom_box)

        # 批量下发
        batch_box = QGroupBox("批量下发（多选机械臂）")
        batch_layout = QHBoxLayout()
        self.batch_list = QListWidget()
        self.batch_list.setMaximumHeight(80)
        self.batch_list.setSelectionMode(QListWidget.MultiSelection)
        for name in ["Arm_A", "Arm_B", "Arm_C"]:
            self.batch_list.addItem(QListWidgetItem(name))
        self.batch_cmd = QLineEdit()
        self.batch_cmd.setPlaceholderText("动作代号，如 init")
        self.batch_cmd.setMaximumWidth(140)
        self.batch_btn = QPushButton("批量发送")
        self.batch_btn.setObjectName("PrimaryBtn")
        self.batch_btn.clicked.connect(self._send_batch)
        batch_layout.addWidget(self.batch_list, 1)
        batch_layout.addWidget(self.batch_cmd)
        batch_layout.addWidget(self.batch_btn)
        batch_box.setLayout(batch_layout)
        left.addWidget(batch_box)

        left.addStretch()
        body.addLayout(left, 3)

        # 右侧：日志
        right = QVBoxLayout()
        log_label = QLabel("指令历史")
        log_label.setStyleSheet("color: #00d9ff; font-weight: 600; padding: 0 4px;")
        right.addWidget(log_label)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        right.addWidget(self.log_view, 1)
        log_btn_bar = QHBoxLayout()
        clear_btn = QPushButton("清空日志")
        clear_btn.clicked.connect(lambda: self.log_view.clear())
        log_btn_bar.addStretch()
        log_btn_bar.addWidget(clear_btn)
        right.addLayout(log_btn_bar)
        body.addLayout(right, 2)

        layout.addLayout(body, 1)

    def _log(self, msg: str):
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_view.append(f"[{ts}] {msg}")

    def _send(self, command: str):
        """根据模式发送单条指令"""
        arm = self.arm_combo.text().strip() or None
        use_long = self.radio_long.isChecked()
        if use_long and self.action_controller:
            try:
                self.action_controller.send_command(command=command, robot_name=arm)
                self._log(f"[长连接] -> {arm or 'default'}: {command}")
            except Exception as e:
                self._log(f"[错误] 长连接发送失败: {e}")
        else:
            try:
                send_quick_command(command=command, robot_name=arm)
                self._log(f"[一次性] -> {arm or 'default'}: {command}")
            except Exception as e:
                self._log(f"[错误] 一次性发送失败: {e}")

    def _send_custom(self):
        cmd = self.custom_edit.text().strip()
        if not cmd:
            return
        self._send(cmd)
        self.custom_edit.clear()

    def _send_batch(self):
        cmd = self.batch_cmd.text().strip()
        if not cmd:
            self._log("[警告] 批量下发未指定动作")
            return
        selected = [item.text() for item in self.batch_list.selectedItems()]
        if not selected:
            self._log("[警告] 批量下发未选中机械臂")
            return
        for arm in selected:
            try:
                if self.action_controller:
                    self.action_controller.send_command(command=cmd, robot_name=arm)
                else:
                    send_quick_command(command=cmd, robot_name=arm)
                self._log(f"[批量] -> {arm}: {cmd}")
            except Exception as e:
                self._log(f"[错误] {arm} 发送失败: {e}")

    def set_arm_list(self, arm_list: list):
        """用主窗口探测到的机械臂刷新批量列表"""
        if not arm_list:
            return
        # 保留当前选择
        current_first = self.arm_combo.text().strip()
        if not current_first:
            self.arm_combo.setText(arm_list[0])
        # 刷新批量列表
        self.batch_list.clear()
        for name in arm_list:
            self.batch_list.addItem(QListWidgetItem(name))

    def close(self):
        if self.action_controller:
            try:
                self.action_controller.destroy()
            except Exception:
                pass
