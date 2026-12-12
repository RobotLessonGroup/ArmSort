#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全面 ROS 2 桥接模块 (ArmRosBridge)
===============================
连接 GUI-For-Robot-Arm-Part 到 MainPart/src/controllers/arm_driver/arm_driver 的全部 ROS 2 接口。

已连接的 arm_driver 接口:
  [Action]   /{robot_name}/execute_arm_motion  — 发送机械臂运动指令 (0-10)
  [Subscribe] /{arm_id}/arm_status              — 接收状态反馈
  [Subscribe] /{arm_id}/joint_states            — 接收关节状态
  [Subscribe] /{arm_id}/image_raw/compressed    — 接收视频流
  [Subscribe] /arm_registration                 — 接收注册广播
  [Subscribe] /arm_discovered                   — 接收设备发现
  [Publish]   /{arm_id}/arm_status_control      — 发送状态控制指令 (由 StatusManager 封装)
  [Service]   /{arm_id}/get_arm_status          — 主动查询状态 (由 StatusManager 封装)
  [Service]   /{robot_name}/ping                — 心跳 Ping

用法:
    bridge = ArmRosBridge()
    bridge.start()          # 初始化 ROS 2 并启动后台 spin
    bridge.watch_arm("Arm_A")  # 订阅某个机械臂的所有话题
    bridge.send_motion_command("Arm_A", 1)  # 发送运动指令 (pick from pos 1)
    bridge.send_ping("Arm_A")  # 发送心跳 Ping
    bridge.stop()           # 清理
"""

import sys
import json
import threading
import time
from typing import Optional, Dict, Callable

# ── ROS 2 核心 ──────────────────────────────────────────────
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from rclpy.executors import SingleThreadedExecutor, MultiThreadedExecutor
from rclpy.callback_groups import ReentrantCallbackGroup

# ── 标准消息类型 ────────────────────────────────────────────
from std_msgs.msg import String
from std_srvs.srv import Trigger
from sensor_msgs.msg import JointState, CompressedImage

# ── Action 类型 (可选，来自 MainPart arm_interfaces) ─────────
try:
    from arm_interfaces.action import ArmCommand
    _HAS_ARM_ACTION = True
except ImportError:
    _HAS_ARM_ACTION = False
    ArmCommand = None

# ── rclpy Action ────────────────────────────────────────────
from rclpy.action import ActionClient

# ── 本地接口 ────────────────────────────────────────────────
from SystemConfig.arm_info import get_arm_info


class ArmRosBridge:
    """全面 ROS 2 桥接器：连接 GUI 到 arm_driver 的全部接口。

    负责管理 ROS 2 节点的生命周期、订阅/发布、Action 客户端、
    服务客户端和后台 spin 线程。
    """

    # ── 回调类型 ─────────────────────────────────────────────
    # 用户可以设置在收到各类消息时的自定义回调
    on_status: Optional[Callable[[str, str], None]] = None       # (arm_id, status_str)
    on_joint_state: Optional[Callable[[str, JointState], None]] = None  # (arm_id, joint_state_msg)
    on_video_frame: Optional[Callable[[str, bytes], None]] = None  # (arm_id, jpeg_bytes)
    on_registration: Optional[Callable[[dict], None]] = None      # (registration_dict)
    on_discovered: Optional[Callable[[dict], None]] = None        # (discovered_dict)
    on_motion_result: Optional[Callable[[str, int, bool, int], None]] = None  # (arm_id, cmd, success, error_code)
    on_global_arm_status: Optional[Callable[[str], None]] = None  # (status_str) 来自 /global_arm_status

    def __init__(self):
        self._node: Optional[Node] = None
        self._executor: Optional[SingleThreadedExecutor] = None
        self._spin_thread: Optional[threading.Thread] = None
        self._running = False

        # 缓存
        self._subs: Dict[str, object] = {}          # arm_id -> status subscription
        self._joint_subs: Dict[str, object] = {}    # arm_id -> joint_state subscription
        self._video_enabled = True
        self._video_subs: Dict[str, object] = {}    # arm_id -> video subscription
        self._action_clients: Dict[str, ActionClient] = {}  # arm_id -> ActionClient
        self._ping_clients: Dict[str, object] = {}  # arm_id -> ping service client
        self._reg_sub: Optional[object] = None      # /arm_registration subscription
        self._discovered_sub: Optional[object] = None  # /arm_discovered subscription
        self._global_status_sub: Optional[object] = None  # /global_arm_status subscription

        # 本机 arm_id (从 ~/.smartarm/arm_info.yml 读取)
        self._local_arm_id: str = ""
        self._load_local_arm_id()

        # 用于 Action 目标跟踪
        self._goal_futures: Dict = {}

    # ══════════════════════════════════════════════════════════
    # 生命周期
    # ══════════════════════════════════════════════════════════

    def start(self) -> bool:
        """初始化 ROS 2 并启动后台 spin 线程。成功返回 True。"""
        if self._running:
            return True

        try:
            if not rclpy.ok():
                rclpy.init(args=sys.argv)
        except Exception:
            pass  # 可能已经初始化过

        self._node = Node('gui_robot_control_node')
        self._node.get_logger().info('ArmRosBridge: 初始化 GUI ↔ arm_driver 全接口桥接...')

        # 使用 ReentrantCallbackGroup 支持并发回调
        self._cb_group = ReentrantCallbackGroup()

        # 订阅全局话题
        self._setup_global_subscriptions()

        # 后台 spin 线程
        self._executor = MultiThreadedExecutor()
        self._executor.add_node(self._node)
        self._running = True
        self._spin_thread = threading.Thread(target=self._spin_loop, daemon=True)
        self._spin_thread.start()

        self._node.get_logger().info(
            f'ArmRosBridge: 桥接启动成功，本机 arm_id={self._local_arm_id}'
        )
        return True

    def stop(self):
        """停止桥接，清理 ROS 2 资源。"""
        self._running = False
        if self._spin_thread and self._spin_thread.is_alive():
            self._spin_thread.join(timeout=2.0)
        try:
            if self._executor:
                self._executor.shutdown()
            if self._node:
                self._node.destroy_node()
        except Exception:
            pass
        # 不调用 rclpy.shutdown() — 让主窗口的 closeEvent 统一处理

    @property
    def node(self) -> Optional[Node]:
        """暴露底层的 ROS 2 Node 实例（供 StatusManager 等使用）。"""
        return self._node

    @property
    def local_arm_id(self) -> str:
        """本机机械臂 ID（从 ~/.smartarm/arm_info.yml 读取）。"""
        return self._local_arm_id

    def _spin_loop(self):
        """后台 spin 线程体。"""
        while self._running and rclpy.ok():
            try:
                self._executor.spin_once(timeout_sec=0.05)
            except Exception:
                time.sleep(0.05)

    def _load_local_arm_id(self):
        """从本机配置读取 arm_id。"""
        try:
            data = get_arm_info()
            normal = data.get('normal', {}) if isinstance(data, dict) else {}
            self._local_arm_id = normal.get('name') or '--'
        except Exception:
            self._local_arm_id = '--'

    # ══════════════════════════════════════════════════════════
    # 全局话题订阅
    # ══════════════════════════════════════════════════════════

    def _setup_global_subscriptions(self):
        """订阅 arm_driver 的全局广播话题。"""
        # ── /arm_registration ──
        self._reg_sub = self._node.create_subscription(
            String,
            '/arm_registration',
            self._on_registration_msg,
            10,
            callback_group=self._cb_group
        )
        self._node.get_logger().info('已订阅: /arm_registration')

        # ── /arm_discovered ──
        self._discovered_sub = self._node.create_subscription(
            String,
            '/arm_discovered',
            self._on_discovered_msg,
            10,
            callback_group=self._cb_group
        )
        self._node.get_logger().info('已订阅: /arm_discovered')

        # ── /global_arm_status ── 全局在线状态
        self._global_status_sub = self._node.create_subscription(
            String,
            '/global_arm_status',
            self._on_global_arm_status_msg,
            10,
            callback_group=self._cb_group
        )
        self._node.get_logger().info('已订阅: /global_arm_status')

    def _on_registration_msg(self, msg: String):
        """处理 /arm_registration 广播。"""
        try:
            data = json.loads(msg.data)
            self._node.get_logger().info(f'收到注册广播: {data.get("name", "?")}')
            if self.on_registration:
                self.on_registration(data)
        except Exception as e:
            self._node.get_logger().warn(f'解析 /arm_registration 失败: {e}')

    def _on_discovered_msg(self, msg: String):
        """处理 /arm_discovered 广播。"""
        try:
            data = json.loads(msg.data)
            self._node.get_logger().info(f'收到发现广播: {data.get("name", "?")}')
            if self.on_discovered:
                self.on_discovered(data)
        except Exception as e:
            self._node.get_logger().warn(f'解析 /arm_discovered 失败: {e}')

    def _on_global_arm_status_msg(self, msg: String):
        """全局消息可能只包含别的机械臂，不可据此认定本机在线。"""
        try:
            data = json.loads(msg.data)
        except (ValueError, TypeError):
            data = {}
        local = data.get(self._local_arm_id) if isinstance(data, dict) else None
        connection = local.get('connection') if isinstance(local, dict) else None
        if self.on_global_arm_status:
            self.on_global_arm_status(connection if isinstance(connection, str) else 'OFFLINE')

    def select_local_arm(self, arm_id):
        """本机重新注册后移除旧订阅，并同步全局状态的查询键。"""
        if arm_id != self._local_arm_id:
            self.unwatch_arm(self._local_arm_id)
            self._local_arm_id = arm_id
        if arm_id and arm_id != "--":
            self.watch_arm(arm_id)

    # ══════════════════════════════════════════════════════════
    # 单臂话题订阅
    # ══════════════════════════════════════════════════════════

    def watch_arm(self, arm_id: str):
        """为指定机械臂创建所有话题的订阅。

        订阅:
          - /{arm_id}/arm_status           → on_status(arm_id, status_str)
          - /{arm_id}/joint_states         → on_joint_state(arm_id, msg)
          - /{arm_id}/image_raw/compressed → on_video_frame(arm_id, jpeg_bytes)
        """
        if not self._node:
            return

        # ── 状态话题 ──
        status_topic = f'/{arm_id}/arm_status'
        if arm_id not in self._subs:
            self._subs[arm_id] = self._node.create_subscription(
                String, status_topic,
                lambda msg, aid=arm_id: self._on_status_msg(aid, msg.data),
                10, callback_group=self._cb_group
            )
            self._node.get_logger().info(f'已订阅: {status_topic}')

        # ── 关节状态话题 ──
        joint_topic = f'/{arm_id}/joint_states'
        if arm_id not in self._joint_subs:
            self._joint_subs[arm_id] = self._node.create_subscription(
                JointState, joint_topic,
                lambda msg, aid=arm_id: self._on_joint_state_msg(aid, msg),
                10, callback_group=self._cb_group
            )
            self._node.get_logger().info(f'已订阅: {joint_topic}')

        if self._video_enabled:
            self._subscribe_video(arm_id)

    def set_video_enabled(self, enabled):
        self._video_enabled = enabled
        if not self._running:
            return
        if enabled:
            for arm_id in self._subs:
                self._subscribe_video(arm_id)
        else:
            for sub in self._video_subs.values():
                self._node.destroy_subscription(sub)
            self._video_subs.clear()

    def _subscribe_video(self, arm_id):
        video_topic = f'/{arm_id}/image_raw/compressed'
        if arm_id not in self._video_subs:
            self._video_subs[arm_id] = self._node.create_subscription(
                CompressedImage, video_topic,
                lambda msg, aid=arm_id: self._on_video_msg(aid, msg),
                QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT),
                callback_group=self._cb_group
            )
            self._node.get_logger().info(f'已订阅: {video_topic}')

    def unwatch_arm(self, arm_id: str):
        """取消对指定机械臂所有话题的订阅。"""
        for cache in (self._subs, self._joint_subs, self._video_subs):
            sub = cache.pop(arm_id, None)
            if sub:
                try:
                    self._node.destroy_subscription(sub)
                except Exception:
                    pass

    def _on_status_msg(self, arm_id: str, status_str: str):
        """处理 /{arm_id}/arm_status 消息。"""
        if self.on_status:
            self.on_status(arm_id, status_str)

    def _on_joint_state_msg(self, arm_id: str, msg: JointState):
        """处理 /{arm_id}/joint_states 消息。"""
        if self.on_joint_state:
            self.on_joint_state(arm_id, msg)

    def _on_video_msg(self, arm_id: str, msg: CompressedImage):
        """处理 /{arm_id}/image_raw/compressed 消息。"""
        if self.on_video_frame:
            self.on_video_frame(arm_id, msg.data)

    # ══════════════════════════════════════════════════════════
    # Action 客户端 — 机械臂运动指令
    # ══════════════════════════════════════════════════════════

    def send_motion_command(self, arm_id: str, command: int) -> bool:
        """发送机械臂运动指令到 arm_driver 的 Action 服务端。

        通过 /{arm_id}/execute_arm_motion Action 发送。

        指令含义 (与 arm_driver/action_node.py 的 command_map 一致):
            0  = standby_and_release_claw   (待机并释放夹爪)
            1  = pick_up_from_position_1    (从位置1拾取)
            2  = pick_up_from_position_2    (从位置2拾取)
            3  = pick_up_from_position_3    (从位置3拾取)
            4  = pick_up_from_position_4    (从位置4拾取)
            5  = place_at_position_5        (放置到位置5)
            6  = place_at_position_6        (放置到位置6)
            7  = place_at_position_7        (放置到位置7)
            8  = place_at_position_8        (放置到位置8)
            9  = restore_initial_state      (恢复初始姿态)
            10 = bow                        (鞠躬)

        :param arm_id: 目标机械臂 ID (如 'Arm_A')
        :param command: 指令代号 (0-10)
        :return: 目标是否成功发送 (True/False)
        """
        if not self._node:
            self._log_err('ROS 2 节点未初始化')
            return False

        if not _HAS_ARM_ACTION:
            self._log_err('arm_interfaces.action 未安装，无法发送 Action 指令。请确保 MainPart 的 arm_interfaces 包已编译并 source。')
            return False

        action_name = f'/{arm_id}/execute_arm_motion'

        # 缓存 Action Client
        if arm_id not in self._action_clients:
            self._action_clients[arm_id] = ActionClient(
                self._node,
                ArmCommand,
                action_name
            )
        client = self._action_clients[arm_id]

        # 等待 Action Server 上线
        if not client.wait_for_server(timeout_sec=3.0):
            self._node.get_logger().warn(
                f'Action 服务端 {action_name} 未就绪 (超时 3s)'
            )
            return False

        # 构建 Goal
        goal = ArmCommand.Goal()
        goal.command = command

        self._node.get_logger().info(
            f'发送运动指令: {action_name} command={command}'
        )

        # 异步发送; feedback 和 result 通过回调处理
        send_goal_future = client.send_goal_async(
            goal,
            feedback_callback=lambda fb, aid=arm_id, cmd=command: self._on_motion_feedback(aid, cmd, fb)
        )
        send_goal_future.add_done_callback(
            lambda fut, aid=arm_id, cmd=command: self._on_goal_response(aid, cmd, fut)
        )
        return True

    def _on_goal_response(self, arm_id: str, command: int, future):
        """Action Goal 被服务端接受/拒绝的回调。"""
        goal_handle = future.result()
        if not goal_handle.accepted:
            self._node.get_logger().warn(
                f'运动指令被拒绝: {arm_id} command={command}'
            )
            if self.on_motion_result:
                self.on_motion_result(arm_id, command, False, 403)
            return

        self._node.get_logger().info(
            f'运动指令已接受: {arm_id} command={command}'
        )

        # 异步获取最终结果
        result_future = goal_handle.get_result_async()
        result_future.add_done_callback(
            lambda fut, aid=arm_id, cmd=command: self._on_motion_result(aid, cmd, fut)
        )

    def _on_motion_feedback(self, arm_id: str, command: int, feedback_msg):
        """运动执行中的反馈回调。"""
        status = feedback_msg.feedback.status
        self._node.get_logger().info(
            f'运动反馈: {arm_id} command={command} status={status}'
        )

    def _on_motion_result(self, arm_id: str, command: int, future):
        """运动执行完毕的结果回调。"""
        try:
            result = future.result().result
            success = result.success
            error_code = result.error_code
            self._node.get_logger().info(
                f'运动完成: {arm_id} command={command} success={success} error_code={error_code}'
            )
            if self.on_motion_result:
                self.on_motion_result(arm_id, command, success, error_code)
        except Exception as e:
            self._node.get_logger().error(f'获取运动结果异常: {e}')

    # ══════════════════════════════════════════════════════════
    # Ping 服务客户端 — 心跳
    # ══════════════════════════════════════════════════════════

    def send_ping(self, arm_id: str, timeout_sec: float = 2.0) -> Optional[bool]:
        """发送心跳 Ping 到 arm_driver 的 /{arm_id}/ping 服务。

        对应 arm_driver register_node.py 的 handle_ping_service。

        :return: True=pong 成功, False=失败, None=超时/异常
        """
        if not self._node:
            return None

        service_name = f'/{arm_id}/ping'

        if arm_id not in self._ping_clients:
            self._ping_clients[arm_id] = self._node.create_client(
                Trigger, service_name
            )
        client = self._ping_clients[arm_id]

        if not client.wait_for_service(timeout_sec=timeout_sec):
            self._node.get_logger().warn(f'Ping 服务 {service_name} 未就绪')
            return None

        try:
            req = Trigger.Request()
            future = client.call_async(req)

            start = time.time()
            while not future.done():
                time.sleep(0.01)
                if time.time() - start > timeout_sec:
                    return None

            response = future.result()
            return response.success
        except Exception as e:
            self._node.get_logger().error(f'Ping 服务异常: {e}')
            return None

    # ══════════════════════════════════════════════════════════
    # 工具方法
    # ══════════════════════════════════════════════════════════

    def _log_err(self, msg: str):
        if self._node:
            self._node.get_logger().error(msg)
        else:
            print(f'[ArmRosBridge ERROR] {msg}')

    def is_connected(self) -> bool:
        """检查 ROS 2 是否正常运行。"""
        return self._running and rclpy.ok() and self._node is not None

    @staticmethod
    def is_sim_mode() -> bool:
        """判断是否处于模拟模式（rclpy 为桩）。"""
        rclpy_mod = sys.modules.get('rclpy')
        return bool(rclpy_mod and getattr(rclpy_mod, '_STUB_MARKER', False))

    # ── 运动指令常量 ─────────────────────────────────────────
    CMD_STANDBY_RELEASE = 0
    CMD_PICK_1 = 1
    CMD_PICK_2 = 2
    CMD_PICK_3 = 3
    CMD_PICK_4 = 4
    CMD_PLACE_5 = 5
    CMD_PLACE_6 = 6
    CMD_PLACE_7 = 7
    CMD_PLACE_8 = 8
    CMD_RESTORE_INIT = 9
    CMD_BOW = 10

    MOTION_LABELS = {
        0: '待机释放夹爪',
        1: '拾取 - 位置1',
        2: '拾取 - 位置2',
        3: '拾取 - 位置3',
        4: '拾取 - 位置4',
        5: '放置 - 位置5',
        6: '放置 - 位置6',
        7: '放置 - 位置7',
        8: '放置 - 位置8',
        9: '恢复初始姿态',
        10: '鞠躬',
    }

    @classmethod
    def get_motion_label(cls, command: int) -> str:
        """获取指令代号的可读描述。"""
        return cls.MOTION_LABELS.get(command, f'未知指令 ({command})')
