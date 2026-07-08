"""
启动脚本 - 在项目根目录执行
    python run_gui.py

优先使用真实 ROS 2 与 MainPart arm_driver 通信；
仅在无 ROS 2 环境下自动启用兼容桩与模拟数据。
"""
import sys
import os


def _setup_path():
    """将项目根目录和 interfaces/ 加入 sys.path。"""
    ROOT = os.path.dirname(os.path.abspath(__file__))
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    INTERFACES = os.path.join(ROOT, "interfaces")
    if INTERFACES not in sys.path:
        sys.path.insert(0, INTERFACES)


_setup_path()


# ── 优先尝试真实 ROS 2 ──────────────────────────────────────
_ROS_REAL = False
try:
    import rclpy  # noqa: F401
    _ROS_REAL = True
    print("[启动] 检测到真实 ROS 2 环境，将使用 rclpy 与 arm_driver 通信。")
except ImportError:
    print("[启动] 未检测到 ROS 2，启用兼容桩以演示模式运行。")
    import importlib.util
    _stub_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "interfaces", "_ros_stub.py")
    spec = importlib.util.spec_from_file_location("interfaces_ros_stub",
                                                  os.path.abspath(_stub_path))
    _stub_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(_stub_mod)
    _stub_mod.install_ros_stub()


from app import main

if __name__ == "__main__":
    sys.exit(main())
