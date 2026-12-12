"""
GUI 应用入口
"""
import sys
import os


def _fix_cv2_qt_conflict():
    """清除 cv2 注入的错误 QT_QPA_PLATFORM_PLUGIN_PATH"""
    path = os.environ.get("QT_QPA_PLATFORM_PLUGIN_PATH", "")
    if os.path.normpath(path).endswith(os.path.join("", "cv2", "qt", "plugins")):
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
if "rclpy" not in sys.modules and os.path.exists(_stub_path):
    spec = importlib.util.spec_from_file_location("interfaces_ros_stub", _stub_path)
    _stub_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(_stub_mod)
    _stub_mod.install_ros_stub()

from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt, QObject, pyqtSignal, pyqtSlot
from main_window import MainWindow


class RegistrationDialogs(QObject):
    """ROS 回调线程只发信号，弹窗创建、关闭均在 Qt 主线程进行。"""

    guide = pyqtSignal(dict)
    alert = pyqtSignal(dict)

    def __init__(self, parent):
        super().__init__(parent)
        self.dialogs = {}
        self.guide.connect(self.show_guide, Qt.QueuedConnection)
        self.alert.connect(self.show_alert, Qt.QueuedConnection)

    def _show(self, key, dialog_type, data):
        if key in self.dialogs:
            return
        dialog = dialog_type(data, self.window)
        self.dialogs[key] = dialog
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.finished.connect(lambda _: self.dialogs.pop(key, None))
        dialog.accepted.connect(self.window.task_page.refresh)
        dialog.open()

    @pyqtSlot(dict)
    def show_guide(self, data):
        from dialogs.task_assign_dialog import TaskAssignDialog
        self._show(("guide", data["name"]), TaskAssignDialog, data)

    @pyqtSlot(dict)
    def show_alert(self, data):
        from dialogs.task_reassign_dialog import TaskReassignDialog
        key = ("alert", data["name"])
        if data.get("action_required") == "cancel_alert":
            if key in self.dialogs:
                self.dialogs[key].reject()
            return
        self._show(key, TaskReassignDialog, data)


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
    dialogs = RegistrationDialogs(app)
    gui_reg_ctrl = None
    try:
        from interfaces.Communication.gui_registration_controller import GuiRegistrationController

        gui_reg_ctrl = GuiRegistrationController(
            window_id="main_gui_window",
            on_guide_received=dialogs.guide.emit,
            on_arm_unavailable=dialogs.alert.emit
        )
    except Exception as e:
        print(f"[app] GUI 注册控制器初始化失败（可能无 ROS 2 环境）: {e}")

    window = MainWindow(gui_reg_ctrl=gui_reg_ctrl)
    dialogs.window = window
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
