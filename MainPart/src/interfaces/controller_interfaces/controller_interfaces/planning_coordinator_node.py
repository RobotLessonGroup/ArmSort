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
from rclpy.qos import QoSProfile, ReliabilityPolicy

# 导入统计服务接口
from arm_interfaces.srv import AddClassCount

from controller_interfaces.arm_tsak_info import get_arm_tasks, is_active
from controller_interfaces.predict_single_image import load_model, predict_single_image1

# 定义指令映射（兼容字符型指令和整型指令转化）
CMD_MAPPING = {
    "0": 0,
    "1": 1,
    "2": 2,
    "3": 3,
    "4": 4,
    "5": 5,
    "6": 6,
    "7": 7,
    "8": 8,
    "9": 9,
    "10": 10,
    "init": 9,
    "bow": 10,
}

# 物理位置映射常量
WAREHOUSE_PLACE_TO_SLOT = {
    8: 0,  # 仓库槽位 8 处于左上象限 (TL)
    7: 1,  # 仓库槽位 7 处于右上象限 (TR)
    6: 2,  # 仓库槽位 6 处于左下象限 (BL)
    5: 3   # 仓库槽位 5 处于右下象限 (BR)
}


class PlanningCoordinatorNode(Node):
    def __init__(
        self, arm_id=None, *, model=None, model_lock=None, node_name='planning_coordinator_node'
    ):
        # 不继承 launch 给管理节点设置的 __node 重映射。
        super().__init__(node_name, use_global_arguments=node_name == 'planning_coordinator_node')
        self._closing = threading.Event()

        self.callback_group = ReentrantCallbackGroup()
        self.image_callback_group = MutuallyExclusiveCallbackGroup()

        # 线程安全锁与任务队列初始化
        self.model_lock = model_lock if model_lock is not None else threading.Lock()
        self.task_queue = queue.Queue()
        self.current_task_status = "IDLE"
        self.active_place_position = None
        self.stop_mode = False
        self.last_verification_success = False

        # 动态任务队列状态跟踪变量（彻底弃用 completed_task_ids，实现规则常驻）
        self.active_running_task = None
        self._owns_busy = False

        self.state = "IDLE"
        self.counter = 0
        self.warehouse_roi = [800, 100, 1200, 500]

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
            self.model = model if model is not None else load_model()
        except Exception as e:
            self.get_logger().error(f"YOLO 模型加载失败: {e}")
            raise e

        self.topic_name = f'/{self.arm_id}/image_raw/compressed'
        self.subscription = None

        self.cmd_sub = self.create_subscription(
            String,
            f'/{self.arm_id}/coordinator_command',
            self.external_command_callback,
            10,
            callback_group=self.callback_group
        )

        self.status_lock = threading.Lock()
        self.latest_arm_status = "OFFLINE"

        self.arm_status_sub = self.create_subscription(
            String,
            f'/{self.arm_id}/arm_status',
            self.arm_status_callback,
            10,
            callback_group=self.callback_group
        )

        self.command_pub = self.create_publisher(Point, f'/{self.arm_id}/grab_command', 10)
        self.task_command_pub = self.create_publisher(String, f'/{self.arm_id}/task_command', 10)
        self.status_pub = self.create_publisher(String, '/planning/coordinator_status', 10)
        self.arm_status_control_pub = self.create_publisher(
            String, f'/{self.arm_id}/arm_status_control', 10
        )
        self.debug_image_pub = self.create_publisher(
            CompressedImage, f'/{self.arm_id}/annotated_image/compressed', 1
        )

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

        self.vision_timer = self.create_timer(
            0.5, self._refresh_vision, callback_group=self.image_callback_group)
        self.worker_thread = threading.Thread(target=self._queue_worker, daemon=True)
        self.worker_thread.start()

        self.get_logger().info("PlanningCoordinatorNode 初始化完成。")

    def destroy_node(self):
        self._closing.set()
        self._clear_and_reset_coordinator()
        self.worker_thread.join(timeout=2.0)
        return super().destroy_node()

    @property
    def is_stopped(self):
        with self.status_lock:
            status_upper = self.latest_arm_status.strip().upper()
        return (
            self._closing.is_set()
            or self.stop_mode
            or status_upper in ("STOP", "STOPPED", "ESTOP", "6")
        )

    def wait_if_stopped(self):
        last_log_time = 0.0
        while rclpy.ok() and not self._closing.is_set() and self.is_stopped:
            now = time.monotonic()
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
        self._owns_busy = False
        self.current_task_status = "IDLE"
        self.state = "IDLE"

    def arm_status_callback(self, msg):
        status_received = msg.data.strip()
        with self.status_lock:
            old_status = self.latest_arm_status
            self.latest_arm_status = status_received

        if status_received != old_status:
            self.get_logger().info(f"【状态订阅调试】收到状态更新: 从 '{old_status}' 变更为 '{status_received}'")

        if status_received != old_status and status_received.upper() in (
            "STOP",
            "STOPPED",
            "ESTOP",
            "6",
        ):
            self._clear_and_reset_coordinator()

    def arm_status_control_callback(self, msg):
        cmd_received = msg.data.strip()
        cmd_upper = cmd_received.upper()

        if cmd_upper in ("STOP", "STOPPED", "ESTOP", "6"):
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

        deadline = time.monotonic() + 5
        while not future.done():
            if not rclpy.ok() or self._closing.wait(0.1) or time.monotonic() >= deadline:
                future.cancel()
                return False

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

        deadline = time.monotonic() + 5
        while not self.action_client.wait_for_server(timeout_sec=0.2):
            if self.is_stopped or not rclpy.ok():
                return False
            if time.monotonic() >= deadline:
                self.get_logger().error(f"[{self.arm_id}] Action 服务端超时！")
                return False

        if self.is_stopped or not rclpy.ok():
            return False
        send_goal_future = self.action_client.send_goal_async(goal_msg)
        send_goal_future.add_done_callback(goal_response_callback)

        deadline = time.monotonic() + 60
        while not event.wait(0.1):
            if self._closing.is_set() or not rclpy.ok():
                return False
            if time.monotonic() >= deadline:
                self.get_logger().error("等待动作结果超时，无法确定执行状态。")
                return False
        return success

    def _queue_worker(self):
        self.get_logger().info("【初始化】检测到机械臂首次连接，准备执行初始化动作...")
        self.wait_if_stopped()

        try:
            if self.send_action_goal_sync(0):
                self.get_logger().info("【初始化】动作 0 执行成功。")
        except Exception as e:
            self.get_logger().error(f"初始化失败: {e}")

        while rclpy.ok() and not self._closing.is_set():
            self.wait_if_stopped()
            try:
                task_data = self.task_queue.get(timeout=1.0)
            except queue.Empty:
                continue

            completed = False
            task_dict = None
            is_visual_trigger = False

            try:
                pick_pos, place_pos, is_visual_trigger, task_dict = task_data
                self.active_running_task = task_dict if is_visual_trigger else {}
                self.wait_if_stopped()

                if self.active_running_task is None:
                    continue

                if is_visual_trigger:
                    self.get_logger().info(f"【队列处理】执行视觉任务 [{task_dict.get('task_id')}]，延时准备...")
                    if self._closing.wait(2.0) or self.active_running_task is None:
                        continue
                self.current_task_status = self.state = "PICKING"

                self.get_logger().info(f"【队列处理】动作组起飞：抓取 {pick_pos} -> 放置 {place_pos}")

                # 运行前检查状态
                last_log_time = 0.0
                is_reset_break = False
                while rclpy.ok() and not self._closing.is_set():
                    self.wait_if_stopped()
                    if self.active_running_task is None:
                        is_reset_break = True
                        break

                    with self.status_lock:
                        current_status = self.latest_arm_status.strip().upper()

                    if current_status in ("AVAILABLE", "BUSY"):
                        break
                    else:
                        now = time.monotonic()
                        if now - last_log_time >= 3.0:
                            self.get_logger().warn(f"【状态检查阻断】状态为 [{current_status}]，等待恢复...")
                            last_log_time = now
                        time.sleep(0.1)

                if is_reset_break or self.active_running_task is None:
                    continue

                # ========================== 动作组 ==========================
                self.wait_if_stopped()
                if self.active_running_task is None:
                    continue
                if not self.send_action_goal_sync(pick_pos):
                    raise RuntimeError("动作执行失败，暂停后续任务")
                if self._closing.wait(3.0) or self.active_running_task is None:
                    continue

                self.current_task_status = self.state = "PLACING"

                self.wait_if_stopped()
                if self.active_running_task is None:
                    continue
                if not self.send_action_goal_sync(place_pos):
                    raise RuntimeError("动作执行失败，暂停后续任务")
                if self._closing.wait(3.0) or self.active_running_task is None:
                    continue

                # ========================== 自适应校验 ==========================
                self.wait_if_stopped()
                if self.active_running_task is None:
                    continue
                if is_visual_trigger:
                    self.last_verification_success = False
                    self.current_task_status = self.state = "VERIFYING"

                    start_time = time.monotonic()
                    while (
                        self.current_task_status == "VERIFYING"
                        and (time.monotonic() - start_time) < 5.0
                    ):
                        self.wait_if_stopped()
                        if self.active_running_task is None:
                            break
                        time.sleep(0.1)

                    if self.active_running_task is None:
                        continue

                    if self.current_task_status == "VERIFYING":
                        self.get_logger().warn("【队列处理】放置校验超时，强制继续回位动作。")
                    else:
                        if self.last_verification_success:
                            t_class_id = task_dict.get('target_class_id')
                            if t_class_id is not None:
                                self.call_add_class_count_sync(int(t_class_id), 1)

                # ========================== 回位 ==========================
                self.wait_if_stopped()
                if self.active_running_task is None:
                    continue
                if not self.send_action_goal_sync(self.home_cmd_id):
                    raise RuntimeError("动作执行失败，暂停后续任务")
                if self._closing.wait(3.0) or self.active_running_task is None:
                    continue

                completed = True
            except Exception as e:
                self.stop_mode = True
                self._clear_and_reset_coordinator()
                self.get_logger().error(f"【严重错误】动作管线崩溃，已捕获: {e}")

            finally:
                self.task_queue.task_done()
                self.active_running_task = None
                self.current_task_status = self.state = (
                    "IDLE" if self.task_queue.empty() else "PENDING"
                )
                # 等待整个队列（包括追加的手动任务）完成后释放本批次的 BUSY。
                # 故障、停机或人工设定的状态不能被 finally 中的 AVAILABLE 覆盖。
                if (completed and self._owns_busy and self.task_queue.empty()
                        and not self.is_stopped and self.latest_arm_status.upper() == "BUSY"):
                    self._owns_busy = False
                    arm_status_msg = String()
                    arm_status_msg.data = "1"
                    self.arm_status_control_pub.publish(arm_status_msg)

    def external_command_callback(self, msg):
        raw_data = msg.data.strip()
        if not raw_data:
            return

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

        if self.is_stopped:
            return
        try:
            parts = raw_data.lower().split()
            if len(parts) == 2:
                pick_cmd, place_cmd = (CMD_MAPPING[part] for part in parts)

                self.task_queue.put((pick_cmd, place_cmd, False, None))
                self.get_logger().info(f"【外部指令入队】任务 -> 抓取: {pick_cmd}, 放置: {place_cmd}")

                # 同步占领状态机防止相机乱入
                if self.current_task_status == "IDLE":
                    self.current_task_status = "PENDING"
                    self.state = "PENDING"
            else:
                self.get_logger().warn("【外部指令忽略】格式错误。")
        except KeyError:
            self.get_logger().warn("外部指令包含未知动作，已忽略。")

    def _available_tasks(self):
        tasks = []
        for task in get_arm_tasks(self.arm_id):
            if not is_active(task):
                continue
            try:
                class_id = int(task.get('target_class_id'))
                place = int(task.get('target_place', 5))
            except (TypeError, ValueError, OverflowError):
                continue
            if class_id >= 0 and place in WAREHOUSE_PLACE_TO_SLOT:
                tasks.append(task)
        return tasks

    def _refresh_vision(self):
        """无任务时释放视频订阅。调试预览、正在执行的视觉任务仍需相机."""
        if self.status_pub.get_subscription_count():
            status = String()
            status.data = (f"State: {self.state}, Counter: {self.counter}, "
                           f"QueueSize: {self.task_queue.qsize()}")
            self.status_pub.publish(status)

        need_video = self.debug_image_pub.get_subscription_count() or (
            not self.is_stopped and (self.active_running_task or self._available_tasks()))
        if need_video and self.subscription is None:
            self.subscription = self.create_subscription(
                CompressedImage, self.topic_name, self.image_callback,
                QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT),
                callback_group=self.image_callback_group)
        elif not need_video and self.subscription is not None:
            self.destroy_subscription(self.subscription)
            self.subscription = None

    def _can_scan(self):
        return (not self.is_stopped and self.active_running_task is None
                and self.current_task_status == "IDLE" and self.task_queue.empty()
                and self.latest_arm_status.strip().upper() == "AVAILABLE")

    def image_callback(self, msg):
        debug = self.debug_image_pub.get_subscription_count() > 0
        running = self.active_running_task
        verify = (running is not None and self.current_task_status == "VERIFYING"
                  and not self.is_stopped)
        tasks = self._available_tasks() if self._can_scan() else []
        if not (debug or verify or tasks):
            return

        try:
            image = cv2.imdecode(np.frombuffer(msg.data, np.uint8), cv2.IMREAD_COLOR)
        except (cv2.error, ValueError, TypeError):
            return
        if image is None:
            return
        height, width = image.shape[:2]
        div_x = min(max(self.get_parameter('slot_divider_x').value, 0), width - 1)
        div_y = min(max(self.get_parameter('slot_divider_y').value, 0), height - 1)

        queued = []
        if tasks or verify:
            with self.model_lock:
                if self.is_stopped:
                    return
                results = predict_single_image1(
                    image, self.model, min_area=self.get_parameter('min_area').value,
                    conf_threshold=self.get_parameter('conf_threshold').value)

            # 推理期间其他回调可停机、换任务或插入手动命令。
            if self.is_stopped:
                return
            if verify:
                if self.active_running_task is running and self.current_task_status == "VERIFYING":
                    self._verify(running, results, div_x, div_y)
            elif self._can_scan() and self._available_tasks() == tasks:
                queued = self._schedule(tasks, results, div_x, div_y)

        if debug and rclpy.ok():
            self._publish_debug_image(msg.header, image, div_x, div_y, queued)

    @staticmethod
    def _slot(obj, div_x, div_y):
        x, y = obj['center']
        return int(x >= div_x) + 2 * int(y >= div_y)

    def _verify(self, task, results, div_x, div_y):
        target = WAREHOUSE_PLACE_TO_SLOT[int(task.get('target_place', 5))]
        self.last_verification_success = any(
            int(obj['class_id']) == int(task['target_class_id'])
            and self._slot(obj, div_x, div_y) == target for obj in results)
        if self.last_verification_success:
            self.counter += 1
        self.current_task_status = "VERIFIED"

    def _schedule(self, tasks, results, div_x, div_y):
        by_class = defaultdict(list)
        priorities = self.get_parameter('slot_priority').value
        if len(priorities) != 4:
            self.get_logger().error("slot_priority 必须配置四个槽位的优先级")
            return []
        for obj in results:
            slot = self._slot(obj, div_x, div_y)
            by_class[int(obj['class_id'])].append((slot, obj['center']))
        for detections in by_class.values():
            detections.sort(key=lambda item: priorities[item[0]], reverse=True)

        batch = []
        for task in tasks:
            detections = by_class[int(task['target_class_id'])]
            if detections:
                slot, (x, y) = detections.pop()
                queued = dict(task, position=[float(x), float(y), 0.0])
                batch.append((slot + self.slot_cmd_offset, int(task.get('target_place', 5)),
                              True, queued))
        if not batch or not self._can_scan():
            return []

        self.current_task_status = self.state = "PENDING"
        self._owns_busy = True
        task_msg = String()
        task_msg.data = json.dumps(tasks, default=str)
        self.task_command_pub.publish(task_msg)
        busy = String()
        busy.data = "5"
        self.arm_status_control_pub.publish(busy)
        for item in batch:
            if self.is_stopped:
                break
            self.task_queue.put(item)
        return batch

    def _publish_debug_image(self, header, image, div_x, div_y, queued):
        # 推理已结束，可直接复用解码后的缓冲区。
        height, width = image.shape[:2]
        cv2.line(image, (div_x, 0), (div_x, height), (0, 255, 0), 2)
        cv2.line(image, (0, div_y), (width, div_y), (0, 255, 0), 2)
        for slot in range(4):
            pos = (20 + (slot % 2) * div_x, 40 + (slot // 2) * div_y)
            cv2.putText(image, f"Slot {slot + 1}", pos, cv2.FONT_HERSHEY_SIMPLEX,
                        0.8, (0, 255, 255), 2, cv2.LINE_AA)
        for _, _, _, task in queued:
            x, y, _ = task['position']
            cv2.circle(image, (int(x), int(y)), 8, (0, 255, 255), -1)
            cv2.putText(image, f"Queued: {task.get('task_id')}", (int(x) + 10, int(y) - 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2, cv2.LINE_AA)
        ok, encoded = cv2.imencode('.jpg', image)
        if ok:
            output = CompressedImage()
            output.header = header
            output.format = "jpeg"
            output.data = encoded.tobytes()
            self.debug_image_pub.publish(output)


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
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
