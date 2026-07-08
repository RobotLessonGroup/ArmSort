"""
任务模拟器
- 由于 Robot 部分接口未提供任务/进度接口，此模块在 GUI 层模拟当前任务与执行进度
- 每台机械臂独立维护任务队列，状态为 ONLINE/RECOVERY 时推进，其余状态暂停
- 通过 Qt 信号通知 UI 刷新
"""
import random
from PyQt5.QtCore import QObject, QTimer, pyqtSignal


class TaskSimulator(QObject):
    """GUI 层任务与进度模拟器（非后端接口，仅用于演示当前任务与执行进度）"""

    # arm_id, task_name, progress(0-100)
    task_updated = pyqtSignal(str, str, int)

    TASK_POOL = [
        "原点校准",
        "抓取物料",
        "移动到工位 A",
        "视觉定位",
        "放置物料",
        "返回原点",
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        # arm_id -> {"task": str, "progress": int, "paused": bool}
        self._arms = {}
        self._timer = QTimer(self)
        self._timer.setInterval(600)
        self._timer.timeout.connect(self._tick)

    def register_arm(self, arm_id: str):
        if arm_id not in self._arms:
            self._arms[arm_id] = {
                "task": self.TASK_POOL[0],
                "progress": 0,
                "paused": False,
            }

    def unregister_arm(self, arm_id: str):
        self._arms.pop(arm_id, None)

    def set_paused(self, arm_id: str, paused: bool):
        if arm_id in self._arms:
            self._arms[arm_id]["paused"] = paused

    def get_task(self, arm_id: str):
        a = self._arms.get(arm_id)
        if not a:
            return ("--", 0)
        return (a["task"], a["progress"])

    def start(self):
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def _tick(self):
        for arm_id, a in list(self._arms.items()):
            if a["paused"]:
                continue
            a["progress"] += random.randint(3, 9)
            if a["progress"] >= 100:
                a["progress"] = 0
                # 切换到下一个任务
                idx = self.TASK_POOL.index(a["task"]) if a["task"] in self.TASK_POOL else -1
                a["task"] = self.TASK_POOL[(idx + 1) % len(self.TASK_POOL)]
            self.task_updated.emit(arm_id, a["task"], a["progress"])
