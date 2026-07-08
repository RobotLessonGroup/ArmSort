"""
未配置设备引导 → 分配任务弹窗

当注册中心通过 /gui_registration_guide 推送未配置设备时弹出。
参考 MainPart planning_register_node.py 的引导机制。
"""
import os
import yaml
import json
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGroupBox, QFormLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QWidget
)
from PyQt5.QtCore import Qt

TASK_YAML_PATH = os.path.expanduser("~/.smartarm/arm_tasks.yml")


class TaskAssignDialog(QDialog):
    """新设备发现 → 查看信息 + 可选分配初始任务"""

    def __init__(self, device_info: dict, parent=None):
        super().__init__(parent)
        self._device = device_info
        self._arm_name = device_info.get("name", device_info.get("serial_no", "unknown"))
        self._build_ui()
        self._populate_info()

    def _build_ui(self):
        self.setWindowTitle(f"发现未配置设备 — {self._arm_name}")
        self.setMinimumSize(500, 440)

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(24, 20, 24, 20)

        # 提示
        hint = QLabel(
            "⚠ 注册中心检测到一台未在 arm_tasks.yml 中配置的机械臂。\n"
            "请确认设备信息，并可为其分配初始任务。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(
            "color: #fab387; font-size: 13px; padding: 8px; "
            "background: #1e1e2e; border-radius: 6px;"
        )
        layout.addWidget(hint)

        # ---- 设备信息 ----
        info_group = QGroupBox("设备信息")
        self.info_form = QFormLayout(info_group)
        self.info_form.setSpacing(8)
        layout.addWidget(info_group)

        # ---- 操作按钮 ----
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(12)

        self.assign_btn = QPushButton("📋 分配任务")
        self.assign_btn.setObjectName("PrimaryBtn")
        self.assign_btn.setMinimumHeight(40)
        self.assign_btn.clicked.connect(self._on_assign)
        btn_layout.addWidget(self.assign_btn)

        self.ignore_btn = QPushButton("忽略")
        self.ignore_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self.ignore_btn)

        layout.addLayout(btn_layout)

    def _populate_info(self):
        fields = [
            ("名称", "name"),
            ("序列号", "serial_no"),
            ("生产日期", "production_date"),
            ("型号", "types_of_robotic_arms"),
            ("IP", "ip"),
            ("端口", "port"),
        ]
        for label, key in fields:
            value = self._device.get(key, "-")
            if value is None:
                value = "-"
            self.info_form.addRow(f"{label}:", QLabel(str(value)))

    def _on_assign(self):
        """
        注册机械臂：将设备配置 + 空任务列表写入 arm_tasks.yml。
        参考 MainPart planning_register_node.py 的 _load_configured_arms 格式。
        """
        sn = self._device.get("serial_no", "")
        name = self._arm_name

        if not name or not sn:
            QMessageBox.warning(self, "错误", "设备名称或序列号为空，无法注册。")
            return

        # 读取现有 YAML
        existing = {}
        if os.path.exists(TASK_YAML_PATH):
            try:
                with open(TASK_YAML_PATH, "r", encoding="utf-8") as f:
                    existing = yaml.safe_load(f) or {}
            except Exception:
                existing = {}
        if not isinstance(existing, dict):
            existing = {}

        # 设备配置条目（供 planning_register_node 递归提取）
        arm_config_key = f"_config_{name}"
        existing[arm_config_key] = {
            "serial_no": sn,
            "name": name,
            "production_date": self._device.get("production_date"),
            "types_of_robotic_arms": self._device.get("types_of_robotic_arms"),
            "ip": self._device.get("ip"),
            "port": self._device.get("port"),
        }

        # 任务列表（可为空，后续在任务调度页编辑）
        if name not in existing:
            existing[name] = []

        # 写回
        os.makedirs(os.path.dirname(TASK_YAML_PATH), exist_ok=True)
        try:
            with open(TASK_YAML_PATH, "w", encoding="utf-8") as f:
                yaml.safe_dump(existing, f, default_flow_style=False,
                               allow_unicode=True, sort_keys=False)
        except Exception as e:
            QMessageBox.critical(self, "错误", f"写入任务文件失败:\n{e}")
            return

        QMessageBox.information(
            self, "注册成功",
            f"已将 {name} (SN: {sn}) 注册到 arm_tasks.yml。\n"
            "任务列表已创建（当前为空），请在「任务调度」页编辑具体任务。"
        )
        self.accept()
