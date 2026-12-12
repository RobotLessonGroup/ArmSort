"""控制端共用一个 ROS 执行器。回调只交换数据，不在此线程解码或推理。"""
import threading

import rclpy
from rclpy.executors import SingleThreadedExecutor


class GuiExecutor:
    _lock = threading.Lock()
    _instance = None

    def __init__(self):
        self.executor = SingleThreadedExecutor()
        self.thread = threading.Thread(target=self.executor.spin, name="gui-ros", daemon=True)
        self.thread.start()

    @classmethod
    def attach(cls, node):
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            cls._instance.executor.add_node(node)
            return cls._instance

    def detach(self, node, before_destroy=None):
        """在 spin 线程销毁节点，防止回调还在访问已释放的句柄。"""
        def remove():
            self.executor.remove_node(node)
            try:
                if before_destroy:
                    before_destroy()
            finally:
                node.destroy_node()

        with self._lock:
            if node not in self.executor.get_nodes():
                return
            if self.thread.is_alive() and rclpy.ok() and threading.current_thread() != self.thread:
                done = threading.Event()
                future = self.executor.create_task(remove)
                future.add_done_callback(lambda _: done.set())
                if not done.wait(2.0):
                    raise RuntimeError("GUI ROS 执行器释放节点超时")
                future.result()
            else:
                remove()
            if not self.executor.get_nodes():
                type(self)._instance = None
                self.executor.shutdown(timeout_sec=2.0)
                if threading.current_thread() != self.thread:
                    self.thread.join(timeout=2.0)
