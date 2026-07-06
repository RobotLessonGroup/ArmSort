"""
启动脚本（真实 ROS 2 模式） - 在项目根目录执行

用法:
    python run_gui.py

注意: 需要已安装并 source ROS 2 环境（rclpy 可用）。
     无 ROS 2 环境请使用 run_gui_sim.py 进入模拟模式。
"""
import sys
import os

# 将项目根目录加入 sys.path
ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 验证 ROS 2 环境可用
try:
    import rclpy
except ImportError:
    print("错误: 未找到 rclpy。请先 source ROS 2 环境，或使用 run_gui_sim.py 进入模拟模式。")
    sys.exit(1)

from app import main

if __name__ == "__main__":
    sys.exit(main())
