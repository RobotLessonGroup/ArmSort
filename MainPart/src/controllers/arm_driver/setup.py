from setuptools import find_packages, setup

package_name = 'arm_driver'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml', '../../../../LICENSE']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Mryan2005',
    maintainer_email='40586009+Mryan2005@users.noreply.github.com',
    description='ArmSort drivers for motion commands, camera streams and device status.',
    license='AGPL-3.0-only',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            # 1. 第一个代码：Action 服务节点
            'action_node = arm_driver.action_node:main',

            # 2. 第二个代码：视频回传节点（您已写好，只需在此注册名字即可）
            'video_node = arm_driver.video_node:main',

            # 3. 第三个代码：状态回传节点
            'status_node = arm_driver.status_node:main',

            'register_node = arm_driver.register_node:main',

            'statistics_node = arm_driver.statistics_node:main',
        ],
    },
)
