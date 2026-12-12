# ArmSort · ROS 2 多机械臂仓储分拣系统

ArmSort 让一台上位机协调多台机械臂完成仓储分拣。操作员在控制端指定物品类别和目标仓位，规划节点用 YOLO 识别相机画面中的物品，通过 ROS 2 Action 下发抓取和放置任务，再根据放置后的画面核验结果并更新分类计数。

[离线试用](#离线试用) · [实机部署](#实机部署) · [系统架构](#系统架构) · [测试](#测试) · [开源许可](#开源许可)

![ArmSort 多机控制端的模拟总览，Arm_A 和 Arm_B 在线，Arm_C 离线并可重新分配任务](docs/images/armsort-overview.png)

*模拟环境中的总览页。右侧列出离线设备，可在这里检查和重新分配任务。*

## 离线试用

准备一台有图形桌面的 Linux 电脑和 Python 3.10 或更高版本。模拟模式无需 ROS 2、摄像头或机械臂。

```bash
git clone https://github.com/RobotLessonGroup/ArmSort.git
cd ArmSort
python3 -m venv .venv
source .venv/bin/activate
python -m pip install PyQt5 PyYAML numpy opencv-python-headless paho-mqtt pytest
python GUI-For-Controller-Part/run_gui_sim.py
```

1. 在「总览」查看三台模拟机械臂，切到「实时监控」查看模拟视频。
2. 在「任务调度」选择一台在线设备，新增一项任务，选择物品类别和目标仓位后保存。
3. 切换任务的活跃状态，刷新页面确认修改已保存。模拟任务单独写入 `~/.smartarm/sim/arm_tasks.yml`。

关闭控制端后，可运行 `python GUI-For-Robot-Arm-Part/run_gui_sim.py` 体验单台设备的界面。两端各自生成模拟数据，验证跨节点通信请使用 [ROS 2 联调测试](#测试)。

## 系统架构

```mermaid
flowchart LR
    UI["多机控制端"] <-->|"任务配置"| Tasks[("任务 YAML")]
    Tasks --> Plan["ROS 2 规划与调度"]
    Plan -->|"注册表、状态、统计"| UI
    Driver["各机械臂的驱动节点"] -->|"图像、状态、注册信息"| Plan
    Plan -->|"ROS 2 Action"| Driver
    Local["机械臂端界面"] <-->|"本机状态与控制"| Driver
    Driver <-->|"MQTT"| Arm["机械臂控制器"]
```

| 模块 | 运行位置 | 主要职责 |
| --- | --- | --- |
| [多机控制端](GUI-For-Controller-Part/README.md) | 上位机 | 管理设备、查看视频、编辑任务、处理离线告警和查看分类统计 |
| [机械臂端](GUI-For-Robot-Arm-Part/README.md) | 每台设备的下位机 | 注册本机、检查状态、查看视频和监控任务 |
| [ROS 2 工作区](MainPart/README.md) | 上位机和下位机 | 提供规划、驱动、消息接口、启动文件和 MQTT 通信 |
| [测试](tests/) | 开发机 | 检查任务读写、界面、动作冲突、设备重连和图像传输 |

- **设备发现**。注册中心保留最新设备列表，后启动的节点可以直接获取快照。心跳监控区分设备忙碌和连接中断。
- **任务分配**。控制端允许每台设备最多启用四项任务。离线时，总览页会尝试把活跃任务转给有空位的可用设备。已知源设备型号时，只选择相同型号。
- **视频处理**。各机械臂的规划器共享推理模型。实时订阅只保留最新帧，发布端在没有订阅者时跳过编码。

## 实机部署

以下步骤以 **Ubuntu 22.04 和 ROS 2 Humble** 为例。使用系统 Python 的新终端，在上、下位机各自的仓库根目录执行。确保已安装 ROS 2、colcon、rosdep 和 PyQt5。

```bash
source /opt/ros/humble/setup.bash
rosdep install --from-paths MainPart/src --ignore-src -r -y
bash MainPart/build.sh
source MainPart/runit.sh
```

后续每个终端都要加载 ROS 2 环境和 `MainPart/runit.sh`。默认通信域为 30。多机部署时，所有节点需使用相同的 `ROS_DOMAIN_ID`，并允许跨主机 DDS 通信。脚本保留终端已设置的域和 `ROS_LOCALHOST_ONLY`。

> [!WARNING]
> 规划器发现设备后可能自动发送初始化动作。启动前请确认机械臂的运动范围内无人、无障碍物，硬件急停可用。软件停止会清空等待中的任务，已下发的预置动作仍可能继续执行。

### 上位机

规划器默认读取 `~/.smartarm/best.onnx`。首次部署可以复制仓库中的模型，以下命令保留已有文件。

```bash
mkdir -p ~/.smartarm
cp -n GUI-For-Controller-Part/model/best.onnx ~/.smartarm/best.onnx
bash MainPart/run_planning_arm_bringup.sh
```

在另一个已加载环境的终端中运行 `python3 GUI-For-Controller-Part/run_gui.py`。如需独立的 OpenCV 预览窗口，可在启动规划端时附加 `show_video:=true`。

### 下位机

1. 运行 `python3 GUI-For-Robot-Arm-Part/run_gui.py` 完成本机注册。每台机械臂使用唯一名称，例如 `Arm_A`。
2. 检查 `~/.smartarm/arm_info.yml` 中的 MQTT 地址、端口、话题和相机设备号，确认硬件控制器已就绪。
3. 在另一个已加载环境的终端中运行 `bash MainPart/run_driver_arm_bringup.sh`。回到上位机，核对设备状态、相机视野和仓位映射，再启用分拣任务。

### 配置与性能

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `model_path` | `~/.smartarm/best.onnx` | 上位机识别模型 |
| `task_file_path` | `~/.smartarm/arm_tasks.yml` | 控制端和规划器共用的任务文件 |
| `video_fps` | `30` | 视频发布帧率上限，范围 1 到 30 |
| `jpeg_quality` | `80` | JPEG 质量，范围 1 到 100 |
| `video_reliable` | `true` | 视频发布默认使用可靠传输 |
| `manual_status` | `false` | 默认结合 MQTT 连接判断设备状态，手动模式仅供调试 |

前两项写入上位机的 `~/.smartarm/config.yml`，相对路径以该目录为基准。其余为下位机启动参数。带宽受限且视频订阅者都支持尽力传输时，可用以下命令启动驱动，然后在现场复核识别率和延迟。

```bash
bash MainPart/run_driver_arm_bringup.sh video_fps:=15 jpeg_quality:=75 video_reliable:=false
```

## 测试

| 验证内容 | 执行命令 | 环境 |
| --- | --- | --- |
| 任务文件、界面、调度及模拟硬件 | `python -m pytest -q tests` | 离线试用的 Python 环境 |
| 注册恢复、心跳、统计服务、按需视频和离线清理 | `python3 tests/ros_smoke.py` | 已构建并加载 ROS 2 工作区的终端 |

联调脚本使用本机 ROS 域 108、临时配置和模拟图像，禁用动作工作线程。运行前请确认域 108 没有其他项目节点。测试不覆盖真实相机、机械臂动作精度或整机功耗。

## 常见问题

**设备恢复上线后，任务会自动转回吗？**

已转移的任务留在接收设备上，需要时可在控制端重新分配。停用的任务不参与自动转移。若多人同时修改同一设备的任务，保存时会提示刷新，避免覆盖他人的改动。

**如何判断流水线空闲？**

控制端检查处于 `AVAILABLE` 和 `BUSY` 的设备。所有参与设备都可用，且三秒后设备集合与状态仍一致时，界面才显示空闲。传送带电机的控制与联锁需要在现场单独验证。

## 开源许可

除另有声明的文件外，ArmSort 的项目代码采用 [GNU Affero 通用公共许可证第 3 版](LICENSE)（SPDX 标识符 `AGPL-3.0-only`）。允许学习、修改和商业使用。

- **分发软件时**，须保留版权和许可声明并附上许可证全文。分发受本许可约束的修改版时，须继续采用本许可，显著注明修改及日期。分发可执行文件时，须按第 6 条提供对应源码或获取方式。
- **通过网络提供修改版时**，如果用户可以通过网络与该版本远程交互，须按第 13 条在显著位置向这些用户提供免费获取该版本对应源码的途径。

第三方材料保留其原有许可。各 ROS 2 包的 `test/` 目录中带有 Open Source Robotics Foundation 版权声明的测试文件适用 [Apache-2.0](LICENSES/Apache-2.0.txt)。仓库附带的两份 `best.onnx` 内容相同，模型元数据标注为 [Ultralytics AGPL-3.0](https://ultralytics.com/license)。
