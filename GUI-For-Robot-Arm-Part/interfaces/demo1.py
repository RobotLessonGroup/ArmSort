#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import sys
import os
from PyQt5.QtWidgets import (
    QApplication, QWidget, QLabel, QLineEdit, QComboBox, 
    QPushButton, QVBoxLayout, QHBoxLayout, QFormLayout, 
    QMessageBox, QDateEdit
)
from PyQt5.QtCore import QDate, Qt

# 尝试导入注册接口模块
try:
    import SystemRegister.Register as register
except ImportError:
    register = None


class ArmRegisterWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.init_ui()
        # 启动时自动获取一次序列号
        self.auto_detect_serial()

    def init_ui(self):
        # 1. 创建布局
        main_layout = QVBoxLayout()
        form_layout = QFormLayout()
        
        # 2. 初始化控件
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("例如: Arm_A")
        
        self.type_combo = QComboBox()
        self.type_combo.addItems(["6-DOF-Arm", "Magnetic-suction-cup"])
        
        # 序列号输入框（提供自动检测和手动修改）
        self.serial_input = QLineEdit()
        self.refresh_serial_btn = QPushButton("自动重新获取")
        self.refresh_serial_btn.clicked.connect(self.auto_detect_serial)
        
        serial_layout = QHBoxLayout()
        serial_layout.addWidget(self.serial_input)
        serial_layout.addWidget(self.refresh_serial_btn)
        
        # 日期选择控件（默认当天）
        self.date_input = QDateEdit(QDate.currentDate())
        self.date_input.setCalendarPopup(True)  # 启用日历弹出窗
        self.date_input.setDisplayFormat("yyyy-MM-dd")
        
        # 3. 将控件加入表单
        form_layout.addRow("机械臂名称 (Name):", self.name_input)
        form_layout.addRow("机械臂类型 (Type):", self.type_combo)
        form_layout.addRow("系统序列号 (Serial):", serial_layout)
        form_layout.addRow("生产日期 (Date):", self.date_input)
        
        main_layout.addLayout(form_layout)
        
        # 4. 注册按钮
        self.register_btn = QPushButton("写入配置并注册")
        self.register_btn.setStyleSheet("font-weight: bold; height: 35px;")
        self.register_btn.clicked.connect(self.handle_register)
        main_layout.addWidget(self.register_btn)
        
        # 5. 窗口基础设置
        self.setLayout(main_layout)
        self.setWindowTitle("智能机械臂注册工具")
        self.resize(480, 240)
        
    def auto_detect_serial(self):
        """调用接口尝试自动读取序列号"""
        if register:
            self.serial_input.setPlaceholderText("正在读取硬件序列号...")
            self.serial_input.setEnabled(False)
            QApplication.processEvents()  # 刷新界面显示
            
            serial = register.get_lshw_serial()
            self.serial_input.setEnabled(True)
            
            if serial:
                self.serial_input.setText(serial)
            else:
                self.serial_input.clear()
                self.serial_input.setPlaceholderText("读取失败，请手动输入或使用 sudo 启动")
        else:
            self.serial_input.setPlaceholderText("未检测到 register.py 模块，请手动输入")

    def handle_register(self):
        """处理注册按钮点击事件"""
        name = self.name_input.text().strip()
        arm_type = self.type_combo.currentText()
        serial = self.serial_input.text().strip()
        date_str = self.date_input.date().toString("yyyy-MM-dd")
        
        # 数据合法性校验
        if not name:
            QMessageBox.warning(self, "提示", "请输入机械臂名称！")
            return
            
        if not serial:
            reply = QMessageBox.question(
                self, 
                "确认", 
                "序列号为空，是否自动使用默认序列号（UNKNOWN_SERIAL）？",
                QMessageBox.Yes | QMessageBox.No, 
                QMessageBox.No
            )
            if reply == QMessageBox.No:
                return
            serial = None # 传入 None，让底层的接口 fallback 到默认值
            
        if not register:
            QMessageBox.critical(self, "错误", "未检测到同目录下的 register.py 模块。")
            return
            
        # 调用底层接口进行配置生成
        try:
            saved_path = register.create_arm_config(
                name=name,
                arm_type=arm_type,
                serial_no=serial,
                production_date=date_str
            )
            QMessageBox.information(
                self, 
                "注册成功", 
                f"配置文件已生成并保存在以下路径：\n\n{saved_path}"
            )
        except Exception as e:
            QMessageBox.critical(self, "写入失败", f"无法生成配置文件，错误原因：\n{str(e)}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = ArmRegisterWindow()
    window.show()
    sys.exit(app.exec_())