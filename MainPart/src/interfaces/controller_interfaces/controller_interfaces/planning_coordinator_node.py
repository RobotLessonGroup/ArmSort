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
        
        # 3. 状态机控制变量
        self.state = "IDLE"  # 可选状态: "IDLE" (初始状态), "PICKING" (拾取), "PLACING" (放置)
        self.counter = 0
        self.warehouse_roi = [800, 100, 1200, 500]  # 默认仓库位 ROI 区间 (已由自适应象限校验代替，保留以兼容)
        self._frame_count = 0  # 接收帧计数，用于周期性心跳日志

        # 4. 声明与初始化参数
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

        # 5. 初始化 Action 客户端
        action_topic = f'/{self.arm_id}/execute_arm_motion'
        self.get_logger().info(f'正在创建并注册动作客户端，话题为: {action_topic}')
        self.action_client = ActionClient(
            self, 
            ArmCommand, 
            action_topic, 
            callback_group=self.callback_group
        )

        # 6. 初始化 YOLO 模型 (自动加载 ~/.smartarm/config.yml)
        try:
            self.model = load_model()
        except Exception as e:
            self.get_logger().error(f"YOLO 模型加载失败: {e}")
            raise e

        # 7. 自动构建对应的压缩图像订阅话题并绑定到【互斥回调组】中
        self.topic_name = f'/{self.arm_id}/image_raw/compressed'
        self.subscription = self.create_subscription(
            CompressedImage, 
            self.topic_name, 
            self.image_callback, 
            10,
            callback_group=self.image_callback_group
        )
        self.get_logger().info(f'已订阅压缩图像话题: {self.topic_name}')

        # 8. 外部指令订阅接口 (用于在机械臂动作时，将其他指令安全加入队列)
        self.cmd_sub = self.create_subscription(
            String,
            f'/{self.arm_id}/coordinator_command',
            self.external_command_callback,
            10,
            callback_group=self.callback_group
        )
        self.get_logger().info(f'已创建外部协调指令接收话题: /{self.arm_id}/coordinator_command')

        # 9. 创建发布者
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

        # 10. 开启后台队列工作线程
        self.worker_thread = threading.Thread(target=self._queue_worker, daemon=True)
        self.worker_thread.start()

        self.get_logger().info("PlanningCoordinatorNode 初始化完成。")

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
                task = self.task_queue.get(timeout=1.0)
            except queue.Empty:
                continue

            pick_pos, place_pos, is_visual_trigger = task
            
            # ----------------- 步骤前延时 -----------------
            if is_visual_trigger:
                self.get_logger().info("【队列处理】检测到视觉触发任务，延迟 2.0 秒以确保底层完全接收并解析坐标...")
                time.sleep(2.0)
                self.current_task_status = "PICKING"  # 进入拾取动作阶段

            self.get_logger().info(f"【队列处理】开始执行：抓取位 {pick_pos} -> 放置位 {place_pos}")

            # ----------------- 步骤 1：特定位置抓起 -----------------
            self.get_logger().info(f"【队列处理】第一步：执行抓取位置 {pick_pos}")
            success_pick = self.send_action_goal_sync(pick_pos)
            if not success_pick:
                self.get_logger().warn(f"【队列处理】第一步抓取执行未报告成功，仍将等待并继续下一步动作。")

            # 抓完后原地等待 8 秒
            self.get_logger().info("【队列处理】第一步动作完成，等待 8 秒...")
            time.sleep(3.0)

            # 第一阶段拾取完成，准备转换状态进行第二阶段放置
            if is_visual_trigger:
                self.current_task_status = "PLACING"  # 告知状态机开始进入放置阶段

            # ----------------- 步骤 2：特定位置放置 -----------------
            self.get_logger().info(f"【队列处理】第二步：执行放置位置 {place_pos}")
            success_place = self.send_action_goal_sync(place_pos)
            if not success_place:
                self.get_logger().warn(f"【队列处理】第二步放置执行未报告成功。")

            # 放完后原地等待 8 秒
            self.get_logger().info("【队列处理】第二步动作完成，等待 8 秒...")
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
            self.get_logger().info("【队列处理】第三步动作完成，等待 8 秒以确保机械臂完全离开视野...")
            time.sleep(3.0)

            if is_visual_trigger:
                self.current_task_status = "COMPLETED"

            self.get_logger().info("【队列处理】三步抓放、回位及延时流程完全执行结束。")
            self.task_queue.task_done()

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

                self.task_queue.put((pick_cmd, place_cmd, False))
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
        if self._frame_count % 30 == 0:
            self.get_logger().info(f"【调试】接收并处理了 {self._frame_count} 帧压缩图像，当前工作状态: {self.state}")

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
        color = (0, 0, 255)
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
        if self.state == "IDLE":
            tasks = []
            if get_arm_tasks is not None:
                tasks = get_arm_tasks(self.arm_id)

            target_class_ids = set()
            if tasks:
                for task in tasks:
                    class_id = task.get('target_class_id')
                    if class_id is not None:
                        target_class_ids.add(int(class_id))

            # 初始检测：使用线程锁保护 YOLO 推理
            with self.model_lock:
                results = predict_single_image1(
                    cv_image, self.model, min_area=min_area_val, conf_threshold=conf_thresh_val
                )

            if results and self._frame_count % 30 == 0:
                self.get_logger().info(f"【初始状态-诊断】检测到 {len(results)} 个潜在目标。匹配规则中...")

            target_obj = None
            matching_task = None
            target_slot_id = None
            
            for idx, obj in enumerate(results):
                center = obj['center']
                detected_class_id = int(obj['class_id'])

                box = obj.get('box', [0, 0, 0, 0])
                obj_area = (box[2] - box[0]) * (box[3] - box[1])

                # 使用分界中心线判定当前物体的象限槽位
                cx, cy = center
                if cx < div_x and cy < div_y:
                    slot_id = 0  # 左上 -> 对应槽位 1
                elif cx >= div_x and cy < div_y:
                    slot_id = 1  # 右上 -> 对应槽位 2
                elif cx < div_x and cy >= div_y:
                    slot_id = 2  # 左下 -> 对应槽位 3
                else:
                    slot_id = 3  # 右下 -> 对应槽位 4

                if self._frame_count % 30 == 0:
                    self.get_logger().info(
                        f"  -> [物体 {idx}] 类别ID: {detected_class_id}, 面积: {obj_area:.1f}, "
                        f"中心: ({cx:.1f}, {cy:.1f}), 处于槽位: {slot_id + 1}"
                    )

                # =========================================================================
                # 修复核心 bug：
                # 在 IDLE 状态下，相机看的是分类区（1~4 号槽），这里的物体是等待分类的。
                # 即使物体和待存放槽位恰好共享同一个象限（如分类区槽位 4 与仓库 5 都是右下象限），
                # 也绝不能触发 is_in_target_place 过滤，否则会导致特定槽位的物体直接被漏抓。
                # =========================================================================
                # 【已移除：if self.is_in_target_place(slot_id, detected_class_id, tasks) 逻辑】

                # 严格根据类别进行匹配，确保 target_class_ids 校验正确
                is_match = not target_class_ids or (detected_class_id in target_class_ids)
                if is_match:
                    target_obj = obj
                    target_slot_id = slot_id
                    
                    if tasks:
                        for task in tasks:
                            t_class_id = task.get('target_class_id')
                            if t_class_id is not None:
                                t_class_id_val = int(t_class_id)
                                # 精准比对类别 ID，不与 slot_id 混淆
                                if t_class_id_val == detected_class_id:
                                    matching_task = task
                                    break
                    break

            if target_obj:
                cx, cy = target_obj['center']
                detected_class_id = int(target_obj['class_id'])

                self.get_logger().info(
                    f"【初始状态】触发抓取！检测到目标 (类别ID: {detected_class_id})，坐标: ({cx:.1f}, {cy:.1f})，处于槽位 [Slot {target_slot_id + 1}]。"
                )

                # 标注目标中心点
                cv2.circle(frame, (int(cx), int(cy)), 8, (0, 255, 255), -1)
                cv2.putText(
                    frame, 
                    f"Target (Slot {target_slot_id + 1})", 
                    (int(cx) + 10, int(cy) - 10), 
                    font, 0.6, (0, 255, 255), 2, cv2.LINE_AA
                )

                # 任务位置信息注入
                if not tasks:
                    tasks = [
                        {
                            'task_id': 'default_001', 
                            'action': 'pick', 
                            'position': [float(cx), float(cy), 0.0],
                            'speed': 50
                        }
                    ]
                else:
                    self.get_logger().info(f"成功加载任务链，共包含 {len(tasks)} 条动作。")
                    for task in tasks:
                        if task.get('action') in ['pick', 'grab'] and 'position' not in task:
                            t_class_id = task.get('target_class_id')
                            if t_class_id is None:
                                task['position'] = [float(cx), float(cy), 0.0]
                            else:
                                t_class_id_val = int(t_class_id)
                                if t_class_id_val == detected_class_id:
                                    task['position'] = [float(cx), float(cy), 0.0]
                                    self.get_logger().info(f"已向任务 [{task.get('task_id')}] 注入当前坐标。")

                # 发布任务配置与位置
                task_msg = String()
                task_msg.data = json.dumps(tasks)
                self.task_command_pub.publish(task_msg)

                # 改变机械臂状态为 "BUSY" (对应代号 "5")
                arm_status_msg = String()
                arm_status_msg.data = "5"
                self.arm_status_control_pub.publish(arm_status_msg)

                cmd_msg = Point()
                cmd_msg.x = float(cx)
                cmd_msg.y = float(cy)
                cmd_msg.z = 0.0
                self.command_pub.publish(cmd_msg)

                # 抓取和放置动作位置计算
                pick_position = target_slot_id + self.slot_cmd_offset
                place_position = None
                if matching_task and 'target_place' in matching_task:
                    try:
                        place_position = int(matching_task['target_place'])
                    except (ValueError, TypeError):
                        pass

                # 放置目的地纯由 target_place 决定，移除与 pick_position + 4 的强绑定
                if place_position is None:
                    self.get_logger().warn("【提示】未能从当前匹配的任务中解析出放置位置 'target_place'，将默认放置到位置码 5。")
                    place_position = 5

                # 记录当前执行任务的放置目的仓库槽位号，用于精确验证
                self.active_place_position = place_position

                # 加入安全执行队列，切换状态机为拾取状态 (PICKING)
                self.current_task_status = "PENDING"
                self.task_queue.put((pick_position, place_position, True))
                self.state = "PICKING"
                self.get_logger().info(f"【初始状态】成功将动作加入队列：抓取 Slot {pick_position} -> 放置 Warehouse {place_position}")

        elif self.state == "PICKING":
            if self.current_task_status == "PLACING":
                self.state = "PLACING"
                self.get_logger().info("【拾取状态】检测到拾取第一步动作已结束，状态机已转移至 -> 放置状态 (PLACING)")

        elif self.state == "PLACING":
            if self.current_task_status == "VERIFYING":
                self.get_logger().info(f"【放置状态】开始自适应检测，预期存放目标为仓库槽位 {self.active_place_position}...")

                with self.model_lock:
                    results = predict_single_image1(
                        cv_image, self.model, min_area=min_area_val, conf_threshold=conf_thresh_val
                    )

                # 物理仓库槽位与四象限槽位 ID 映射关联
                target_slot_id_val = WAREHOUSE_PLACE_TO_SLOT.get(self.active_place_position)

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

                    # 自适应检测当前检测出的物品象限是否正是它应该去往的仓库象限
                    if target_slot_id_val is not None:
                        if obj_slot_id == target_slot_id_val:
                            success = True
                            break

                if success:
                    self.counter += 1
                    self.get_logger().info(f"【放置状态】验证成功！物品已放置在目的象限槽位，当前计数值: {self.counter}")
                else:
                    self.get_logger().warn(f"【放置状态】未在预期象限（象限 ID: {target_slot_id_val}）检测到放置好的物体，验证失败。")

                self.current_task_status = "VERIFIED"

            elif self.current_task_status == "COMPLETED":
                # 重置机械臂状态为 "ONLINE" (对应代号 "1")
                arm_status_msg = String()
                arm_status_msg.data = "1"
                self.arm_status_control_pub.publish(arm_status_msg)
                
                # 重置内部变量，返回初始状态
                self.current_task_status = "IDLE"
                self.state = "IDLE"
                self.get_logger().info("【放置状态】动作流结束，状态机已重置回到 -> 初始状态 (IDLE)")

        # 发布带有象限以及调试标注的压缩图像
        try:
            _, encoded_img = cv2.imencode('.jpg', frame)
            debug_msg = CompressedImage()
            debug_msg.header = msg.header
            debug_msg.format = "jpeg"
            debug_msg.data = encoded_img.tobytes()
            self.debug_image_pub.publish(debug_msg)
        except Exception as e:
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