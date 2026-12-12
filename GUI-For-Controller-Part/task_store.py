"""控制端与 ROS 节点共用任务文件格式。模拟模式不能修改真实调度配置。"""
from pathlib import Path
import sys

import yaml
from PyQt5.QtWidgets import QMessageBox

# 在源码树中直接运行 GUI 时，无需先用 colcon 安装 controller_interfaces。
_interfaces = Path(__file__).resolve().parents[1] / "MainPart/src/interfaces/controller_interfaces"
if _interfaces.is_dir():
    sys.path.insert(0, str(_interfaces))

from controller_interfaces import arm_tsak_info as store

MAX_ACTIVE = 4
is_active = store.is_active
TASK_ERRORS = (OSError, ValueError, yaml.YAMLError)


def task_path():
    if getattr(sys.modules.get("rclpy"), "_STUB_MARKER", False):
        return str(Path.home() / ".smartarm/sim/arm_tasks.yml")
    return store.get_task_file_path()


def active_count(tasks):
    return sum(is_active(task) for task in tasks)


def read_tasks():
    return store.task_lists(store.read_task_file(task_path()))


def save_changes(parent, updates, expected):
    """弹窗打开时记录旧值，只合并实际变更的设备。"""
    try:
        for name, tasks in updates.items():
            if active_count(tasks) > max(MAX_ACTIVE, active_count(expected.get(name, []))):
                raise ValueError(f"{name} 最多允许 {MAX_ACTIVE} 个活跃任务")
        store.update_task_lists(updates, task_path(), expected=expected)
        return True
    except TASK_ERRORS as exc:
        QMessageBox.warning(parent, "任务未保存", str(exc))
        return False
