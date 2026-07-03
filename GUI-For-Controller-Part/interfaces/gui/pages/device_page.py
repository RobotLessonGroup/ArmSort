"""
设备管理页 - 调用 register_controller 三个函数
- get_registered_arms
- get_machine_details
- is_machine_online
"""
import json
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox, QDialog,
    QTextEdit
)
from PyQt5.QtCore import Qt, pyqtSignal

# 调用 SDK 接口
from ...Communication.register_controller import (
    get_registered_arms, get_machine_details, is_machine_online
)


class DevicePage(QWidget):
    """设备管理：列出已注册机械臂、查看详情、设置当前机械臂"""

    arm_selected = pyqtSignal(str)  # 当用户选择某台机械臂时发出

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 标题
        layout.addWidget(self._make_label("设备管理", "page_header"))
        layout.addWidget(self._make_label(
            "已注册机械臂列表 · 来自注册中心服务 /get_registered_arms", "page_desc"))

        # 工具栏
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(24, 8, 24, 8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索 名称 / SN / IP")
        self.search_edit.setMaximumWidth(280)
        self.search_edit.textChanged.connect(self._on_search)
        self.refresh_btn = QPushButton("刷新列表")
        self.refresh_btn.setObjectName("PrimaryBtn")
        self.refresh_btn.clicked.connect(self.refresh)
        toolbar.addWidget(self.search_edit)
        toolbar.addStretch()
        toolbar.addWidget(self.refresh_btn)
        layout.addLayout(toolbar)

        # 表格
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["序列号 (SN)", "名称", "IP", "端口", "型号", "在线状态", "操作"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.table, 1)

        # 空态提示
        self.empty_label = QLabel("未发现任何已注册机械臂\n请检查 ROS 2 注册中心服务是否启动")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setStyleSheet("color: #6c7086; font-size: 14px; padding: 40px;")
        self.empty_label.setVisible(False)
        layout.addWidget(self.empty_label)

    def _make_label(self, text: str, role: str) -> QLabel:
        lbl = QLabel(text)
        if role == "page_header":
            lbl.setObjectName("PageHeader")
        else:
            lbl.setObjectName("PageDesc")
        return lbl

    def refresh(self):
        """刷新列表 - 调用 get_registered_arms"""
        try:
            self.arms_data = get_registered_arms(timeout_sec=2.0)
        except Exception as e:
            QMessageBox.critical(self, "错误", f"无法连接注册中心: {e}")
            self.arms_data = {}

        # 填充表格
        self.table.setRowCount(0)
        for sn, info in self.arms_data.items():
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(sn))
            self.table.setItem(row, 1, QTableWidgetItem(info.get("name", "-")))
            self.table.setItem(row, 2, QTableWidgetItem(info.get("ip", "-")))
            self.table.setItem(row, 3, QTableWidgetItem(str(info.get("port", "-"))))
            self.table.setItem(row, 4, QTableWidgetItem(info.get("model", "-")))

            # 在线状态 - 调用 is_machine_online
            online = is_machine_online(sn)
            status_item = QTableWidgetItem("● 在线" if online else "○ 离线")
            status_item.setForeground(Qt.green if online else Qt.gray)
            self.table.setItem(row, 5, status_item)

            # 操作按钮
            btn_widget = QWidget()
            btn_layout = QHBoxLayout(btn_widget)
            btn_layout.setContentsMargins(4, 2, 4, 2)
            btn_detail = QPushButton("详情")
            btn_detail.clicked.connect(lambda _, s=sn: self._show_detail(s))
            btn_select = QPushButton("选中")
            btn_select.setObjectName("PrimaryBtn")
            btn_select.clicked.connect(lambda _, s=sn: self._select_arm(s))
            btn_layout.addWidget(btn_detail)
            btn_layout.addWidget(btn_select)
            btn_layout.addStretch()
            self.table.setCellWidget(row, 6, btn_widget)

        # 空态
        self.empty_label.setVisible(len(self.arms_data) == 0)
        self.table.setVisible(len(self.arms_data) > 0)

    def _show_detail(self, sn: str):
        """详情弹窗 - 调用 get_machine_details"""
        details = get_machine_details(sn)
        if not details:
            QMessageBox.warning(self, "提示", f"未找到 {sn} 的详情")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"机械臂详情 - {sn}")
        dialog.resize(480, 360)
        v = QVBoxLayout(dialog)
        text = QTextEdit()
        text.setReadOnly(True)
        text.setPlainText(json.dumps(details, indent=2, ensure_ascii=False))
        v.addWidget(text)
        btn = QPushButton("关闭")
        btn.clicked.connect(dialog.accept)
        v.addWidget(btn)
        dialog.exec_()

    def _select_arm(self, sn: str):
        """选择机械臂，通知主窗口切换"""
        self.arm_selected.emit(sn)

    def _on_search(self, text: str):
        """搜索过滤"""
        text = text.lower()
        for row in range(self.table.rowCount()):
            visible = False
            for col in range(5):
                item = self.table.item(row, col)
                if item and text in item.text().lower():
                    visible = True
                    break
            self.table.setRowHidden(row, not visible)

    def get_arm_list(self) -> list:
        """返回当前已知机械臂名称列表（供其他页/顶栏使用）"""
        return [info.get("name", sn) for sn, info in self.arms_data.items()]
