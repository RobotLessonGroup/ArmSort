from setuptools import find_packages, setup

package_name = 'arm_sdk'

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
    description='ArmSort MQTT client, device configuration and arm motion routines.',
    license='AGPL-3.0-only',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
        ],
    },
)
