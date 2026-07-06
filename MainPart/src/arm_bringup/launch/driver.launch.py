from launch import LaunchDescription
from launch_ros.actions import Node

def generate_launch_description():
    # 1. 驱动注册上报节点（会自动读取本地机器名上报给注册中心）
    register_node = Node(
        package='arm_driver',
        executable='register_node',
        name='register_node',
        output='screen'
    )

    # 2. 状态发布节点（内部自动使用机器名发布话题，例如 /Arm_A/joint_states）
    status_node = Node(
        package='arm_driver',
        executable='status_node',
        name='status_node',
        output='screen'
    )

    # 3. 动作服务器节点（内部自动开启对应动作服务，例如 /Arm_A/execute_arm_motion）
    action_node = Node(
        package='arm_driver',
        executable='action_node',
        name='action_node',
        output='screen'
    )

    # 4. 视频推流节点
    video_node = Node(
        package='arm_driver',
        executable='video_node',
        name='video_node',
        output='screen'
    )

    # 5. 统计节点
    statistics_node = Node(
        package='arm_driver',
        executable='statistics_node',
        name='statistics_node',
        output='screen'
    )

    return LaunchDescription([
        register_node,
        status_node,
        action_node,
        video_node,
        statistics_node
    ])