"""
GUI 应用入口 (Robot Arm Part)
- 优先使用真实 ROS 2 与 MainPart arm_driver 通信
- 无真实 rclpy 时自动启用兼容桩（含模拟数据）
- 启动 PyQt5 主窗口
"""
import sys
import os

# 项目根目录（app.py 位于根目录）
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_INTERFACES_DIR = os.path.join(_THIS_DIR, "interfaces")
_PROJECT_ROOT = _THIS_DIR

# 1. 将项目根加入 sys.path（使 interfaces 包可导入）
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)
# 2. 将 interfaces/ 加入 sys.path（使 SystemConfig/SystemStatus/SystemRegister 顶层可导入）
if _INTERFACES_DIR not in sys.path:
    sys.path.insert(0, _INTERFACES_DIR)

# 3. 仅在真实 rclpy 未加载时才安装兼容桩
if "rclpy" not in sys.modules:
    import importlib.util
    _stub_path = os.path.join(_INTERFACES_DIR, "_ros_stub.py")
    spec = importlib.util.spec_from_file_location("interfaces_ros_stub", _stub_path)
    _stub_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(_stub_mod)
    _stub_mod.install_ros_stub()

from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt
from main_window import MainWindow


def main():
    """启动 GUI"""
    # AA_EnableHighDpiScaling 在 PyQt5 ≥ 5.15 / Qt ≥ 5.14 中已移除，做兼容处理
    for attr in ('AA_EnableHighDpiScaling', 'AA_UseHighDpiPixmaps'):
        if hasattr(Qt, attr):
            QApplication.setAttribute(getattr(Qt, attr), True)

    app = QApplication(sys.argv)
    app.setApplicationName("GUI-For-Robot-Arm-Part")

    # 设置全局较大字体，跟随窗口缩放
    from PyQt5.QtGui import QFont
    base_font = QFont("Inter, PingFang SC, Microsoft YaHei UI", 16)
    app.setFont(base_font)

    def excepthook(exc_type, exc_value, tb):
        import traceback
        traceback.print_exception(exc_type, exc_value, tb)
    sys.excepthook = excepthook

    window = MainWindow()
    if window.registration_cancelled:
        return 0
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
