import os
import sys

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.actions import Node


def generate_launch_description():
    # ★ 启动前检测：如果没有 ~/.smartarm/arm_info.yml，拒绝启动
    config_path = os.path.expanduser("~/.smartarm/arm_info.yml")
    if not os.path.exists(config_path):
        print("")
        print("=" * 65)
        print("  ⛔ 未检测到机械臂配置文件!")
        print(f"  路径: {config_path}")
        print("")
        print("  请先启动 GUI-For-Robot-Arm-Part 完成设备注册:")
        print("    cd GUI-For-Robot-Arm-Part")
        print("    python3 run_gui.py")
        print("")
        print("  注册完成后，重新执行本 launch 文件即可。")
        print("=" * 65)
        print("")
        sys.exit(1)

    # 1. 驱动注册上报节点
    register_node = Node(
        package='arm_driver',
        executable='register_node',
        name='register_node',
        output='screen'
    )

    # 2. 状态发布节点
    status_node = Node(
        package='arm_driver',
        executable='status_node',
        parameters=[{'manual_status': ParameterValue(
            LaunchConfiguration('manual_status'), value_type=bool)}],
        name='status_node',
        output='screen'
    )

    # 3. 动作服务器节点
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
        parameters=[{
            'video_fps': ParameterValue(LaunchConfiguration('video_fps'), value_type=int),
            'jpeg_quality': ParameterValue(LaunchConfiguration('jpeg_quality'), value_type=int),
            'video_reliable': ParameterValue(
                LaunchConfiguration('video_reliable'), value_type=bool),
        }],
        name='video_node',
        output='screen'
    )

    # 注册中心已提供保留快照，旧版周期广播节点仍可单独启动。
    # 初始化动作由规划器通过 ROS Action 统一下发，避免定时直发 MQTT 打断任务。
    return LaunchDescription([
        DeclareLaunchArgument('manual_status', default_value='false'),
        DeclareLaunchArgument('video_fps', default_value='30'),
        DeclareLaunchArgument('jpeg_quality', default_value='80'),
        DeclareLaunchArgument('video_reliable', default_value='true'),
        register_node,
        status_node,
        action_node,
        video_node,
    ])
