"""
GUI 应用入口
"""
import sys
import os
import importlib.util

# 确保项目根目录在 sys.path 中
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# 在 import interfaces 之前先安装 rclpy 桩（直接文件加载，避免触发包 init）
_stub_path = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "_ros_stub.py"
)
spec = importlib.util.spec_from_file_location("interfaces_ros_stub", _stub_path)
_stub_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(_stub_mod)
_stub_mod.install_ros_stub()

from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt
from .main_window import MainWindow


def main():
    """启动 GUI"""
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationName("GUI-For-Controller-Part")

    def excepthook(exc_type, exc_value, tb):
        import traceback
        traceback.print_exception(exc_type, exc_value, tb)
    sys.excepthook = excepthook

    window = MainWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
