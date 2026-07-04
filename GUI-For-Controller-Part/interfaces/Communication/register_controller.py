import rclpy
from rclpy.node import Node
from std_srvs.srv import Trigger  # 导入标准触发服务
import json

def get_registered_arms(timeout_sec=2.0, node=None):
    """
    【核心功能函数】主动呼叫注册中心服务，获取当前已注册的机器（机械臂）列表。
    
    :param timeout_sec: 等待服务的超时时间（秒），防止注册中心未启动时程序无限挂起
    :param node: 可选，外部传入的已有 ROS 2 节点。如果传入，将复用该节点以提高效率
    :return: 包含已注册机械臂信息的字典，键为序列号(SN)，值为属性字典。若失败或超时则返回空字典 {}
    """
    need_shutdown = False
    
    # 1. 确保 rclpy 已经初始化
    if not rclpy.ok():
        rclpy.init()
        need_shutdown = True

    # 2. 确定使用的节点对象
    temp_node = node
    if temp_node is None:
        # 如果外部没有传入活跃节点，则临时创建一个以处理收发
        temp_node = Node('status_controller_query_client')

    # 3. 创建服务客户端
    client = temp_node.create_client(Trigger, '/get_registered_arms')

    # 4. 等待服务上线
    if not client.wait_for_service(timeout_sec=timeout_sec):
        temp_node.get_logger().error(
            f"无法连接到注册中心服务 '/get_registered_arms'，超时时间: {timeout_sec}s。"
        )
        # 清理临时创建的节点
        if node is None:
            temp_node.destroy_node()
        if need_shutdown:
            rclpy.shutdown()
        return {}

    # 5. 发送异步请求并阻塞式等待响应
    req = Trigger.Request()
    future = client.call_async(req)
    
    # spin_until_future_complete 会阻塞当前线程，直到收到服务端的 Response 报文
    rclpy.spin_until_future_complete(temp_node, future)

    arms_dict = {}
    try:
        result = future.result()
        if result and result.success:
            # 反序列化 JSON 报文
            arms_dict = json.loads(result.message)
        else:
            temp_node.get_logger().error("注册中心服务请求成功，但返回了失败状态。")
    except Exception as e:
        temp_node.get_logger().error(f"解析注册中心返回的设备数据失败: {e}")

    # 6. 销毁临时资源
    if node is None:
        temp_node.destroy_node()
    if need_shutdown:
        rclpy.shutdown()

    return arms_dict


def is_machine_online(name_or_sn: str, timeout_sec=2.0, node=None) -> bool:
    """
    【辅助便利函数】检查指定的机器名称 (Name) 或唯一序列号 (SN) 是否在线。
    """
    arms = get_registered_arms(timeout_sec=timeout_sec, node=node)
    
    # 先匹配序列号 (key)
    if name_or_sn in arms:
        return True
        
    # 再匹配名称 (name 属性)
    for info in arms.values():
        if info.get('name') == name_or_sn:
            return True
            
    return False


def get_machine_details(name_or_sn: str, timeout_sec=2.0, node=None) -> dict:
    """
    【辅助便利函数】获取指定机器的详细配置信息（如 IP、端口、型号、生产日期等）。
    """
    arms = get_registered_arms(timeout_sec=timeout_sec, node=node)
    
    if name_or_sn in arms:
        return arms[name_or_sn]
        
    for info in arms.values():
        if info.get('name') == name_or_sn:
            return info
            
    return {}