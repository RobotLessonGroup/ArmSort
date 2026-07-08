"""
启动脚本 - 在项目根目录执行
    python interfaces/gui/run_gui.py
或
    python -m interfaces.gui.run_gui

在无 ROS 2 环境下自动启用兼容桩与模拟数据。

关键: 必须在 import interfaces 之前用文件路径方式直接加载 _ros_stub.py，
     否则会先触发 interfaces/__init__.py 的 import 链（其中会 import rclpy）。
"""
import sys
import os
import importlib.util

# 将项目根目录加入 sys.path
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 在 import interfaces 之前先安装 rclpy 桩（无 ROS 2 环境也能启动 GUI 演示）
# 注意：必须用文件路径方式直接加载桩模块，不能走 interfaces 包，
#      否则会先触发 interfaces/__init__.py 的 import 链（其中 import rclpy 会失败）。
_stub_path = os.path.join(os.path.dirname(__file__), "..", "_ros_stub.py")
_stub_path = os.path.abspath(_stub_path)
spec = importlib.util.spec_from_file_location("interfaces_ros_stub", _stub_path)
_stub_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(_stub_mod)
_stub_mod.install_ros_stub()

from interfaces.gui.app import main

if __name__ == "__main__":
    sys.exit(main())
