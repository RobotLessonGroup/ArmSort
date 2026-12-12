"""
设备注册页
- 调用 SystemRegister.Register.get_lshw_serial 自动获取序列号
- 调用 SystemRegister.Register.create_arm_config 生成并保存配置
- 参考 demo1.py 的 ArmRegisterWindow
"""
import re

from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QComboBox,
    QPushButton, QFormLayout, QDateEdit, QMessageBox, QGroupBox
)
from PyQt5.QtCore import Qt, QDate, pyqtSignal


class RegisterPage(QWidget):
    """设备注册：生成机械臂配置文件"""

    arm_registered = pyqtSignal(str)  # 注册成功后发出 (arm_name)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()
        self.auto_detect_serial()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        title = QLabel("设备注册")
        title.setObjectName("PageHeader")
        desc = QLabel("调用 get_lshw_serial 获取序列号 · 调用 create_arm_config 生成 arm_info.yml 配置")
        desc.setObjectName("PageDesc")
        layout.addWidget(title)
        layout.addWidget(desc)

        body = QVBoxLayout()
        body.setContentsMargins(24, 8, 24, 8)
        body.setSpacing(12)

        reg_box = QGroupBox("注册信息")
        form = QFormLayout()
        form.setSpacing(10)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("例如: Arm_A")
        form.addRow("机械臂名称 (Name):", self.name_input)

        self.type_combo = QComboBox()
        self.type_combo.addItems(["6-DOF-Arm", "Magnetic-suction-cup"])
        form.addRow("机械臂类型 (Type):", self.type_combo)

        self.serial_input = QLineEdit()
        self.refresh_serial_btn = QPushButton("重新获取")
        self.refresh_serial_btn.clicked.connect(self.auto_detect_serial)
        serial_layout = QHBoxLayout()
        serial_layout.addWidget(self.serial_input)
        serial_layout.addWidget(self.refresh_serial_btn)
        form.addRow("系统序列号 (Serial):", serial_layout)

        self.date_input = QDateEdit(QDate.currentDate())
        self.date_input.setCalendarPopup(True)
        self.date_input.setDisplayFormat("yyyy-MM-dd")
        form.addRow("生产日期 (Date):", self.date_input)

        reg_box.setLayout(form)
        body.addWidget(reg_box)

        # 注册按钮
        self.register_btn = QPushButton("写入配置并注册")
        self.register_btn.setObjectName("PrimaryBtn")
        self.register_btn.setMinimumHeight(40)
        self.register_btn.clicked.connect(self.handle_register)
        body.addWidget(self.register_btn)

        # 结果展示
        self.result_label = QLabel("尚未注册")
        self.result_label.setObjectName("MetricKey")
        self.result_label.setWordWrap(True)
        body.addWidget(self.result_label)

        body.addStretch()
        layout.addLayout(body, 1)

    def auto_detect_serial(self):
        """调用 get_lshw_serial 自动读取序列号"""
        try:
            from SystemRegister.Register import get_lshw_serial
        except Exception as e:
            self.serial_input.setPlaceholderText(f"无法导入 Register 模块: {e}")
            return
        self.serial_input.setEnabled(False)
        self.serial_input.setPlaceholderText("正在读取硬件序列号...")
        try:
            serial = get_lshw_serial()
            if serial:
                self.serial_input.setText(serial)
            else:
                self.serial_input.clear()
                self.serial_input.setPlaceholderText("读取失败，请手动输入")
        except Exception as e:
            self.serial_input.clear()
            self.serial_input.setPlaceholderText(f"读取异常: {e}")
        finally:
            self.serial_input.setEnabled(True)

    def handle_register(self):
        """调用 create_arm_config 生成配置"""
        name = self.name_input.text().strip()
        arm_type = self.type_combo.currentText()
        serial = self.serial_input.text().strip() or None
        date_str = self.date_input.date().toString("yyyy-MM-dd")

        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) or name == "arm_default":
            QMessageBox.warning(self, "名称无效", "请以英文字母开头，仅使用字母、数字和下划线。arm_default 为任务模板保留。")
            return

        try:
            from SystemRegister.Register import create_arm_config
        except Exception as e:
            QMessageBox.critical(self, "错误", f"无法导入 Register 模块: {e}")
            return

        try:
            saved_path = create_arm_config(
                name=name, arm_type=arm_type,
                serial_no=serial, production_date=date_str
            )
            self.result_label.setText(f"✓ 注册成功！配置路径：{saved_path}")
            self.arm_registered.emit(name)
            QMessageBox.information(
                self, "注册成功",
                f"配置文件已生成：\n\n{saved_path}\n\n机械臂 [{name}] 可在控制页使用。"
            )
        except Exception as e:
            QMessageBox.critical(self, "写入失败", f"无法生成配置文件：\n{str(e)}")
