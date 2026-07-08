"""
GUI 层共享状态（非后端接口）
- 后端 StatusManager 无 FAULT 状态，故障仅在 GUI 层模拟
- 此模块提供跨页面共享的故障标记，供总览页与控制页一致显示
"""

_FAULT_REGISTRY = {}


def set_fault(arm_id: str, fault: bool):
    """设置/清除机械臂的 GUI 层故障标记"""
    _FAULT_REGISTRY[arm_id] = fault


def get_fault(arm_id: str) -> bool:
    """读取机械臂的 GUI 层故障标记"""
    return _FAULT_REGISTRY.get(arm_id, False)


def clear_fault(arm_id: str):
    """清除机械臂的故障标记"""
    _FAULT_REGISTRY.pop(arm_id, None)


def all_faults() -> dict:
    """返回所有机械臂的故障标记快照"""
    return dict(_FAULT_REGISTRY)
