import os
import sys
import cv2
import json  # 用于将任务字典转化为 JSON 字符串传输
import numpy as np
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import CompressedImage
from geometry_msgs.msg import Point
from std_msgs.msg import String

import threading  # 引入线程库，防止同步阻塞并提供线程锁
import queue  # 引入队列库，管理并发指令
import time
from collections import defaultdict  # 引入分类和分组工具

# ROS 2 Action、Executor 及并发回调组
from rclpy.action import ActionClient
from rclpy.executors import MultiThreadedExecutor
# 核心修改：引入互斥回调组，确保图像接收不产生并发冲突
from rclpy.callback_groups import ReentrantCallbackGroup, MutuallyExclusiveCallbackGroup
from arm_interfaces.action import ArmCommand 
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy

# 导入统计服务接口
from arm_interfaces.srv import AddClassCount

# =========================================================================
# 动态添加家目录 ~/.smartarm/动态 Python 路径，确保可以从隐藏目录直接导入
# =========================================================================
DEFAULT_DIR = os.path.join(os.path.expanduser('~'), '.smartarm')
if DEFAULT_DIR not in sys.path:
    sys.path.append(DEFAULT_DIR)

# =========================================================================
# 多级容错导入：兼容 arm_tsak_info、arm_task_info 及 ~/.smartarm/arm_tasks.py
# =========================================================================
from controller_interfaces.arm_tsak_info import get_arm_tasks
from controller_interfaces.predict_single_image import load_model, predict_single_image1

# 定义指令映射（兼容字符型指令和整型指令转化）
CMD_MAPPING = {
    "0": 0, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "init": 0, "bow": 10
}

# 物理位置映射常量
# 仓库位置码与其在默认四象限下对应的槽位 ID (slot_id) 关系（根据手绘图精确修正）
WAREHOUSE_PLACE_TO_SLOT = {
    8: 0,  # 仓库槽位 8 处于左上象限 (TL)
    7: 1,  # 仓库槽位 7 处于右上象限 (TR)
    6: 2,  # 仓库槽位 6 处于左下象限 (BL)
    5: 3   # 仓库槽位 5 处于右下象限 (BR)
}


class PlanningCoordinatorNode(Node):

    def __init__(self, arm_id=None):
        super().__init__('planning_coordinator_node')

        # 1. 声明并创建不同类型的回调组
        self.callback_group = ReentrantCallbackGroup()
        # 核心修改：图像处理采用互斥回调组，保证单通道串行，避免多帧图像并行导致 OpenCV 推理崩溃
        self.image_callback_group = MutuallyExclusiveCallbackGroup()

        # 2. 线程安全锁与任务队列初始化
        self.model_lock = threading.Lock()  # 保护 self.model 不被并发调用
        self.task_queue = queue.Queue()
        self.current_task_status = "IDLE"  # 可选状态: "IDLE", "PENDING", "PICKING", "PLACING", "VERIFYING", "VERIFIED", "COMPLETED"
        self.active_place_position = None  # 记录当前执行任务的放置目的槽位号
        self.stop_mode = False             # 外部软件停止模式状态位
        self.last_verification_success = False  # 放置检验结果标记值
        
        # 3. 动态任务队列状态跟踪变量
        self.completed_task_ids = set()    # 存储已完成的任务 ID 集合
        self.active_running_task = None    # 记录当前正在队列中执行的子任务字典
        self._last_task_ids = []           # 用于检测任务链是否重置或更新

        # 4. 状态机控制变量
        self.state = "IDLE"  # 可选状态: "IDLE" (初始状态), "PICKING" (拾取), "PLACING" (放置)
        self.counter = 0
        self.warehouse_roi = [800, 100, 1200, 500]  # 默认仓库位 ROI 区间 (已由自适应象限校验代替，保留以兼容)
        self._frame_count = 0  # 接收帧计数，用于周期性心跳日志

        # 5. 声明与初始化参数
        self.declare_parameter('warehouse_roi', [800, 100, 1200, 500])
        self.warehouse_roi = self.get_parameter('warehouse_roi').value

        # 校准：根据您的 YOLO 实际输出和相机偏移，调整默认中心线位置
        self.declare_parameter('slot_divider_x', 250)
        self.declare_parameter('slot_divider_y', 235)

        # 槽位到指令码的偏移量参数。
        # 由于图 2 中槽位物理编号为 1, 2, 3, 4，偏置保持为 1。
        self.declare_parameter('slot_cmd_offset', 1)
        self.slot_cmd_offset = self.get_parameter('slot_cmd_offset').value

        # 支持通过参数设置检测框面积下限和置信度阈值
        self.declare_parameter('min_area', 5000)  # 防止远端或小目标被过滤
        self.declare_parameter('conf_threshold', 0.75)

        # 声明返回初始位置的动作指令参数，默认为 0 (对应 CMD_MAPPING 中的 "init")
        self.declare_parameter('home_cmd_id', 0)
        self.home_cmd_id = self.get_parameter('home_cmd_id').value

        # 声明象限槽位优先级/权重参数，对应 slot_id [0, 1, 2, 3]（即 Slot 1, 2, 3, 4）
        # 数值越小代表优先级越高，同一物品会优先抓取高优先级槽位中的物品
        self.declare_parameter('slot_priority', [1, 2, 3, 4])

        if arm_id:
            self.arm_id = arm_id
        else:
            self.declare_parameter('arm_id', 'arm_default')
            self.arm_id = self.get_parameter('arm_id').get_parameter_value().string_value

        # 6. 初始化 Action 客户端
        action_topic = f'/{self.arm_id}/execute_arm_motion'
        self.get_logger().info(f'正在创建并注册动作客户端，话题为: {action_topic}')
        self.action_client = ActionClient(
            self, 
            ArmCommand, 
            action_topic, 
            callback_group=self.callback_group
        )

        # 7. 初始化 YOLO 模型 (自动加载 ~/.smartarm/config.yml)
        try:
            self.model = load_model()
        except Exception as e:
            self.get_logger().error(f"YOLO 模型加载失败: {e}")
            raise e

        # 8. 自动构建对应的压缩图像订阅话题并绑定到【互斥回调组】中
        self.topic_name = f'/{self.arm_id}/image_raw/compressed'
        self.subscription = self.create_subscription(
            CompressedImage, 
            self.topic_name, 
            self.image_callback, 
            10,
            callback_group=self.image_callback_group
        )
        self.get_logger().info(f'已订阅压缩图像话题: {self.topic_name}')

        # 9. 外部指令订阅接口 (用于在机械臂动作时，将其他指令安全加入队列)
        self.cmd_sub = self.create_subscription(
            String,
            f'/{self.arm_id}/coordinator_command',
            self.external_command_callback,
            10,
            callback_group=self.callback_group
        )
        self.get_logger().info(f'已创建外部协调指令接收话题: /{self.arm_id}/coordinator_command')

        # =========================================================================
        # 订阅机械臂实时状态话题，使用高兼容性 QoS 并连接到正确的話题名称 /arm_status
        # =========================================================================
        self.status_lock = threading.Lock()
        self.latest_arm_status = "OFFLINE"  # 默认状态初始化为离线状态

        # 构造最高兼容度的 QoS 订阅策略 (BEST_EFFORT + VOLATILE 可接入任何类型的 Publisher)
        compat_qos = QoSProfile(
            depth=10,
            reliability=ReliabilityPolicy.BEST_EFFORT, # 允许接收 Best Effort 或 Reliable 话题
            durability=DurabilityPolicy.VOLATILE       # 允许接收 Volatile 或 Transient Local 话题
        )

        self.arm_status_sub = self.create_subscription(
            String,
            f'/{self.arm_id}/arm_status',
            self.arm_status_callback,
            compat_qos,
            callback_group=self.callback_group
        )
        self.get_logger().info(f'已订阅机械臂状态获取话题: /{self.arm_id}/arm_status')

        # 10. 创建发布者
        self.command_pub = self.create_publisher(
            Point, f'/{self.arm_id}/grab_command', 10
        )
        self.task_command_pub = self.create_publisher(
            String, f'/{self.arm_id}/task_command', 10
        )
        self.status_pub = self.create_publisher(
            String, '/planning/coordinator_status', 10
        )
        self.arm_status_control_pub = self.create_publisher(
            String, f'/{self.arm_id}/arm_status_control', 10
        )
        # 用于发布绘制了 4 个象限和检测结果 of 调试图像发布者
        self.debug_image_pub = self.create_publisher(
            CompressedImage, f'/{self.arm_id}/annotated_image/compressed', 10
        )
        self.get_logger().info(f"已动态绑定机械臂状态控制通道: /{self.arm_id}/arm_status_control")
        self.get_logger().info(f"已创建调试图像发布通道: /{self.arm_id}/annotated_image/compressed")

        # =========================================================================
        # 新增：主动订阅控制信号话题，使规划器能直接感知修改 arm_status_control 到 'Stop' 的事件
        # =========================================================================
        self.arm_status_control_sub = self.create_subscription(
            String,
            f'/{self.arm_id}/arm_status_control',
            self.arm_status_control_callback,
            10,
            callback_group=self.callback_group
        )
        self.get_logger().info(f"已创建状态控制信号订阅接口: /{self.arm_id}/arm_status_control")

        # 12. 初始化统计服务客户端
        self.stat_client = self.create_client(
            AddClassCount,
            f'/{self.arm_id}/add_class_count',
            callback_group=self.callback_group
        )
        self.get_logger().info(f"已创建统计服务客户端，服务名称为: /{self.arm_id}/add_class_count")

        # 11. 开启后台队列工作线程
        self.worker_thread = threading.Thread(target=self._queue_worker, daemon=True)
        self.worker_thread.start()

        self.get_logger().info("PlanningCoordinatorNode 初始化完成。")

    @property
    def is_stopped(self):
        """
        统一判断系统当前是否应当处于 STOP 模式下。
        包含：内部被软件指令设置了 stop_mode 或是外部硬件状态汇报为 STOP/STOPPED/ESTOP。
        """
        with self.status_lock:
            status_upper = self.latest_arm_status.strip().upper()
        return self.stop_mode or (status_upper in ["STOP", "STOPPED", "ESTOP"])

    def wait_if_stopped(self):
        """
        辅助阻塞流：如果当前处于停止状态，挂起调用此方法的线程（直到状态恢复）。
        """
        last_log_time = 0.0
        while rclpy.ok() and self.is_stopped:
            now = time.time()
            if now - last_log_time >= 3.0:
                self.get_logger().warn("【流程挂起】当前规划器处于 STOP 状态/模式中，所有动作已挂起，正在等待恢复指令...")
                last_log_time = now
            time.sleep(0.2)

    def _clear_and_reset_coordinator(self):
        """
        安全复位逻辑：清空任务队列并重置协调器的状态机。
        """
        self.get_logger().warn("【联动复位】正在清空后台任务队列并重置规划器状态...")
        while not self.task_queue.empty():
            try:
                self.task_queue.get_nowait()
                self.task_queue.task_done()
            except queue.Empty:
                break
        
        self.active_running_task = None
        self.current_task_status = "IDLE"
        self.state = "IDLE"

    def arm_status_callback(self, msg):
        """
        更新机械臂实时状态信息的回调函数
        """
        status_received = msg.data.strip()
        with self.status_lock:
            old_status = self.latest_arm_status
            self.latest_arm_status = status_received
        
        # 仅在状态发生改变时输出日志，避免高频刷屏
        if status_received != old_status:
            self.get_logger().info(
                f"【状态订阅调试】收到状态更新: 从 '{old_status}' 变更为 '{status_received}'"
            )

        # ----------------- 硬件急停联动安全逻辑 -----------------
        if status_received.strip().upper() in ["STOP", "STOPPED", "ESTOP"]:
            self._clear_and_reset_coordinator()

    def arm_status_control_callback(self, msg):
        """
        直接监听控制通道指令，一旦收到 Stop 则触发急停和队列清空复位。
        """
        cmd_received = msg.data.strip()
        cmd_upper = cmd_received.upper()

        if cmd_upper in ["STOP", "ESTOP"]:
            if not self.stop_mode:
                self.stop_mode = True
                self.get_logger().warn(f"【控制信号响应】检测到 arm_status_control 被变更为 '{cmd_received}'！进入 STOP 模式。")
                self._clear_and_reset_coordinator()
        elif cmd_upper in ["1", "AVAILABLE", "START", "RESUME", "ONLINE"]:
            if self.stop_mode:
                self.stop_mode = False
                self.get_logger().info(f"【控制信号响应】检测到 arm_status_control 被恢复为 '{cmd_received}'！已退出 STOP 模式。")

    def call_add_class_count_sync(self, class_id, increment=1):
        """
        同步调用服务更新累加计数（仅在后台工作线程中调用）
        """
        if not self.stat_client.wait_for_service(timeout_sec=2.0):
            self.get_logger().warn("【统计客户端】未检测到统计服务上线，跳过计数累加。")
            return False

        req = AddClassCount.Request()
        req.class_id = int(class_id)
        req.increment = int(increment)

        self.get_logger().info(f"【统计客户端】正在向服务发送请求，类别 ID: {class_id}，增量: {increment}...")
        future = self.stat_client.call_async(req)

        # 挂起当前工作线程，等待 Future 结果在主 Executor 线程中被处理
        while rclpy.ok() and not future.done():
            time.sleep(0.1)

        try:
            res = future.result()
            self.get_logger().info(f"【统计客户端反馈】服务响应成功！类别 {class_id} 的最新全局累加值为: {res.current_count}")
            return True
        except Exception as e:
            self.get_logger().error(f"【统计客户端失败】调用加算服务出现异常: {e}")
            return False

    def send_action_goal_sync(self, cmd_id):
        """
        同步发送 Action 运动目标（会挂起当前后台线程直到机械臂运动完成，不影响 ROS2 主主流转）
        """
        if self.is_stopped:
            self.get_logger().warn(f"【动作控制拒绝】规划器当前处于 STOP 状态/模式，拒绝向底层发送动作指令码 {cmd_id}！")
            return False

        event = threading.Event()
        success = False

        def goal_response_callback(future):
            nonlocal success
            try:
                goal_handle = future.result()
                if not goal_handle.accepted:
                    self.get_logger().warn(f"[{self.arm_id}] 任务目标被服务端拒绝！")
                    event.set()
                    return
                self.get_logger().info(f"[{self.arm_id}] 任务目标已被接受，正在执行...")
                get_result_future = goal_handle.get_result_async()
                get_result_future.add_done_callback(get_result_callback)
            except Exception as e:
                self.get_logger().error(f"[{self.arm_id}] 请求动作目标时发生异常（服务端掉线或拒绝）: {e}")
                event.set()  # 必须释放，防止工作线程永久死锁

        def get_result_callback(future):
            nonlocal success
            try:
                result = future.result().result
                success = result.success
                self.get_logger().info(f"[{self.arm_id} 执行结束] 结果: {success}, 错误码: {result.error_code}")
            except Exception as e:
                self.get_logger().error(f"[{self.arm_id}] 获取 Action 执行结果失败: {e}")
            finally:
                event.set()  # 必须释放锁

        # 构造并填充 Action Goal
        goal_msg = ArmCommand.Goal()
        goal_msg.command = int(cmd_id)

        self.get_logger().info(f"[{self.arm_id}] 正在等待 Action 服务端上线...")
        if not self.action_client.wait_for_server(timeout_sec=5.0):
            self.get_logger().error(f"[{self.arm_id}] Action 服务端超时，动作发送失败！")
            return False

        self.get_logger().info(f"[{self.arm_id}] 异步发送 Action 指令码: {cmd_id}")
        send_goal_future = self.action_client.send_goal_async(goal_msg)
        send_goal_future.add_done_callback(goal_response_callback)

        # 挂起当前工作线程，等待 Action 结果触发 event.set()
        event.wait()
        return success

    def _queue_worker(self):
        """
        后台动作消费者线程：处理队列中的串行抓放任务
        """
        # =========================================================================
        # 首次连接初始化：在工作线程启动时，优先向机械臂发送一次指令码 0 (初始化位置)
        # =========================================================================
        self.get_logger().info("【初始化】检测到机械臂首次连接，正在准备执行初始化动作 (指令码 0)...")
        
        # 启动挂起检查（如果启动时即为停止模式）
        self.wait_if_stopped()

        try:
            success_pick = self.send_action_goal_sync(0)
            if success_pick:
                self.get_logger().info("【初始化】首次连接初始化动作 0 执行成功。")
            else:
                self.get_logger().warn("【初始化】首次连接初始化动作 0 执行未报告成功，请检查状态。")
        except Exception as e:
            self.get_logger().error(f"【初始化】首次连接执行指令码 0 出现异常: {e}")

        while rclpy.ok():
            # 在提取任何新队列元素前，如果处于停止状态，线程直接挂起
            self.wait_if_stopped()

            try:
                # 阻塞式从队列中获取任务，超时设为 1 秒以便能够正确响应节点关闭
                task_data = self.task_queue.get(timeout=1.0)
            except queue.Empty:
                continue

            # =========================================================================
            # [修复点] 安全赋空：确保环境变量隔离重置，避免 locals() 在新循环内保持着上一次的值
            # =========================================================================
            task_dict = None
            is_visual_trigger = False

            try:
                # 解包：增加传入任务本身的字典数据，使工作线程在流转时明确感知当前操作的具体任务属性
                pick_pos, place_pos, is_visual_trigger, task_dict = task_data
                self.active_running_task = task_dict
                
                # ----------------- 步骤前延时 -----------------
                self.wait_if_stopped()
                if self.active_running_task is None:
                    continue

                if is_visual_trigger:
                    self.get_logger().info(f"【队列处理】检测到视觉触发任务 [{task_dict.get('task_id')}]，延迟 2.0 秒以确保底层完全接收并解析坐标...")
                    time.sleep(2.0)
                    self.current_task_status = "PICKING"  # 进入拾取动作阶段

                self.get_logger().info(f"【队列处理】开始执行：抓取位 {pick_pos} -> 放置位 {place_pos}")

                # ----------------- 状态校验机制 -----------------
                # 在执行具体的抓取动作（第一步）前，检查机械臂当前的运行状态。
                last_log_time = 0.0
                is_reset_break = False
                while rclpy.ok():
                    # 若中途触发了停止模式，挂起在此状态校验步骤
                    self.wait_if_stopped()
                    if self.active_running_task is None:
                        is_reset_break = True
                        break

                    with self.status_lock:
                        current_status = self.latest_arm_status.strip().upper()
                    
                    if current_status in ["AVAILABLE", "BUSY"] and current_status not in ["STOP", "STOPPED", "ESTOP"]:
                        self.get_logger().info(f"【状态检查】机械臂状态确认: {current_status}。准备开始执行抓取动作。")
                        break
                    else:
                        now = time.time()
                        if now - last_log_time >= 3.0:
                            self.get_logger().warn(
                                f"【状态检查阻断】当前机械臂状态为 [{current_status}] (不符合可执行条件 AVAILABLE 和 BUSY)，挂起抓取动作。等待中..."
                            )
                            last_log_time = now
                        time.sleep(0.1)

                if is_reset_break or self.active_running_task is None:
                    continue

                # ----------------- 步骤 1：特定位置抓起 -----------------
                self.wait_if_stopped()
                if self.active_running_task is None:
                    continue
                self.get_logger().info(f"【队列处理】第一步：执行抓取位置 {pick_pos}")
                success_pick = self.send_action_goal_sync(pick_pos)
                if not success_pick:
                    self.get_logger().warn(f"【队列处理】第一步抓取执行未报告成功，仍将等待并继续下一步动作。")

                # 抓完后原地等待 3 秒
                self.get_logger().info("【队列处理】第一步动作完成，等待...")
                time.sleep(3.0)

                # 第一阶段拾取完成，准备转换状态进行第二阶段放置
                if is_visual_trigger:
                    self.current_task_status = "PLACING"  # 告知状态机开始进入放置阶段

                # ----------------- 步骤 2：特定位置放置 -----------------
                self.wait_if_stopped()
                if self.active_running_task is None:
                    continue
                self.get_logger().info(f"【队列处理】第二步：执行放置位置 {place_pos}")
                success_place = self.send_action_goal_sync(place_pos)
                if not success_place:
                    self.get_logger().warn(f"【队列处理】第二步放置执行未报告成功。")

                # 放完后原地等待 3 秒
                self.get_logger().info("【队列处理】第二步动作完成，等待...")
                time.sleep(3.0)

                # ----------------- 放置检验 -----------------
                self.wait_if_stopped()
                if self.active_running_task is None:
                    continue
                if is_visual_trigger:
                    self.current_task_status = "VERIFYING"
                    self.get_logger().info("【队列处理】已触发放置校验，等待图像流进行自适应位置确认...")
                    
                    # 在判定开始前先初始化验证结果为 False
                    self.last_verification_success = False

                    # 阻塞等待图像回调将状态置为 "VERIFIED"
                    start_time = time.time()
                    while self.current_task_status == "VERIFYING" and (time.time() - start_time) < 5.0:
                        self.wait_if_stopped()
                        if self.active_running_task is None:
                            break
                        time.sleep(0.1)
                    
                    if self.active_running_task is None:
                        continue

                    if self.current_task_status == "VERIFYING":
                        self.get_logger().warn("【队列处理】放置校验超时（未能在 5.0 秒内获取到验证反馈），强制继续回位动作。")
                    else:
                        self.get_logger().info("【队列处理】自适应放置校验处理完成，继续执行回位。")
                        
                        # =========================================================================
                        # 核心加算逻辑：如果图像检测结果证实已被放置，则通过 service 向统计节点发送数据 +1
                        # =========================================================================
                        if self.last_verification_success:
                            t_class_id = task_dict.get('target_class_id')
                            if t_class_id is not None:
                                self.get_logger().info(f"【校验成功提报】已被放置检验确认！正在发送统计累加数据，类别 ID: {t_class_id}")
                                # 同步调用统计加算接口，在后台线程中运行，不阻碍主图像事件流转
                                self.call_add_class_count_sync(int(t_class_id), 1)

                # ----------------- 步骤 3：返回初始位置 -----------------
                self.wait_if_stopped()
                if self.active_running_task is None:
                    continue
                self.get_logger().info(f"【队列处理】第三步：执行返回初始位置以移开机械臂 (CMD: {self.home_cmd_id})")
                success_home = self.send_action_goal_sync(self.home_cmd_id)
                if not success_home:
                    self.get_logger().warn(f"【队列处理】第三步返回初始位置执行未报告成功。")

                # 等待机械臂完全回位，彻底离开相机对仓库的视野
                self.get_logger().info("【队列处理】第三步动作完成，等待以确保机械臂完全离开视野...")
                time.sleep(3.0)

            except Exception as e:
                self.get_logger().error(f"【严重错误】后台处理任务时崩溃，已被捕获防止线程死亡: {e}")

            finally:
                # =========================================================================
                # [修复点] 安全清空机制：无论正常执行还是报错，确保队列状态正确释放，防止假死锁卡死
                # =========================================================================
                try:
                    if is_visual_trigger and task_dict:
                        task_id = task_dict.get('task_id', 'unknown')
                        self.completed_task_ids.add(task_id)
                        self.get_logger().info(f"【任务完成】子任务 [{task_id}] 抓放、回位流程结束（或已异常中断），已记录。")
                        
                        self.current_task_status = "IDLE"
                        self.state = "IDLE"

                        # 无条件重置机械臂状态为 AVAILABLE
                        arm_status_msg = String()
                        arm_status_msg.data = "1"
                        self.arm_status_control_pub.publish(arm_status_msg)
                        self.get_logger().info("【任务完成】已发布 AVAILABLE 重置信号。")
                except Exception as ex:
                    self.get_logger().error(f"【异常恢复失败】清理任务完成状态时出错: {ex}")

                self.task_queue.task_done()
                self.active_running_task = None  # 务必置空，放行下一次图像扫描


    def external_command_callback(self, msg):
        """
        处理来自外部话题指令
        """
        raw_data = msg.data.strip()
        if not raw_data:
            return
        
        # 兼容 STOP 指令与恢复指令
        raw_cmd_upper = raw_data.upper()
        if raw_cmd_upper == "STOP":
            self.stop_mode = True
            self.get_logger().warn("【外部控制指令】收到 STOP 停止指令！规划器进入软件 STOP 模式。")
            self._clear_and_reset_coordinator()
            return
        elif raw_cmd_upper in ["START", "RESUME"]:
            self.stop_mode = False
            self.get_logger().info("【外部控制指令】收到启动/恢复指令！规划器退出软件 STOP 模式。")
            return
        
        try:
            parts = raw_data.split()
            if len(parts) == 2:
                pick_raw, place_raw = parts[0], parts[1]
                
                pick_cmd = CMD_MAPPING.get(pick_raw, None)
                if pick_cmd is None:
                    pick_cmd = int(pick_raw)

                place_cmd = CMD_MAPPING.get(place_raw, None)
                if place_cmd is None:
                    place_cmd = int(place_raw)

                # 外部指令不带任务体数据，传 None 兼容
                self.task_queue.put((pick_cmd, place_cmd, False, None))
                self.get_logger().info(f"【外部指令入队】成功添加任务 -> 抓取: {pick_cmd}, 放置: {place_cmd}")
            else:
                self.get_logger().warn(f"【外部指令忽略】格式错误: '{raw_data}'，期望格式为: '抓取位 放置位' 或单独的 'STOP'/'START'")
        except Exception as e:
            self.get_logger().error(f"【外部指令解析失败】: {e}")

    def is_in_target_place(self, slot_id, detected_class_id, tasks):
        """
        自适应检测。基于任务中的放置目的地判断是否被放置。
        """
        if not tasks:
            return False
            
        for task in tasks:
            t_class_id = task.get('target_class_id')
            if t_class_id is not None:
                try:
                    if int(t_class_id) == detected_class_id:
                        target_place = task.get('target_place')
                        if target_place is not None:
                            target_place_val = int(target_place)
                            # 转换物理目的地为对应的图像四象限 ID
                            target_slot_id_val = WAREHOUSE_PLACE_TO_SLOT.get(target_place_val)
                            if target_slot_id_val == slot_id:
                                return True
                except (ValueError, TypeError):
                    pass
        return False

    def image_callback(self, msg):
        try:
            np_arr = np.frombuffer(msg.data, np.uint8)
            cv_image = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
            
            if cv_image is None:
                self.get_logger().warn('图像解码失败')
                return
        except Exception as e:
            self.get_logger().error(f'处理压缩图像失败: {e}')
            return

        self._frame_count += 1

        frame = cv_image
        h, w, _ = frame.shape
        
        div_x = self.get_parameter('slot_divider_x').value
        div_y = self.get_parameter('slot_divider_y').value
        min_area_val = self.get_parameter('min_area').value
        conf_thresh_val = self.get_parameter('conf_threshold').value

        div_x = min(max(div_x, 0), w - 1)
        div_y = min(max(div_y, 0), h - 1)

        # 1. 绘制十字交叉线
        cv2.line(frame, (div_x, 0), (div_x, h), (0, 255, 0), 2)
        cv2.line(frame, (0, div_y), (w, div_y), (0, 255, 0), 2)

        # 2. 绘制象限槽位文本
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.8
        color = (0, 255, 255) # 黄色标注
        thickness = 2
        
        cv2.putText(frame, "Slot 1 (TL)", (20, 40), font, font_scale, color, thickness, cv2.LINE_AA)
        cv2.putText(frame, "Slot 2 (TR)", (div_x + 20, 40), font, font_scale, color, thickness, cv2.LINE_AA)
        cv2.putText(frame, "Slot 3 (BL)", (20, div_y + 40), font, font_scale, color, thickness, cv2.LINE_AA)
        cv2.putText(frame, "Slot 4 (BR)", (div_x + 20, div_y + 40), font, font_scale, color, thickness, cv2.LINE_AA)

        # 定期发布 system 状态
        status_msg = String()
        status_msg.data = f"State: {self.state}, Counter: {self.counter}, QueueSize: {self.task_queue.qsize()}"
        self.status_pub.publish(status_msg)

        # =========================================================================
        # 拦截：如果系统处于 STOP 状态或模式，跳过所有状态流转与 YOLO 扫描
        # =========================================================================
        if self.is_stopped:
            if self._frame_count % 60 == 0:
                self.get_logger().warn("【状态监控】规划器处于 STOP 状态/模式下，已拦截所有视觉扫描及状态机切换流程。")
            
            # 依然向外发布带十字辅助线的标注图像以用于可视化调试
            if rclpy.ok():
                try:
                    _, encoded_img = cv2.imencode('.jpg', frame)
                    debug_msg = CompressedImage()
                    debug_msg.header = msg.header
                    debug_msg.format = "jpeg"
                    debug_msg.data = encoded_img.tobytes()
                    self.debug_image_pub.publish(debug_msg)
                except Exception as e:
                    if rclpy.ok():
                        self.get_logger().error(f"发布调试标注图像失败: {e}")
            return

        # ------------------ 自动化调度状态机 ------------------
        # 获取当前正在队列中执行的任务体数据
        running_task = self.active_running_task

        if running_task is not None:
            # ----------------- 动作执行阶段：配合后台队列汇报同步状态 -----------------
            task_id = running_task.get('task_id', 'unknown')
            place_pos = int(running_task.get('target_place', 5))

            if self.current_task_status == "PICKING" and self.state != "PICKING":
                self.state = "PICKING"
                self.get_logger().info(f"【拾取状态】子任务 [{task_id}] 进入拾取物理动作阶段...")

            elif self.current_task_status == "PLACING" and self.state != "PLACING":
                self.state = "PLACING"
                self.get_logger().info(f"【放置状态】子任务 [{task_id}] 进入放置物理动作阶段...")

            elif self.current_task_status == "VERIFYING":
                # 自适应检测当前跑的任务是否成功放置在指定槽位
                self.get_logger().info(f"【放置状态】自适应检验子任务 [{task_id}]，预期目标为仓库槽位 {place_pos}...")

                with self.model_lock:
                    results = predict_single_image1(
                        cv_image, self.model, min_area=min_area_val, conf_threshold=conf_thresh_val
                    )

                # 物理仓库槽位与四象限槽位 ID 映射关联
                target_slot_id_val = WAREHOUSE_PLACE_TO_SLOT.get(place_pos)

                success = False
                for obj in results:
                    center = obj['center']
                    cx, cy = center
                    if cx < div_x and cy < div_y:
                        obj_slot_id = 0
                    elif cx >= div_x and cy < div_y:
                        obj_slot_id = 1
                    elif cx < div_x and cy >= div_y:
                        obj_slot_id = 2
                    else:
                        obj_slot_id = 3

                    if target_slot_id_val is not None and obj_slot_id == target_slot_id_val:
                        success = True
                        break

                if success:
                    self.counter += 1
                    self.get_logger().info(f"【放置状态】子任务 [{task_id}] 放置验证成功！当前总计数值: {self.counter}")
                    self.last_verification_success = True  # 设置校验成功标志
                else:
                    self.get_logger().warn(f"【放置状态】未在预期象限（象限 ID: {target_slot_id_val}）检测到放置好的物体，验证失败。")
                    self.last_verification_success = False # 设置校验失败标志

                self.current_task_status = "VERIFIED"

        else:
            # ----------------- 空闲监控阶段：扫描分类区并决定塞入队列 -----------------
            if self.state != "IDLE":
                self.state = "IDLE"

            # =========================================================================
            # 核心机制：
            # 只要规划器自身处于非空闲的任务执行状态（如 PENDING, PICKING, PLACING, VERIFYING），
            # 就直接跳过新一轮的扫描与任务注入，防止多帧并发导致同一个任务被重复塞入队列。
            # =========================================================================
            if self.current_task_status != "IDLE":
                return

            # =========================================================================
            # 安全保护逻辑：
            # 只有当机械臂处于 OFFLINE, MAINTENANCE, RECOVERY 等真正的离线锁定状态下，
            # 才会因物理不安全而跳过扫描。在普通的 AVAILABLE 或 BUSY 下，规划器都允许扫描。
            # =========================================================================
            with self.status_lock:
                current_arm_status = self.latest_arm_status.strip().upper()

            if current_arm_status in ["OFFLINE", "MAINTENANCE", "RECOVERY"]:
                if self._frame_count % 60 == 0:
                    self.get_logger().info(
                        f"【扫描控制】机械臂处于锁定状态 [{self.latest_arm_status}]，跳过任务扫描。"
                    )
                return

            tasks = []
            if get_arm_tasks is not None:
                tasks = get_arm_tasks(self.arm_id)

            if not tasks:
                if self._frame_count % 30 == 0:
                    self.get_logger().info("【任务监控】未获取到有效的任务列表。")
                return

            # 过滤掉 active 为 false 的任务，只保留 active 为 true 的任务（未设置 active 字段的默认为 true）
            active_tasks = [t for t in tasks if t.get('active', True)]
            skipped_count = len(tasks) - len(active_tasks)
            if skipped_count > 0:
                skipped_ids = [t.get('task_id', 'unknown') for t in tasks if not t.get('active', True)]
                self.get_logger().info(f"【任务过滤】已跳过 {skipped_count} 个 inactive 任务: {skipped_ids}")
            tasks = active_tasks

            if not tasks:
                if self._frame_count % 30 == 0:
                    self.get_logger().info("【任务监控】所有任务均被标记为 inactive，无有效任务。")
                return

            # 检测任务链重置（任务配置变更时，清空已完成记录）
            current_task_ids = [t.get('task_id') for t in tasks if t.get('task_id') is not None]
            if self._last_task_ids != current_task_ids:
                self.get_logger().info("【任务监控】检测到任务配置更新或初始化，已清空已完成记录。")
                self.completed_task_ids.clear()
                self._last_task_ids = current_task_ids

            valid_tasks = [t for t in tasks if t.get('target_class_id') is not None]
            uncompleted_tasks = [t for t in valid_tasks if t.get('task_id') not in self.completed_task_ids]

            # =========================================================================
            # [修复点] 前置扫描与卡链提前容错重置机制：
            # 解决因少放置个别 yaml 里配了但实际没有的物体导致的全局死锁阻塞！
            # =========================================================================
            with self.model_lock:
                results = predict_single_image1(
                    cv_image, self.model, min_area=min_area_val, conf_threshold=conf_thresh_val
                )
            detected_classes = {int(obj['class_id']) for obj in results}

            if not uncompleted_tasks and valid_tasks:
                self.get_logger().info(
                    f"【任务重置】所有指定的 {len(valid_tasks)} 个任务已全部顺序执行完成。规划器已自动重置任务链，准备开启下一轮循环..."
                )
                self.completed_task_ids.clear()
                uncompleted_tasks = [t for t in valid_tasks]
            
            elif uncompleted_tasks and valid_tasks:
                # 判定是否存在无法匹配剩余任务，却能匹配已完成任务的情况，以防卡链死锁
                uncompleted_interest_classes = {int(t.get('target_class_id')) for t in uncompleted_tasks if t.get('target_class_id') is not None}
                has_uncompleted = any(c in uncompleted_interest_classes for c in detected_classes)
                
                completed_tasks = [t for t in valid_tasks if t.get('task_id') in self.completed_task_ids]
                completed_interest_classes = {int(t.get('target_class_id')) for t in completed_tasks if t.get('target_class_id') is not None}
                has_completed = any(c in completed_interest_classes for c in detected_classes)
                
                if has_completed and not has_uncompleted:
                    self.get_logger().warn(
                        "【容错跳转】检测到已完成任务的目标再次出现，且无当前等待中的任务目标！判定为新一轮投放，提前强行重置任务链！"
                    )
                    self.completed_task_ids.clear()
                    uncompleted_tasks = [t for t in valid_tasks]

            # 整理出所有感兴趣的未完成任务类别
            interest_classes = set()
            for t in uncompleted_tasks:
                c_id = t.get('target_class_id')
                if c_id is not None:
                    interest_classes.add(int(c_id))

            # 收集当前帧扫描到的所有目标位置 and 槽位
            grouped_detected = defaultdict(list)

            for idx, obj in enumerate(results):
                center = obj['center']
                detected_class_id = int(obj['class_id'])
                cx, cy = center

                # 判定当前物体处于分类区哪个槽位象限
                if cx < div_x and cy < div_y:
                    slot_id = 0  # TL -> Slot 1
                elif cx >= div_x and cy < div_y:
                    slot_id = 1  # TR -> Slot 2
                elif cx < div_x and cy >= div_y:
                    slot_id = 2  # BL -> Slot 3
                else:
                    slot_id = 3  # BR -> Slot 4

                if detected_class_id in interest_classes:
                    grouped_detected[detected_class_id].append({
                        'center': (cx, cy),
                        'slot_id': slot_id
                    })

            # =========================================================================
            # 相同物体时的象限优先级排序
            # =========================================================================
            slot_priorities = self.get_parameter('slot_priority').value
            for c_id in grouped_detected:
                grouped_detected[c_id].sort(key=lambda x: slot_priorities[x['slot_id']])

            # =========================================================================
            # 2. 依次遍历未完成任务列表，将检测到的现货进行配对
            # =========================================================================
            class_ptr = defaultdict(int)
            tasks_to_queue = []

            for task in uncompleted_tasks:
                t_class_id = task.get('target_class_id')
                if t_class_id is not None:
                    t_class_id = int(t_class_id)
                    
                    if t_class_id in grouped_detected:
                        ptr = class_ptr[t_class_id]
                        detected_list = grouped_detected[t_class_id]
                        
                        # 如果还有符合当前类别的空闲现货，将其配对到此任务
                        if ptr < len(detected_list):
                            target_info = detected_list[ptr]
                            cx, cy = target_info['center']
                            
                            task['position'] = [float(cx), float(cy), 0.0]
                            task['_temp_target_info'] = target_info  # 绑定临时的匹配信息
                            tasks_to_queue.append(task)
                            
                            class_ptr[t_class_id] += 1  # 指针后移，该现货已被消费

            # 如果发现了可执行的任务，一次性按顺序全部推入后台执行队列
            if tasks_to_queue:
                self.get_logger().info(f"【队列注入】本次检测共发现 {len(tasks_to_queue)} 个可执行任务，正在有序加入队列...")

                for task in tasks_to_queue:
                    task_id = task.get('task_id')
                    t_class_id = int(task.get('target_class_id'))
                    target_info = task['_temp_target_info']
                    cx, cy = target_info['center']
                    target_slot_id = target_info['slot_id']

                    # 标注调试画面
                    cv2.circle(frame, (int(cx), int(cy)), 8, (0, 255, 255), -1)
                    cv2.putText(
                        frame, 
                        f"Queued: {task_id} (Slot {target_slot_id + 1})", 
                        (int(cx) + 10, int(cy) - 10), 
                        font, 0.6, (0, 255, 255), 2, cv2.LINE_AA
                    )

                    pick_position = target_slot_id + self.slot_cmd_offset
                    place_position = int(task.get('target_place', 5))

                    # 注入后台队列并附带任务体，支持队列串行处理
                    self.task_queue.put((pick_position, place_position, True, task))
                    self.get_logger().info(f"  -> 子任务 [{task_id}] (类别 {t_class_id}) 塞入队列: 槽 {pick_position} -> 仓 {place_position}")

                # 发布注入了扫描坐标的任务配置大包
                task_msg = String()
                task_msg.data = json.dumps(tasks)
                self.task_command_pub.publish(task_msg)

                # 改变机械臂状态为 "BUSY" (对应代号 "5")
                arm_status_msg = String()
                arm_status_msg.data = "5"
                self.arm_status_control_pub.publish(arm_status_msg)

                # 将状态标识改变为 PENDING 和 PICKING，避免下一帧图像重复塞入同一批队列
                self.current_task_status = "PENDING"
                self.state = "PICKING"

        # 发布带有象限以及调试标注的压缩图像 (增加 rclpy.ok() 判定，使退出时更优雅)
        if rclpy.ok():
            try:
                _, encoded_img = cv2.imencode('.jpg', frame)
                debug_msg = CompressedImage()
                debug_msg.header = msg.header
                debug_msg.format = "jpeg"
                debug_msg.data = encoded_img.tobytes()
                self.debug_image_pub.publish(debug_msg)
            except Exception as e:
                # 仅在上下文有效时记录错误，防止 ctrl+C 退出时打印多余的 traceback
                if rclpy.ok():
                    self.get_logger().error(f"发布调试标注图像失败: {e}")


def main(args=None):
    rclpy.init(args=args)

    user_arm_id = None
    if sys.stdin.isatty():
        try:
            print("\n==================================================")
            user_input = input("请输入机械臂的名字 (直接回车将使用默认值 'arm_default'): ").strip()
            print("==================================================\n")
            if user_input:
                user_arm_id = user_input
        except (KeyboardInterrupt, EOFError):
            pass

    coordinator_node = PlanningCoordinatorNode(arm_id=user_arm_id)

    # 引用多线程执行器以解决 Action 调度和回调并行冲突问题
    executor = MultiThreadedExecutor()
    executor.add_node(coordinator_node)

    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        coordinator_node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()