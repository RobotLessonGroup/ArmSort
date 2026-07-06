from setuptools import find_packages, setup

package_name = 'arm_planning'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Project Contributor',
    maintainer_email='maintainer@example.invalid',
    description='TODO: Package description',
    license='TODO: License declaration',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            # 1. 注册上层动作控制发送端（命令行控制界面）
            'planning_control_node = arm_planning.planning_control_node:main',
            
            # 2. 注册上层状态监控接收端（关节角度与通讯状态接收）
            'planning_monitor_node = arm_planning.planning_monitor_node:main',
            
            # 3. 注册上层视频显示接收端（OpenCV 视频窗口显示）
            'planning_video_node = arm_planning.planning_video_node:main',

            # 4. 注册上层心跳维持接收端（Ping-Pong 心跳维持）
            'planning_register_node = arm_planning.planning_register_node:main',

            # 5. 注册上层心跳维持发送端（Ping-Pong 心跳维持）
            'planning_ping_node = arm_planning.planning_ping_node:main',
            
            # 6. 注册上层规划协调器（图像识别 + 规划算法 + 动作控制）
            'planning_coordinator_node = arm_planning.planning_coordinator_node:main',

            # 7. 注册上层规划协调器管理器（多机共享显存 + 多机任务队列 + 多机状态监控）
            'planning_coordinator_manager = arm_planning.planning_coordinator_manager:main',

            # 8. 统计模块
            'planning_statistics_node = arm_planning.planning_statistics_node:main',
        ],
    },
)
