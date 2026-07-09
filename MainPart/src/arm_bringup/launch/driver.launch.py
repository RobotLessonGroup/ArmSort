import os
import sys
import yaml

from launch import LaunchDescription
from launch.actions import ExecuteProcess, TimerAction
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
        input("按 Enter 键退出...")
        sys.exit(1)

    # 读取本机机械臂名称
    with open(config_path, "r", encoding="utf-8") as f:
        arm_config = yaml.safe_load(f) or {}
    robot_name = arm_config.get("normal", {}).get("name", "default_arm")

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

    # 6. 启动后执行初始化动作 (command=0: standby_and_release_claw)
    _script_dir = os.path.dirname(os.path.abspath(__file__))
    _init_script = os.path.join(_script_dir, '..', 'scripts', 'init_standby_action.py')

    init_action = TimerAction(
        period=15.0,
        actions=[
            ExecuteProcess(
                cmd=['python3', _init_script, robot_name],
                output='screen',
                name='init_standby_action'
            )
        ]
    )

    return LaunchDescription([
        register_node,
        status_node,
        action_node,
        video_node,
        statistics_node,
        init_action
    ])
