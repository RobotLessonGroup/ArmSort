"""
GUI 应用入口
"""
import sys
import os


def _fix_cv2_qt_conflict():
    """清除 cv2 注入的错误 QT_QPA_PLATFORM_PLUGIN_PATH"""
    bad = os.path.expanduser("~/.local/lib/python3.10/site-packages/cv2/qt/plugins")
    if os.environ.get("QT_QPA_PLATFORM_PLUGIN_PATH", "").startswith(bad):
        del os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"]


# 模块加载阶段尝试清除一次（此时 cv2 可能尚未被导入）
_fix_cv2_qt_conflict()

import importlib.util

# 确保项目根目录在 sys.path 中
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# 安全措施：如果桩尚未安装（直接运行 app.py 时），在此安装
_stub_path = os.path.join(PROJECT_ROOT, "interfaces", "_ros_stub.py")
if os.path.exists(_stub_path):
    spec = importlib.util.spec_from_file_location("interfaces_ros_stub", _stub_path)
    _stub_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(_stub_mod)
    _stub_mod.install_ros_stub()

from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt, QTimer
from main_window import MainWindow


def main():
    """启动 GUI"""
    # 在 QApplication 创建前再次清除（此时所有 import 已完成，cv2 已加载）
    _fix_cv2_qt_conflict()

    for attr in ('AA_EnableHighDpiScaling', 'AA_UseHighDpiPixmaps'):
        if hasattr(Qt, attr):
            QApplication.setAttribute(getattr(Qt, attr), True)

    app = QApplication(sys.argv)
    app.setApplicationName("GUI-For-Controller-Part")

    def excepthook(exc_type, exc_value, tb):
        import traceback
        traceback.print_exception(exc_type, exc_value, tb)
    sys.excepthook = excepthook

    # 初始化 GUI 注册控制器（后台自动注册 + 心跳 + 引导应答 + 不可用告警）
    gui_reg_ctrl = None
    try:
        from interfaces.Communication.gui_registration_controller import GuiRegistrationController

        def _on_guide_received(device_info: dict):
            """ROS 线程收到引导 → Qt 主线程安全弹出分配任务窗口"""
            from dialogs.task_assign_dialog import TaskAssignDialog
            QTimer.singleShot(0, lambda: TaskAssignDialog(device_info).exec_())

        def _on_arm_unavailable(alert_data: dict):
            """ROS 线程收到不可用告警 → Qt 主线程安全弹出重分配窗口"""
            from dialogs.task_reassign_dialog import TaskReassignDialog
            QTimer.singleShot(0, lambda: TaskReassignDialog(alert_data).exec_())

        gui_reg_ctrl = GuiRegistrationController(
            window_id="main_gui_window",
            on_guide_received=_on_guide_received,
            on_arm_unavailable=_on_arm_unavailable
        )
    except Exception as e:
        print(f"[app] GUI 注册控制器初始化失败（可能无 ROS 2 环境）: {e}")

    window = MainWindow(gui_reg_ctrl=gui_reg_ctrl)
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
