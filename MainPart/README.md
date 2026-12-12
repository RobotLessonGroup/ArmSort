# ArmSort · ROS 2 工作区

工作区由六个 ROS 2 包组成。上位机运行注册、监控和规划节点，下位机负责本机驱动。完整安装步骤见[实机部署](../README.md#实机部署)。

| 包 | 作用 |
| --- | --- |
| [arm_bringup](src/arm_bringup/) | 提供上位机和下位机的 launch 文件 |
| [arm_planning](src/algorithms/arm_planning/) | 设备注册、心跳、状态汇总、规划节点管理与分类统计 |
| [controller_interfaces](src/interfaces/controller_interfaces/) | 任务文件读写、目标检测和单台机械臂的任务协调 |
| [arm_driver](src/controllers/arm_driver/) | 设备注册上报、状态发布、视频采集和动作服务端 |
| [arm_sdk](src/interfaces/arm_sdk/) | 设备配置、MQTT 通信和动作封装 |
| [arm_interfaces](src/interfaces/arm_interfaces/) | 定义 [ArmCommand](src/interfaces/arm_interfaces/action/ArmCommand.action) 动作和 [AddClassCount](src/interfaces/arm_interfaces/srv/AddClassCount.srv) 计数服务 |

## 构建与联调

在已安装依赖的终端从仓库根目录执行。构建脚本支持增量构建，额外参数原样传给 `colcon build`。

```bash
source /opt/ros/humble/setup.bash
bash MainPart/build.sh
source MainPart/runit.sh
python3 tests/ros_smoke.py
```

联调脚本使用独立的本机域 108。实机启动时，上位机使用 [planning.launch.py](src/arm_bringup/launch/planning.launch.py)，下位机使用 [driver.launch.py](src/arm_bringup/launch/driver.launch.py)。请先确认设备周围安全，规划器发现设备后可能触发初始化动作。

## 数据流

1. 下位机通过 `/arm_registration` 报到。注册中心在 `/registered_arms_list` 发布保留快照，迟加入的节点可恢复已有设备。
2. 规划端通过 `/<设备名>/ping` 检查连接，汇总状态后每 0.5 秒向订阅者发送 `/global_arm_status`。
3. 规划器读取任务配置，按需订阅 `/<设备名>/image_raw/compressed`。命中启用的任务后，通过 `/<设备名>/execute_arm_motion` 请求驱动执行动作。
4. 放置核验检查物品类别与目标区域。核验通过后，规划器调用 `/<设备名>/add_class_count` 更新统计。

## 启动参数

| 节点组 | 参数 | 用途 |
| --- | --- | --- |
| 规划端 | `show_video:=true` | 启动额外的 OpenCV 预览窗口，需要支持窗口显示的 OpenCV |
| 规划端 | `use_keyboard:=true` | 启用终端键盘控制 |
| 驱动端 | `manual_status:=true` | 使用手动调试状态 |
| 驱动端 | `video_fps:=15 jpeg_quality:=75` | 降低视频发布上限和 JPEG 质量 |
| 驱动端 | `video_reliable:=false` | 视频使用尽力传输，订阅者也需要支持这种 QoS |

[多机控制端](../GUI-For-Controller-Part/README.md) · [机械臂端](../GUI-For-Robot-Arm-Part/README.md)
