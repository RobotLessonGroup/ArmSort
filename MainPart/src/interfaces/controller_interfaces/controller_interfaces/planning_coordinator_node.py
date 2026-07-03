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

# ROS 2 Action、Executor 及并发回调组
from rclpy.action import ActionClient
from rclpy.executors import MultiThreadedExecutor
# 核心修改：引入互斥回调组，确保图像接收不产生并发冲突
from rclpy.callback_groups import ReentrantCallbackGroup, MutuallyExclusiveCallbackGroup
from arm_interfaces.action import ArmCommand 
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy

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
        # 用于发布绘制了 4 个象限和检测结果的调试图像发布者
        self.debug_image_pub = self.create_publisher(
            CompressedImage, f'/{self.arm_id}/annotated_image/compressed', 10
        )
        self.get_logger().info(f"已动态绑定机械臂状态控制通道: /{self.arm_id}/arm_status_control")
        self.get_logger().info(f"已创建调试图像发布通道: /{self.arm_id}/annotated_image/compressed")

        # 11. 开启后台队列工作线程
        self.worker_thread = threading.Thread(target=self._queue_worker, daemon=True)
        self.worker_thread.start()

        self.get_logger().info("PlanningCoordinatorNode 初始化完成。")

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

    def send_action_goal_sync(self, cmd_id):
        """
        同步发送 Action 运动目标（会挂起当前后台线程直到机械臂运动完成，不影响 ROS2 主流转）
        """
        event = threading.Event()
        success = False

        def goal_response_callback(future):
            nonlocal success
            goal_handle = future.result()
            if not goal_handle.accepted:
                self.get_logger().warn(f"[{self.arm_id}] 任务目标被服务端拒绝！")
                event.set()
                return
            self.get_logger().info(f"[{self.arm_id}] 任务目标已被接受，正在执行...")
            get_result_future = goal_handle.get_result_async()
            get_result_future.add_done_callback(get_result_callback)

        def get_result_callback(future):
            nonlocal success
            try:
                result = future.result().result
                success = result.success
                self.get_logger().info(f"[{self.arm_id} 执行结束] 结果: {success}, 错误码: {result.error_code}")
            except Exception as e:
                self.get_logger().error(f"[{self.arm_id}] 获取 Action 执行结果失败: {e}")
            event.set()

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
        while rclpy.ok():
            try:
                # 阻塞式从队列中获取任务，超时设为 1 秒以便能够正确响应节点关闭
                task_data = self.task_queue.get(timeout=1.0)
            except queue.Empty:
                continue

            # 解包：增加传入任务本身的字典数据，使工作线程在流转时明确感知当前操作的具体任务属性
            pick_pos, place_pos, is_visual_trigger, task_dict = task_data
            self.active_running_task = task_dict
            
            # ----------------- 步骤前延时 -----------------
            if is_visual_trigger:
                self.get_logger().info(f"【队列处理】检测到视觉触发任务 [{task_dict.get('task_id')}]，延迟 2.0 秒以确保底层完全接收并解析坐标...")
                time.sleep(2.0)
                self.current_task_status = "PICKING"  # 进入拾取动作阶段

            self.get_logger().info(f"【队列处理】开始执行：抓取位 {pick_pos} -> 放置位 {place_pos}")

            # ----------------- 状态校验机制 -----------------
            # 在执行具体的抓取动作（第一步）前，检查机械臂当前的运行状态。
            # 允许在 AVAILABLE 或 BUSY 状态下运行抓取（因为任务一旦注入，规划器就会主动将状态切为 BUSY）。
            # 如果是 OFFLINE、MAINTENANCE 或 RECOVERY 则挂起并等待。
            last_log_time = 0.0
            while rclpy.ok():
                with self.status_lock:
                    current_status = self.latest_arm_status.strip().upper()
                
                if current_status in ["AVAILABLE", "BUSY"]:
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

            # ----------------- 步骤 1：特定位置抓起 -----------------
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
            self.get_logger().info(f"【队列处理】第二步：执行放置位置 {place_pos}")
            success_place = self.send_action_goal_sync(place_pos)
            if not success_place:
                self.get_logger().warn(f"【队列处理】第二步放置执行未报告成功。")

            # 放完后原地等待 3 秒
            self.get_logger().info("【队列处理】第二步动作完成，等待...")
            time.sleep(3.0)

            # ----------------- 放置检验 -----------------
            if is_visual_trigger:
                self.current_task_status = "VERIFYING"
                self.get_logger().info("【队列处理】已触发放置校验，等待图像流进行自适应位置确认...")
                
                # 阻塞等待图像回调将状态置为 "VERIFIED"
                start_time = time.time()
                while self.current_task_status == "VERIFYING" and (time.time() - start_time) < 5.0:
                    time.sleep(0.1)
                
                if self.current_task_status == "VERIFYING":
                    self.get_logger().warn("【队列处理】放置校验超时（未能在 5.0 秒内获取到验证反馈），强制继续回位动作。")
                else:
                    self.get_logger().info("【队列处理】自适应放置校验处理完成，继续执行回位。")

            # ----------------- 步骤 3：返回初始位置 -----------------
            self.get_logger().info(f"【队列处理】第三步：执行返回初始位置以移开机械臂 (CMD: {self.home_cmd_id})")
            success_home = self.send_action_goal_sync(self.home_cmd_id)
            if not success_home:
                self.get_logger().warn(f"【队列处理】第三步返回初始位置执行未报告成功。")

            # 等待机械臂完全回位，彻底离开相机对仓库的视野
            self.get_logger().info("【队列处理】第三步动作完成，等待以确保机械臂完全离开视野...")
            time.sleep(3.0)

            if is_visual_trigger:
                self.current_task_status = "COMPLETED"

            self.get_logger().info(f"【队列处理】子任务 [{task_dict.get('task_id')}] 抓放、回位流程结束。")
            self.task_queue.task_done()
            self.active_running_task = None  # 置空

    def external_command_callback(self, msg):
        """
        处理来自外部话题指令
        """
        raw_data = msg.data.strip()
        if not raw_data:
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
                self.get_logger().warn(f"【外部指令忽略】格式错误: '{raw_data}'，期望格式为: '抓取位 放置位'")
        except Exception as e:
            self.get_logger().error(f"【外部指令解析失败】: {e}")

    def is_in_target_place(self, slot_id, detected_class_id, tasks):
        """
        自适应检测。基于任务中的放置目的地（target_place），判断当前检测到的物体是否已经正确放置在该位置。
        这避免了对于特定物体在 1, 2, 3, 4 初始槽位上的硬编码映射。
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

        # 定期发布系统状态
        status_msg = String()
        status_msg.data = f"State: {self.state}, Counter: {self.counter}, QueueSize: {self.task_queue.qsize()}"
        self.status_pub.publish(status_msg)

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
                else:
                    self.get_logger().warn(f"【放置状态】未在预期象限（象限 ID: {target_slot_id_val}）检测到放置好的物体，验证失败。")

                self.current_task_status = "VERIFIED"

            elif self.current_task_status == "COMPLETED":
                # 单个子任务在队列中执行完成，将其记为已完成
                self.completed_task_ids.add(task_id)
                self.get_logger().info(f"【任务完成】子任务 [{task_id}] 的三步抓放流程执行完毕，已记录。")
                
                # 重置内部工作状态，准备交由下一帧的 IDLE 逻辑检查队列状态
                self.current_task_status = "IDLE"
                self.state = "IDLE"

                # =========================================================================
                # 核心安全性修正：
                # 只有当机械臂当前状态确实为 BUSY 时，才允许通过发布重置信号 "1" 将其切回 AVAILABLE。
                # 如果用户在任务执行期间，手动将状态切为了 MAINTENANCE、OFFLINE、RECOVERY，
                # 规划器绝对不能主动用 "1" (ONLINE) 强制覆盖和篡改它！这保障了底层锁定的安全性。
                # =========================================================================
                with self.status_lock:
                    current_status = self.latest_arm_status.strip().upper()

                if current_status == "BUSY":
                    arm_status_msg = String()
                    arm_status_msg.data = "1"
                    self.arm_status_control_pub.publish(arm_status_msg)
                    self.get_logger().info("【任务完成】当前处于 BUSY 状态，规划器已自动重置机械臂为 AVAILABLE。")
                else:
                    self.get_logger().warn(
                        f"【任务完成】检测到当前机械臂处于非 BUSY 状态 (当前状态为: [{self.latest_arm_status}])，规划器放弃发布 AVAILABLE 重置信号，以防篡改安全锁定状态。"
                    )

        else:
            # ----------------- 空闲监控阶段：扫描分类区并决定塞入队列 -----------------
            if self.state != "IDLE":
                self.state = "IDLE"

            # =========================================================================
            # 新增保护逻辑：仅在机械臂状态为 AVAILABLE 时，才允许启动新一轮的目标扫描与任务注入。
            # 这能防止当处于 MAINTENANCE、OFFLINE、RECOVERY 或 BUSY 状态时，视觉算法
            # 误触发新任务并强制将状态覆盖为 BUSY（代号 "5"）。
            # =========================================================================
            with self.status_lock:
                current_arm_status = self.latest_arm_status.strip().upper()

            if current_arm_status != "AVAILABLE":
                if self._frame_count % 60 == 0:
                    self.get_logger().info(
                        f"【扫描控制】机械臂状态当前为 [{self.latest_arm_status}]，暂不符合执行条件 (需为 AVAILABLE)，跳过任务扫描。"
                    )
                return

            tasks = []
            if get_arm_tasks is not None:
                tasks = get_arm_tasks(self.arm_id)

            if not tasks:
                if self._frame_count % 30 == 0:
                    self.get_logger().info("【任务监控】未获取到有效的任务列表。")
                return

            # 检测任务链重置（任务配置变更时，清空已完成记录）
            current_task_ids = [t.get('task_id') for t in tasks if t.get('task_id') is not None]
            if self._last_task_ids != current_task_ids:
                self.get_logger().info("【任务监控】检测到任务配置更新或初始化，已清空已完成记录。")
                self.completed_task_ids.clear()
                self._last_task_ids = current_task_ids

            # 筛选出当前还未被执行的子任务
            uncompleted_tasks = [t for t in tasks if t.get('task_id') not in self.completed_task_ids]

            if not uncompleted_tasks:
                if self._frame_count % 60 == 0:
                    self.get_logger().info(f"【任务监控】所有指定的 {len(tasks)} 个任务已全部顺序执行完成。")
                return

            # 1. 扫描分类区的所有任务目标并记录下来 (一帧扫描即可，不漏过任何现有的目标)
            with self.model_lock:
                results = predict_single_image1(
                    cv_image, self.model, min_area=min_area_val, conf_threshold=conf_thresh_val
                )

            # 整理出未完成任务内感兴趣的所有目标类别
            interest_classes = {}
            for t in uncompleted_tasks:
                c_id = t.get('target_class_id')
                if c_id is not None:
                    interest_classes[int(c_id)] = t

            # 记录当前帧扫描到的所有目标位置和槽位，格式为 {class_id: {center: (cx, cy), slot_id: slot_id}}
            detected_targets = {}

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

                # 如果检测到的物体类别属于未完成的目标，记录下来
                if detected_class_id in interest_classes:
                    detected_targets[detected_class_id] = {
                        'center': (cx, cy),
                        'slot_id': slot_id
                    }
                    if self._frame_count % 30 == 0:
                        self.get_logger().info(
                            f"【扫描记录】检测到潜在任务目标: 类别 {detected_class_id} 处于槽位 {slot_id + 1}，坐标: ({cx:.1f}, {cy:.1f})"
                        )

            # 2. 将扫描到的所有匹配坐标，批量写入/注入 to tasks 列表中
            for task in tasks:
                t_class_id = task.get('target_class_id')
                if t_class_id is not None:
                    t_class_id = int(t_class_id)
                    if t_class_id in detected_targets:
                        cx, cy = detected_targets[t_class_id]['center']
                        task['position'] = [float(cx), float(cy), 0.0]

            # 3. 按照 current_task_index（即 YAML 任务链里的默认物理顺序）筛选出有现货的待执行任务
            # 只要这个任务目标的类别被 YOLO 检测到了，就按其顺序放入任务入队列表，没必要凑齐所有目标！
            tasks_to_queue = []
            for task in uncompleted_tasks:
                t_class_id = task.get('target_class_id')
                if t_class_id is not None:
                    t_class_id = int(t_class_id)
                    if t_class_id in detected_targets:
                        tasks_to_queue.append(task)

            # 4. 如果发现了可执行的任务，一次性按顺序全部推入后台执行队列，实现“一次检测，直接流转”
            if tasks_to_queue:
                self.get_logger().info(f"【队列注入】本次检测共发现 {len(tasks_to_queue)} 个可执行任务，正在有序加入队列...")

                for task in tasks_to_queue:
                    task_id = task.get('task_id')
                    t_class_id = int(task.get('target_class_id'))
                    target_info = detected_targets[t_class_id]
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