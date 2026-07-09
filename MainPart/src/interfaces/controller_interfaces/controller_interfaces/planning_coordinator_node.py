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
WAREHOUSE_PLACE_TO_SLOT = {
    8: 0,  # 仓库槽位 8 处于左上象限 (TL)
    7: 1,  # 仓库槽位 7 处于右上象限 (TR)
    6: 2,  # 仓库槽位 6 处于左下象限 (BL)
    5: 3   # 仓库槽位 5 处于右下象限 (BR)
}


class PlanningCoordinatorNode(Node):

    def __init__(self, arm_id=None):
        super().__init__('planning_coordinator_node')

        self.callback_group = ReentrantCallbackGroup()
        self.image_callback_group = MutuallyExclusiveCallbackGroup()

        # 线程安全锁与任务队列初始化
        self.model_lock = threading.Lock()
        self.task_queue = queue.Queue()
        self.current_task_status = "IDLE"  # "IDLE", "PENDING", "PICKING", "PLACING", "VERIFYING", "VERIFIED"
        self.active_place_position = None  
        self.stop_mode = False             
        self.last_verification_success = False  
        
        # 动态任务队列状态跟踪变量（彻底弃用 completed_task_ids，实现规则常驻）
        self.active_running_task = None    
        self._last_task_ids = []           

        self.state = "IDLE" 
        self.counter = 0
        self.warehouse_roi = [800, 100, 1200, 500]  
        self._frame_count = 0  

        self.declare_parameter('warehouse_roi', [800, 100, 1200, 500])
        self.warehouse_roi = self.get_parameter('warehouse_roi').value

        self.declare_parameter('slot_divider_x', 250)
        self.declare_parameter('slot_divider_y', 235)
        self.declare_parameter('slot_cmd_offset', 1)
        self.slot_cmd_offset = self.get_parameter('slot_cmd_offset').value

        self.declare_parameter('min_area', 5000) 
        self.declare_parameter('conf_threshold', 0.75)
        self.declare_parameter('home_cmd_id', 0)
        self.home_cmd_id = self.get_parameter('home_cmd_id').value
        self.declare_parameter('slot_priority', [1, 2, 3, 4])

        if arm_id:
            self.arm_id = arm_id
        else:
            self.declare_parameter('arm_id', 'arm_default')
            self.arm_id = self.get_parameter('arm_id').get_parameter_value().string_value

        action_topic = f'/{self.arm_id}/execute_arm_motion'
        self.get_logger().info(f'正在创建并注册动作客户端，话题为: {action_topic}')
        self.action_client = ActionClient(
            self, 
            ArmCommand, 
            action_topic, 
            callback_group=self.callback_group
        )

        try:
            self.model = load_model()
        except Exception as e:
            self.get_logger().error(f"YOLO 模型加载失败: {e}")
            raise e

        self.topic_name = f'/{self.arm_id}/image_raw/compressed'
        self.subscription = self.create_subscription(
            CompressedImage, 
            self.topic_name, 
            self.image_callback, 
            10,
            callback_group=self.image_callback_group
        )
        self.get_logger().info(f'已订阅压缩图像话题: {self.topic_name}')

        self.cmd_sub = self.create_subscription(
            String,
            f'/{self.arm_id}/coordinator_command',
            self.external_command_callback,
            10,
            callback_group=self.callback_group
        )
        
        self.status_lock = threading.Lock()
        self.latest_arm_status = "OFFLINE"

        compat_qos = QoSProfile(
            depth=10,
            reliability=ReliabilityPolicy.BEST_EFFORT, 
            durability=DurabilityPolicy.VOLATILE       
        )

        self.arm_status_sub = self.create_subscription(
            String,
            f'/{self.arm_id}/arm_status',
            self.arm_status_callback,
            compat_qos,
            callback_group=self.callback_group
        )
        
        self.command_pub = self.create_publisher(Point, f'/{self.arm_id}/grab_command', 10)
        self.task_command_pub = self.create_publisher(String, f'/{self.arm_id}/task_command', 10)
        self.status_pub = self.create_publisher(String, '/planning/coordinator_status', 10)
        self.arm_status_control_pub = self.create_publisher(String, f'/{self.arm_id}/arm_status_control', 10)
        self.debug_image_pub = self.create_publisher(CompressedImage, f'/{self.arm_id}/annotated_image/compressed', 10)

        self.arm_status_control_sub = self.create_subscription(
            String,
            f'/{self.arm_id}/arm_status_control',
            self.arm_status_control_callback,
            10,
            callback_group=self.callback_group
        )

        self.stat_client = self.create_client(
            AddClassCount,
            f'/{self.arm_id}/add_class_count',
            callback_group=self.callback_group
        )

        self.worker_thread = threading.Thread(target=self._queue_worker, daemon=True)
        self.worker_thread.start()

        self.get_logger().info("PlanningCoordinatorNode 初始化完成。")

    @property
    def is_stopped(self):
        with self.status_lock:
            status_upper = self.latest_arm_status.strip().upper()
        return self.stop_mode or (status_upper in ["STOP", "STOPPED", "ESTOP"])

    def wait_if_stopped(self):
        last_log_time = 0.0
        while rclpy.ok() and self.is_stopped:
            now = time.time()
            if now - last_log_time >= 3.0:
                self.get_logger().warn("【流程挂起】当前规划器处于 STOP 状态/模式中，所有动作已挂起，正在等待恢复指令...")
                last_log_time = now
            time.sleep(0.2)

    def _clear_and_reset_coordinator(self):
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
        status_received = msg.data.strip()
        with self.status_lock:
            old_status = self.latest_arm_status
            self.latest_arm_status = status_received
        
        if status_received != old_status:
            self.get_logger().info(f"【状态订阅调试】收到状态更新: 从 '{old_status}' 变更为 '{status_received}'")

        if status_received.strip().upper() in ["STOP", "STOPPED", "ESTOP"]:
            self._clear_and_reset_coordinator()

    def arm_status_control_callback(self, msg):
        cmd_received = msg.data.strip()
        cmd_upper = cmd_received.upper()

        if cmd_upper in ["STOP", "ESTOP"]:
            if not self.stop_mode:
                self.stop_mode = True
                self.get_logger().warn(f"【控制信号响应】检测到被变更为 '{cmd_received}'！进入 STOP 模式。")
                self._clear_and_reset_coordinator()
        elif cmd_upper in ["1", "AVAILABLE", "START", "RESUME", "ONLINE"]:
            if self.stop_mode:
                self.stop_mode = False
                self.get_logger().info(f"【控制信号响应】检测到恢复为 '{cmd_received}'！已退出 STOP 模式。")

    def call_add_class_count_sync(self, class_id, increment=1):
        if not self.stat_client.wait_for_service(timeout_sec=2.0):
            self.get_logger().warn("【统计客户端】未检测到统计服务上线，跳过计数累加。")
            return False

        req = AddClassCount.Request()
        req.class_id = int(class_id)
        req.increment = int(increment)
        future = self.stat_client.call_async(req)

        while rclpy.ok() and not future.done():
            time.sleep(0.1)

        try:
            res = future.result()
            self.get_logger().info(f"【统计客户端反馈】成功！类别 {class_id} 的最新累加值为: {res.current_count}")
            return True
        except Exception as e:
            self.get_logger().error(f"【统计客户端失败】调用异常: {e}")
            return False

    def send_action_goal_sync(self, cmd_id):
        if self.is_stopped:
            self.get_logger().warn(f"【动作控制拒绝】处于 STOP 模式，拒绝动作 {cmd_id}！")
            return False

        event = threading.Event()
        success = False

        def goal_response_callback(future):
            nonlocal success
            try:
                goal_handle = future.result()
                if not goal_handle.accepted:
                    self.get_logger().warn(f"[{self.arm_id}] 任务目标被拒绝！")
                    event.set()
                    return
                get_result_future = goal_handle.get_result_async()
                get_result_future.add_done_callback(get_result_callback)
            except Exception as e:
                self.get_logger().error(f"[{self.arm_id}] 请求动作异常: {e}")
                event.set() 

        def get_result_callback(future):
            nonlocal success
            try:
                result = future.result().result
                success = result.success
            except Exception as e:
                self.get_logger().error(f"[{self.arm_id}] Action 执行结果获取失败: {e}")
            finally:
                event.set() 

        goal_msg = ArmCommand.Goal()
        goal_msg.command = int(cmd_id)

        if not self.action_client.wait_for_server(timeout_sec=5.0):
            self.get_logger().error(f"[{self.arm_id}] Action 服务端超时！")
            return False

        send_goal_future = self.action_client.send_goal_async(goal_msg)
        send_goal_future.add_done_callback(goal_response_callback)

        event.wait()
        return success

    def _queue_worker(self):
        self.get_logger().info("【初始化】检测到机械臂首次连接，准备执行初始化动作...")
        self.wait_if_stopped()

        try:
            if self.send_action_goal_sync(0):
                self.get_logger().info("【初始化】动作 0 执行成功。")
        except Exception as e:
            pass

        while rclpy.ok():
            self.wait_if_stopped()
            try:
                task_data = self.task_queue.get(timeout=1.0)
            except queue.Empty:
                continue

            task_dict = None
            is_visual_trigger = False

            try:
                pick_pos, place_pos, is_visual_trigger, task_dict = task_data
                self.active_running_task = task_dict
                self.wait_if_stopped()
                
                if self.active_running_task is None:
                    continue

                if is_visual_trigger:
                    self.get_logger().info(f"【队列处理】执行视觉任务 [{task_dict.get('task_id')}]，延时准备...")
                    time.sleep(2.0)
                    self.current_task_status = "PICKING" 

                self.get_logger().info(f"【队列处理】动作组起飞：抓取 {pick_pos} -> 放置 {place_pos}")

                # 运行前检查状态
                last_log_time = 0.0
                is_reset_break = False
                while rclpy.ok():
                    self.wait_if_stopped()
                    if self.active_running_task is None:
                        is_reset_break = True
                        break

                    with self.status_lock:
                        current_status = self.latest_arm_status.strip().upper()
                    
                    if current_status in ["AVAILABLE", "BUSY"] and current_status not in ["STOP", "STOPPED", "ESTOP"]:
                        break
                    else:
                        now = time.time()
                        if now - last_log_time >= 3.0:
                            self.get_logger().warn(f"【状态检查阻断】状态为 [{current_status}]，等待恢复...")
                            last_log_time = now
                        time.sleep(0.1)

                if is_reset_break or self.active_running_task is None:
                    continue

                # ========================== 动作组 ==========================
                self.wait_if_stopped()
                if self.active_running_task is None: continue
                self.send_action_goal_sync(pick_pos)
                time.sleep(3.0)

                if is_visual_trigger:
                    self.current_task_status = "PLACING" 

                self.wait_if_stopped()
                if self.active_running_task is None: continue
                self.send_action_goal_sync(place_pos)
                time.sleep(3.0)

                # ========================== 自适应校验 ==========================
                self.wait_if_stopped()
                if self.active_running_task is None: continue
                if is_visual_trigger:
                    self.current_task_status = "VERIFYING"
                    self.last_verification_success = False

                    start_time = time.time()
                    while self.current_task_status == "VERIFYING" and (time.time() - start_time) < 5.0:
                        self.wait_if_stopped()
                        if self.active_running_task is None: break
                        time.sleep(0.1)
                    
                    if self.active_running_task is None: continue

                    if self.current_task_status == "VERIFYING":
                        self.get_logger().warn("【队列处理】放置校验超时，强制继续回位动作。")
                    else:
                        if self.last_verification_success:
                            t_class_id = task_dict.get('target_class_id')
                            if t_class_id is not None:
                                self.call_add_class_count_sync(int(t_class_id), 1)

                # ========================== 回位 ==========================
                self.wait_if_stopped()
                if self.active_running_task is None: continue
                self.send_action_goal_sync(self.home_cmd_id)
                time.sleep(3.0)

            except Exception as e:
                self.get_logger().error(f"【严重错误】动作管线崩溃，已捕获: {e}")

            finally:
                # 【重要修补】：通过精确判断队列长度无缝闭环状态，绝对不给相机留下错开扫描的缝隙
                try:
                    if task_dict:
                        task_id = task_dict.get('task_id', 'unknown')
                        self.get_logger().info(f"【任务完成】子任务 [{task_id}] 流水线动作结束。")
                    else:
                        self.get_logger().info("【任务完成】外部手动指令执行结束。")
                        
                    # 如果后续还有积压的任务排队，挂起 PENDING 状态，防止相机在此间隙重复扫盲
                    if self.task_queue.empty():
                        self.current_task_status = "IDLE"
                        self.state = "IDLE"
                    else:
                        self.current_task_status = "PENDING"
                        self.state = "PENDING"

                    arm_status_msg = String()
                    arm_status_msg.data = "1"
                    self.arm_status_control_pub.publish(arm_status_msg)
                except Exception as ex:
                    self.get_logger().error(f"【清理故障】: {ex}")

                self.task_queue.task_done()
                self.active_running_task = None  


    def external_command_callback(self, msg):
        raw_data = msg.data.strip()
        if not raw_data: return
        
        raw_cmd_upper = raw_data.upper()
        if raw_cmd_upper == "STOP":
            self.stop_mode = True
            self.get_logger().warn("【外部控制】STOP！进入软件 STOP 模式。")
            self._clear_and_reset_coordinator()
            return
        elif raw_cmd_upper in ["START", "RESUME"]:
            self.stop_mode = False
            self.get_logger().info("【外部控制】START！退出 STOP 模式。")
            return
        
        try:
            parts = raw_data.split()
            if len(parts) == 2:
                pick_cmd = CMD_MAPPING.get(parts[0], int(parts[0]))
                place_cmd = CMD_MAPPING.get(parts[1], int(parts[1]))

                self.task_queue.put((pick_cmd, place_cmd, False, None))
                self.get_logger().info(f"【外部指令入队】任务 -> 抓取: {pick_cmd}, 放置: {place_cmd}")
                
                # 同步占领状态机防止相机乱入
                if self.current_task_status == "IDLE":
                    self.current_task_status = "PENDING"
                    self.state = "PENDING"
            else:
                self.get_logger().warn("【外部指令忽略】格式错误。")
        except Exception as e:
            pass

    def is_in_target_place(self, slot_id, detected_class_id, tasks):
        if not tasks: return False
        for task in tasks:
            t_class_id = task.get('target_class_id')
            if t_class_id is not None:
                try:
                    if int(t_class_id) == detected_class_id:
                        target_place = task.get('target_place')
                        if target_place is not None:
                            if WAREHOUSE_PLACE_TO_SLOT.get(int(target_place)) == slot_id:
                                return True
                except:
                    pass
        return False

    def image_callback(self, msg):
        try:
            np_arr = np.frombuffer(msg.data, np.uint8)
            cv_image = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
            if cv_image is None: return
        except Exception:
            return

        self._frame_count += 1
        frame = cv_image
        h, w, _ = frame.shape
        
        div_x = min(max(self.get_parameter('slot_divider_x').value, 0), w - 1)
        div_y = min(max(self.get_parameter('slot_divider_y').value, 0), h - 1)
        min_area_val = self.get_parameter('min_area').value
        conf_thresh_val = self.get_parameter('conf_threshold').value

        cv2.line(frame, (div_x, 0), (div_x, h), (0, 255, 0), 2)
        cv2.line(frame, (0, div_y), (w, div_y), (0, 255, 0), 2)

        font, font_scale, color, thickness = cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2
        cv2.putText(frame, "Slot 1 (TL)", (20, 40), font, font_scale, color, thickness, cv2.LINE_AA)
        cv2.putText(frame, "Slot 2 (TR)", (div_x + 20, 40), font, font_scale, color, thickness, cv2.LINE_AA)
        cv2.putText(frame, "Slot 3 (BL)", (20, div_y + 40), font, font_scale, color, thickness, cv2.LINE_AA)
        cv2.putText(frame, "Slot 4 (BR)", (div_x + 20, div_y + 40), font, font_scale, color, thickness, cv2.LINE_AA)

        status_msg = String()
        status_msg.data = f"State: {self.state}, Counter: {self.counter}, QueueSize: {self.task_queue.qsize()}"
        self.status_pub.publish(status_msg)

        if self.is_stopped:
            if rclpy.ok():
                try:
                    _, encoded_img = cv2.imencode('.jpg', frame)
                    debug_msg = CompressedImage()
                    debug_msg.header = msg.header
                    debug_msg.format = "jpeg"
                    debug_msg.data = encoded_img.tobytes()
                    self.debug_image_pub.publish(debug_msg)
                except:
                    pass
            return

        running_task = self.active_running_task
        if running_task is not None:
            task_id = running_task.get('task_id', 'unknown')
            place_pos = int(running_task.get('target_place', 5))

            if self.current_task_status == "PICKING" and self.state != "PICKING":
                self.state = "PICKING"
                self.get_logger().info(f"【拾取状态】子任务 [{task_id}] 进入拾取物理动作...")

            elif self.current_task_status == "PLACING" and self.state != "PLACING":
                self.state = "PLACING"

            elif self.current_task_status == "VERIFYING":
                with self.model_lock:
                    results = predict_single_image1(cv_image, self.model, min_area=min_area_val, conf_threshold=conf_thresh_val)

                target_slot_id_val = WAREHOUSE_PLACE_TO_SLOT.get(place_pos)
                success = False
                for obj in results:
                    cx, cy = obj['center']
                    obj_slot_id = 0 if cx < div_x and cy < div_y else (1 if cx >= div_x and cy < div_y else (2 if cx < div_x and cy >= div_y else 3))
                    if target_slot_id_val is not None and obj_slot_id == target_slot_id_val:
                        success = True
                        break

                if success:
                    self.counter += 1
                    self.last_verification_success = True 
                else:
                    self.last_verification_success = False 

                self.current_task_status = "VERIFIED"
        else:
            if self.state != "IDLE":
                self.state = "IDLE"

            # 【坚如磐石】：不仅判断自身 IDLE，还必须保证排队队列也是干干净净才允许再次相机扫描！
            if self.current_task_status != "IDLE" or not self.task_queue.empty():
                return

            with self.status_lock:
                current_arm_status = self.latest_arm_status.strip().upper()

            if current_arm_status in ["OFFLINE", "MAINTENANCE", "RECOVERY"]:
                return

            tasks = get_arm_tasks(self.arm_id) if get_arm_tasks is not None else []
            if not tasks: return
            
            tasks = [t for t in tasks if t.get('active', True)]
            if not tasks: return

            current_task_ids = [t.get('task_id') for t in tasks if t.get('task_id') is not None]
            if self._last_task_ids != current_task_ids:
                self.get_logger().info("【任务监控】检测到 YAML 任务配置已挂载更新！")
                self._last_task_ids = current_task_ids

            # 【破除魔咒】：抛弃旧有的 completed_task_ids 判断，将 YAML 里所有带有配置的任务全部作为常驻规则
            # 只要摄像头里出现了符合它们配置的目标，机器人就会像流水线一样重复不断地去抓，永不停歇！
            available_tasks = [t for t in tasks if t.get('target_class_id') is not None]

            with self.model_lock:
                results = predict_single_image1(cv_image, self.model, min_area=min_area_val, conf_threshold=conf_thresh_val)

            interest_classes = {int(t.get('target_class_id')) for t in available_tasks}
            grouped_detected = defaultdict(list)

            for idx, obj in enumerate(results):
                cx, cy = obj['center']
                detected_class_id = int(obj['class_id'])
                slot_id = 0 if cx < div_x and cy < div_y else (1 if cx >= div_x and cy < div_y else (2 if cx < div_x and cy >= div_y else 3))

                if detected_class_id in interest_classes:
                    grouped_detected[detected_class_id].append({'center': (cx, cy), 'slot_id': slot_id})

            slot_priorities = self.get_parameter('slot_priority').value
            for c_id in grouped_detected:
                grouped_detected[c_id].sort(key=lambda x: slot_priorities[x['slot_id']])

            class_ptr = defaultdict(int)
            tasks_to_queue = []

            for task in available_tasks:
                t_class_id = int(task.get('target_class_id'))
                if t_class_id in grouped_detected:
                    ptr = class_ptr[t_class_id]
                    detected_list = grouped_detected[t_class_id]
                    
                    if ptr < len(detected_list):
                        # 拷贝副本防止内存对象污染引用
                        queued_task = dict(task)
                        
                        target_info = detected_list[ptr]
                        cx, cy = target_info['center']
                        
                        queued_task['position'] = [float(cx), float(cy), 0.0]
                        queued_task['_temp_target_info'] = target_info  
                        tasks_to_queue.append(queued_task)
                        
                        class_ptr[t_class_id] += 1  

            if tasks_to_queue:
                self.get_logger().info(f"【流水线激活】桌面新货匹配！共发现 {len(tasks_to_queue)} 个工作项目，有序推入队列...")

                for queued_task in tasks_to_queue:
                    task_id = queued_task.get('task_id')
                    t_class_id = int(queued_task.get('target_class_id'))
                    target_info = queued_task['_temp_target_info']
                    cx, cy = target_info['center']
                    target_slot_id = target_info['slot_id']

                    cv2.circle(frame, (int(cx), int(cy)), 8, (0, 255, 255), -1)
                    cv2.putText(frame, f"Queued: {task_id}", (int(cx) + 10, int(cy) - 10), font, 0.6, (0, 255, 255), 2, cv2.LINE_AA)

                    pick_position = target_slot_id + self.slot_cmd_offset
                    place_position = int(queued_task.get('target_place', 5))

                    self.task_queue.put((pick_position, place_position, True, queued_task))
                    self.get_logger().info(f"  -> {task_id} (类别 {t_class_id}): 槽 {pick_position} -> 仓 {place_position}")

                task_msg = String()
                task_msg.data = json.dumps(available_tasks)
                self.task_command_pub.publish(task_msg)

                arm_status_msg = String()
                arm_status_msg.data = "5"
                self.arm_status_control_pub.publish(arm_status_msg)

                self.current_task_status = "PENDING"
                self.state = "PICKING"

        if rclpy.ok():
            try:
                _, encoded_img = cv2.imencode('.jpg', frame)
                debug_msg = CompressedImage()
                debug_msg.header = msg.header
                debug_msg.format = "jpeg"
                debug_msg.data = encoded_img.tobytes()
                self.debug_image_pub.publish(debug_msg)
            except:
                pass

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