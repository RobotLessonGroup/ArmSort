# ArmSort · 多机控制端

多机控制端用 PyQt5 展示各台机械臂的状态和视频，并与 ROS 2 规划器共用任务配置。以下命令均从仓库根目录执行。首次使用请先看[环境准备与运行说明](../README.md)。

| 模式 | 启动命令 | 任务数据 |
| --- | --- | --- |
| 模拟 | `python3 GUI-For-Controller-Part/run_gui_sim.py` | `~/.smartarm/sim/arm_tasks.yml` |
| ROS 2 | `python3 GUI-For-Controller-Part/run_gui.py` | 默认使用 `~/.smartarm/arm_tasks.yml` |

## 从注册到分拣

1. 在「设备管理」确认设备名称和型号。在「总览」查看连接状态，`BUSY` 表示设备正在工作。
2. 在「实时监控」选择机械臂，核对相机画面和物品类别。离开页面会释放预览订阅，规划器可继续独立使用相机。
3. 在「任务调度」指定目标类别和仓位。任务可以保留在列表中并停用，每台机械臂最多启用四项。编辑期间若有其他进程修改了同一台设备的配置，请刷新后重试。
4. 在「分类统计」查看分拣计数。若有设备下线，在「总览」核对已转移和仍待分配的任务。

「系统设置」可切换主题和识别模型。控制端从模型所在目录读取 `labels.txt`、`classes.txt` 或 `data.yaml`，缺少标签文件时使用[内置类别表](interfaces/YOLO/labels.py)。部署新模型后请确认类别编号与现有任务一致。

## ROS 2 通信

| 接口 | 用途 |
| --- | --- |
| `/registered_arms_list` | 订阅注册中心保留的设备快照 |
| `/get_registered_arms` | 无法获取快照时通过服务查询 |
| `/global_arm_status` | 总览、设备管理和实时监控共用状态订阅 |
| `/gui_status` | 发送注册、每 2.5 秒一次的心跳和注销消息 |
| `/gui_registration_guide`、`/gui_registration_ack` | 接收新设备引导并确认 |
| `/arm_unavailable_alert` | 接收设备异常和恢复通知 |
| `/<设备名>/image_raw/compressed` | 订阅选定设备的 JPEG 画面 |

## 排查 Qt 启动问题

如果错误信息包含 `xcb` 和 `cv2/qt/plugins`，请检查是否混装多个 OpenCV 发行包。纯模拟环境可使用 `opencv-python-headless` 和 PyQt5。也可以只对本次启动清除错误的插件路径。

```bash
env -u QT_QPA_PLATFORM_PLUGIN_PATH python3 GUI-For-Controller-Part/run_gui_sim.py
```

[ROS 2 工作区](../MainPart/README.md)
