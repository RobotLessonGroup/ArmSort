from launch.conditions import IfCondition
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    use_keyboard_arg = DeclareLaunchArgument(
        'use_keyboard',
        default_value='false',
        description='是否开启控制节点的终端键盘输入'
    )

    # 1. 注册中心节点
    register_node = Node(
        package='arm_planning',
        executable='planning_register_node',
        name='planning_register_node',
        output='screen'
    )

    # 2. 状态监控聚合节点
    monitor_node = Node(
        package='arm_planning',
        executable='planning_monitor_node',
        name='planning_monitor_node',
        output='screen'
    )

    # 3. 双向服务心跳节点
    ping_node = Node(
        package='arm_planning',
        executable='planning_ping_node',
        name='planning_ping_node',
        output='screen'
    )

    # 4. 规划控制节点
    control_node = Node(
        package='arm_planning',
        executable='planning_control_node',
        name='planning_control_node',
        parameters=[{'use_keyboard': LaunchConfiguration('use_keyboard')}],
        output='screen',
        emulate_tty=True
    )

    # 5. 视频订阅接收节点
    video_node = Node(
        package='arm_planning',
        executable='planning_video_node',
        condition=IfCondition(LaunchConfiguration('show_video')),
        name='planning_video_node',
        output='screen'
    )

    # 6. 规划协调器管理器节点
    planning_coordinator_manager_node = Node(
        package='arm_planning',
        executable='planning_coordinator_manager',
        name='planning_coordinator_manager',
        output='screen'
    )

    planning_statistics_node = Node(
        package='arm_planning',
        executable='planning_statistics_node',
        name='planning_statistics_node',
        output='screen'
    )

    return LaunchDescription([
        use_keyboard_arg,
        DeclareLaunchArgument('show_video', default_value='false',
                              description='启动额外的 OpenCV 调试预览窗口'),
        register_node,
        monitor_node,
        ping_node,
        control_node,
        video_node,
        planning_coordinator_manager_node,
        planning_statistics_node
    ])
