import threading
import rclpy
from rclpy.node import Node
from rclpy.executors import MultiThreadedExecutor
from arm_planning.registry import RegistryWatcher

# =========================================================================
# 从 controller_interfaces 中导入规划协调类
# =========================================================================
from controller_interfaces.planning_coordinator_node import PlanningCoordinatorNode
from controller_interfaces.predict_single_image import load_model


class PlanningCoordinatorManager(Node):

    def __init__(self, executor):
        super().__init__('planning_coordinator_manager')
        self._coordinator_executor = executor
        self.active_coordinators = {}  # 存储结构: {arm_id: node_instance}
        self.lock = threading.Lock()

        # 直接传递模型和推理锁，不改写 rclpy.Node 或其他模块的全局方法。
        self.model_lock = threading.Lock()
        self.shared_model = None

        self.registry = RegistryWatcher(self, self.update_coordinators)

    def update_coordinators(self, registered_arms):
        """
        根据最新的注册名单更新节点生命周期
        """
        current_registered_names = set()
        for info in registered_arms.values():
            arm_name = info.get("name")
            if arm_name and info.get("status") != "offline":
                current_registered_names.add(arm_name)

        with self.lock:
            # 优先处理离线，再初始化新设备，避免加载模型失败阻止下线。
            for arm_name in list(self.active_coordinators.keys()):
                if arm_name not in current_registered_names:
                    self.get_logger().warn(f"🔴 机械臂 '{arm_name}' 已下线，正在注销并关闭对应的规划节点...")
                    node_to_remove = self.active_coordinators.pop(arm_name)
                    self._coordinator_executor.remove_node(node_to_remove)
                    node_to_remove.destroy_node()
                    self.get_logger().info(f"机械臂 '{arm_name}' 的规划控制节点已安全卸载。")

            # 新设备上线：动态拉起对应的控制节点实例
            for arm_name in current_registered_names:
                if arm_name not in self.active_coordinators:
                    self.get_logger().info(f"🆕 发现新注册机械臂: '{arm_name}'，正在初始化规划节点...")
                    
                    node = self._create_unique_node(arm_name)
                    
                    # 注册新节点到当前的全局执行器中
                    self._coordinator_executor.add_node(node)
                    self.active_coordinators[arm_name] = node
                    self.get_logger().info(f"机械臂 '{arm_name}' 的规划控制节点已挂载运行。")

    def _create_unique_node(self, arm_name):
        if self.shared_model is None:
            self.shared_model = load_model()
        return PlanningCoordinatorNode(
            arm_id=arm_name, model=self.shared_model, model_lock=self.model_lock,
            node_name=f"planning_coordinator_node_{arm_name}",
        )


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
        executor.shutdown()
        for node in list(manager_node.active_coordinators.values()):
            executor.remove_node(node)
            node.destroy_node()
        manager_node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()