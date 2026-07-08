"""
模拟启动入口 (Robot Arm Part)

在没有 ROS 2 的环境下启动完整 GUI，同时注入动态模拟数据：
- 3 台虚拟机械臂（Arm_A / Arm_B / Arm_C）
- 模拟状态查询与状态控制
- 模拟任务与执行进度

用法:
    python run_gui_sim.py

关键: 必须在 import interfaces 之前用文件路径方式直接加载 _ros_stub.py，
     否则会先触发 interfaces/__init__.py 的 import 链（其中会 import rclpy）。
"""
import sys
import os
import importlib.util

# 项目根目录（run_gui_sim.py 位于根目录）
ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 将 interfaces/ 也加入 sys.path（使 SystemConfig/SystemStatus/SystemRegister 可直接 import）
INTERFACES = os.path.join(ROOT, "interfaces")
if INTERFACES not in sys.path:
    sys.path.insert(0, INTERFACES)

# 在 import interfaces 之前先安装 rclpy 桩（无 ROS 2 环境也能启动 GUI 演示）
# 注意：必须用文件路径方式直接加载桩模块，不能走 interfaces 包，
#      否则会先触发 interfaces/__init__.py 的 import 链（其中 import rclpy 会失败）。
_stub_path = os.path.join(os.path.dirname(__file__), "interfaces", "_ros_stub.py")
_stub_path = os.path.abspath(_stub_path)
spec = importlib.util.spec_from_file_location("interfaces_ros_stub", _stub_path)
_stub_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(_stub_mod)
_stub_mod.install_ros_stub()

from app import main

if __name__ == "__main__":
    sys.exit(main())
