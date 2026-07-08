import os
import sys
import json
import threading
import rclpy
from rclpy.node import Node
from rclpy.executors import MultiThreadedExecutor
from std_srvs.srv import Trigger  # 引入主动查询服务
from std_msgs.msg import String

# =========================================================================
# 从 controller_interfaces 中导入规划协调类
# =========================================================================
from controller_interfaces.planning_coordinator_node import PlanningCoordinatorNode
import controller_interfaces.planning_coordinator_node as pcn

# =========================================================================
# 全局多机显存优化：共享同一个 YOLO 模型实例并利用全局推理锁保护
# =========================================================================
global_model_lock = threading.Lock()
shared_model = None

# 备份原预测方法
original_predict = pcn.predict_single_image1

def safe_predict_shared_model(img, model, *args, **kwargs):
    """
    使用全局锁保护的推理函数，确保多台机械臂共享同一个 YOLO 模型时不会发生 CUDA 并发冲突
    """
    with global_model_lock:
        return original_predict(img, model, *args, **kwargs)

# 重写规划节点包内的预测行为为全局并发安全版本
pcn.predict_single_image1 = safe_predict_shared_model


class PlanningCoordinatorManager(Node):

    def __init__(self, executor):
        super().__init__('planning_coordinator_manager')
        self.executor = executor
        self.active_coordinators = {}  # 存储结构: {arm_id: node_instance}
        self.lock = threading.Lock()

        # 1. 预先加载一次 YOLO 模型，并劫持子节点的 load_model，从而极大节省显存 (VRAM)
        self.get_logger().info("正在预加载共享 YOLO 模型...")
        global shared_model
        try:
            shared_model = pcn.load_model()
            pcn.load_model = lambda: shared_model
            self.get_logger().info("共享 YOLO 模型预加载成功！所有子节点将共享此实例。")
        except Exception as e:
            self.get_logger().error(f"预加载 YOLO 模型失败: {e}。")

        # 2. 创建主动查询已注册设备的服务客户端
        self.cli_get_arms = self.create_client(Trigger, '/get_registered_arms')
        
        # 3. 创建定时器，每 2.0 秒发起一次服务请求，自动感知上线和下线设备 [2]
        self.query_timer = self.create_timer(2.0, self.query_registered_arms)
        self.get_logger().info("批量协调管理器初始化完成，将通过 /get_registered_arms 服务主动获取注册设备 [2]")

    def query_registered_arms(self):
        """
        向注册服务异步发送查询请求 [2]
        """
        if not self.cli_get_arms.service_is_ready():
            self.get_logger().warn("服务 /get_registered_arms 尚未就绪，等待中...")
            return

        req = Trigger.Request()
        future = self.cli_get_arms.call_async(req)
        future.add_done_callback(self.get_arms_service_callback)

    def get_arms_service_callback(self, future):
        """
        异步接收注册中心返回的已注册机械臂名单 [2]
        """
        try:
            response = future.result()
            if response.success:
                registered_arms = json.loads(response.message)
                self.update_coordinators(registered_arms)
            else:
                self.get_logger().error("调用 /get_registered_arms 接口返回失败")
        except Exception as e:
            self.get_logger().error(f"解析注册服务数据异常: {e}")

    def update_coordinators(self, registered_arms):
        """
        根据最新的注册名单更新节点生命周期
        """
        current_registered_names = set()
        for serial_no, info in registered_arms.items():
            arm_name = info.get("name")
            if arm_name:
                current_registered_names.add(arm_name)

        with self.lock:
            # 1. 新设备上线：动态拉起对应的控制节点实例
            for arm_name in current_registered_names:
                if arm_name not in self.active_coordinators:
                    self.get_logger().info(f"🆕 发现新注册机械臂: '{arm_name}'，正在初始化规划节点...")
                    
                    node = self._create_unique_node(arm_name)
                    
                    # 注册新节点到当前的全局执行器中
                    self.executor.add_node(node)
                    self.active_coordinators[arm_name] = node
                    self.get_logger().info(f"机械臂 '{arm_name}' 的规划控制节点已挂载运行。")

            # 2. 设备离线：自动卸载并销毁对应控制节点
            for arm_name in list(self.active_coordinators.keys()):
                if arm_name not in current_registered_names:
                    self.get_logger().warn(f"🔴 机械臂 '{arm_name}' 已下线，正在注销并关闭对应的规划节点...")
                    node_to_remove = self.active_coordinators.pop(arm_name)
                    self.executor.remove_node(node_to_remove)
                    node_to_remove.destroy_node()
                    self.get_logger().info(f"机械臂 '{arm_name}' 的规划控制节点已安全卸载。")

    def _create_unique_node(self, arm_name):
        """
        动态修改基类 Node 的初始化函数，确保新生成的子节点拥有唯一的 ROS 节点名称。
        在实例化时显式传入 arm_id，完美绕过 sys.stdin.isatty() 键盘交互输入。
        """
        original_init = rclpy.node.Node.__init__
        
        def patched_init(this, node_name, *args, **kwargs):
            unique_node_name = f"planning_coordinator_node_{arm_name}"
            return original_init(this, unique_node_name, *args, **kwargs)

        rclpy.node.Node.__init__ = patched_init
        try:
            node = PlanningCoordinatorNode(arm_id=arm_name)
        finally:
            rclpy.node.Node.__init__ = original_init
            
        return node


def main(args=None):
    rclpy.init(args=args)

    executor = MultiThreadedExecutor()
    manager_node = PlanningCoordinatorManager(executor)
    executor.add_node(manager_node)

    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        for arm_name, node in list(manager_node.active_coordinators.items()):
            executor.remove_node(node)
            node.destroy_node()
        manager_node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()