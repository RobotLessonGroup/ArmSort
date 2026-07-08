"""
动作按钮控件
"""
from PyQt5.QtWidgets import QPushButton
from PyQt5.QtCore import Qt


class ActionButton(QPushButton):
    """统一的动作下发按钮（objectName=ActionBtn 套用主题）"""

    def __init__(self, command: str, label: str = None, parent=None):
        super().__init__(label or command, parent)
        self.command = command
        self.setObjectName("ActionBtn")
        self.setCursor(Qt.PointingHandCursor)
