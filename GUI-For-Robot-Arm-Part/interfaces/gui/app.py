"""
GUI 应用入口 (Robot Arm Part)
- 安装 ROS 2 兼容桩（无真实 rclpy 时自动启用，含模拟数据）
- 启动 PyQt5 主窗口
"""
import sys
import os
import importlib.util

# 项目根目录（app.py 位于 interfaces/gui/，根目录是上两级）
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_INTERFACES_DIR = os.path.dirname(_THIS_DIR)        # interfaces/
_PROJECT_ROOT = os.path.dirname(_INTERFACES_DIR)    # 项目根

# 1. 将项目根加入 sys.path（使 interfaces 包可导入）
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)
# 2. 将 interfaces/ 加入 sys.path（使 SystemConfig/SystemStatus/SystemRegister 顶层可导入，与现有 demo 一致）
if _INTERFACES_DIR not in sys.path:
    sys.path.insert(0, _INTERFACES_DIR)

# 3. 在 import interfaces 之前安装 rclpy 桩（直接文件加载，避免触发包 init 链）
_stub_path = os.path.join(_INTERFACES_DIR, "_ros_stub.py")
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
    app.setApplicationName("GUI-For-Robot-Arm-Part")

    def excepthook(exc_type, exc_value, tb):
        import traceback
        traceback.print_exception(exc_type, exc_value, tb)
    sys.excepthook = excepthook

    window = MainWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
