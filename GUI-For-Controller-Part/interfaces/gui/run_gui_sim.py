"""
模拟启动入口

在没有 ROS 2 的环境下启动完整 GUI，同时注入动态模拟数据：
- 3 台虚拟机械臂（Arm_A / Arm_B / Arm_C）
- 模拟视频流（彩色测试画面 + 动态条纹）
- 模拟在线状态（Arm_A / Arm_B 在线，Arm_C 离线，状态会轻微波动）
- 模拟动作下发日志

用法:
    python interfaces/gui/run_gui_sim.py
"""
import sys
import os
import importlib.util

# 项目根目录（run_gui_sim.py 位于 interfaces/gui/，根目录是上两级）
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 直接加载并安装 ROS 2 桩 + 模拟数据
_STUB_PATH = os.path.join(ROOT, "interfaces", "_ros_stub.py")
_spec = importlib.util.spec_from_file_location("interfaces_ros_stub", _STUB_PATH)
_stub_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_stub_mod)
_stub_mod.install_ros_stub()

from interfaces.gui.app import main

if __name__ == "__main__":
    sys.exit(main())
