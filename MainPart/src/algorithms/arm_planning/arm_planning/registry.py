"""Prefer retained snapshots and fall back to the legacy registry service."""
import json
import time

from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String
from std_srvs.srv import Trigger


class RegistryWatcher:
    def __init__(self, node, apply):
        self.node = node
        self.apply = apply
        self.received = False
        self.pending = None
        self.subscription = node.create_subscription(
            String, '/registered_arms_list', self.on_topic,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.client = node.create_client(Trigger, '/get_registered_arms')
        self.timer = node.create_timer(1.0, self.poll)

    def _apply(self, text):
        data = json.loads(text)
        if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
            raise ValueError("注册表格式错误")
        self.apply(data)

    def on_topic(self, msg):
        try:
            self._apply(msg.data)
            self.received = True
        except Exception as exc:
            self.received = False
            self.node.get_logger().error(f"处理注册表广播失败: {exc}")

    def poll(self):
        # 与话题回调共用默认的互斥回调组。晚到的服务结果不能覆盖更新的广播。
        if self.received and self.node.count_publishers('/registered_arms_list'):
            if self.pending is not None:
                self.pending.cancel()
                self.pending = None
            return
        self.received = False
        try:
            if self.pending is not None:
                if self.pending.done():
                    future, self.pending = self.pending, None
                    result = future.result()
                    if result and result.success:
                        self._apply(result.message)
                elif time.monotonic() < self.deadline:
                    return
                else:
                    self.pending.cancel()
                    self.pending = None
            if self.client.service_is_ready():
                self.pending = self.client.call_async(Trigger.Request())
                self.deadline = time.monotonic() + 3.0
        except Exception as exc:
            self.node.get_logger().warn(f"查询注册表失败: {exc}")
