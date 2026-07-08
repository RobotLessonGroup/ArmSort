# GUI-Part

机械臂多机控制端 —— 基于 PyQt5 的 ROS 2 图形化控制界面。

## 环境依赖

- Python 3.8+
- PyQt5

```bash
pip install PyQt5
```

## 项目结构

```
GUI-Part/
├── app.py                            # QApplication 入口
├── main_window.py                    # 主窗口（顶栏、侧栏、页面栈、状态栏）
├── run_gui.py                        # 启动脚本
├── run_gui_sim.py                    # 模拟启动脚本
├── pages/
│   ├── device_page.py                # 设备管理页
│   ├── monitor_page.py               # 实时监控页
│   ├── control_page.py               # 动作控制页
│   ├── vision_page.py                # 视觉检测页
│   └── settings_page.py              # 系统设置页
├── widgets/
│   ├── action_button.py              # 动作按钮组件
│   ├── connection_status_widget.py   # 连接状态指示器
│   ├── status_card.py                # 状态卡片组件
│   └── video_widget.py               # 视频显示组件
├── detectors/
│   ├── base_detector.py              # 检测器基类
│   ├── yolo_detector.py              # YOLO 目标检测
│   ├── mock_detector.py              # 模拟检测器
│   └── detector_factory.py           # 检测器工厂
├── style/
│   ├── theme_manager.py              # 主题管理器（light/dark 切换）
│   ├── theme.qss                     # 暗色主题 QSS
│   └── light_theme.qss               # 浅色主题 QSS
├── interfaces/                       # ROS 2 通信层
│   ├── Communication/
│   │   ├── action_controller.py      # 动作指令通信
│   │   ├── gui_registration_controller.py # GUI 注册/心跳/ACK
│   │   ├── image_controller.py       # 图像流通信
│   │   ├── register_controller.py    # 设备注册通信（topic + service）
│   │   └── status_controller.py      # 状态查询通信
│   ├── YOLO/
│   │   ├── labels.py                 # YOLO 标签定义
│   │   └── predict_single_image.py   # 单帧推理
│   └── _ros_stub.py                  # ROS 2 桩模块
└── model/                            # YOLO 模型文件目录
```

## 页面功能

| 页面 | 功能 |
|------|------|
| 设备管理 | 订阅 /registered_arms_list 实时推送 + /get_registered_arms 服务回退 |
| 实时监控 | 订阅 /global_arm_status + 实时视频流展示 |
| 动作控制 | 发布 /planning_command 下发动作指令 |
| 视觉检测 | YOLO 目标检测，识别物体并标注 |
| 系统设置 | 主题切换（日间/夜间）、检测器切换、系统配置 |

## 运行方式

### 方式一：真实 ROS 2 模式

需要已安装并 source ROS 2 环境（rclpy 可用）：

```bash
python run_gui.py
```

### 方式二：模拟模式运行

注入模拟数据：3 台虚拟机械臂、模拟视频流（彩色测试画面）、模拟在线状态。无需任何 ROS 2 或硬件环境：

```bash
python run_gui_sim.py
```

### 方式三：直接导入运行

在 Python 脚本或交互环境中：

```python
import sys
sys.path.insert(0, "<GUI-Part 项目根目录>")

from app import main
sys.exit(main())
```

## 主题切换

GUI 支持 **日间（light）** 和 **夜间（dark）** 两种主题：

- 点击顶栏 **"夜间"** / **"日间"** 按钮即可实时切换
- 主题选择会自动持久化保存，下次启动时生效
- QSS 样式文件位于 `style/` 目录

## ROS 2 兼容说明

- 本 GUI 通过 `interfaces/_ros_stub.py` 桩模块实现了无 ROS 2 环境的兼容运行
- 在安装了 ROS 2 的环境中，桩模块不会干扰真实的 `rclpy` 导入
- 通信层（`interfaces/Communication/`）通过 ROS 2 topic/service/action 与 MainPart 后端交互

### GUI ↔ 注册中心 通信协议

| 话题 | 方向 | 说明 |
|------|------|------|
| `/gui_status` | GUI → 注册中心 | register / heartbeat(2.5s) / unregister |
| `/gui_registration_guide` | 注册中心 → GUI | 未配置设备引导，GUI 自动 ACK |
| `/gui_registration_ack` | GUI → 注册中心 | 确认收到引导 `{"serial_no": "xxx"}` |
| `/registered_arms_list` | 注册中心 → GUI | TRANSIENT_LOCAL 推送设备列表 |
| `/get_registered_arms` | GUI → 注册中心 | 服务调用回退方式 |

## 常见问题

### Qt 平台插件报错 (Could not load the Qt platform plugin "xcb")

当同时安装了 `opencv-python` 和 `PyQt5` 时，cv2 自带的 Qt 插件会覆盖系统路径，导致 PyQt5 找不到 xcb 平台插件。

**错误信息：**
```
qt.qpa.plugin: Could not load the Qt platform plugin "xcb" in
"~/.local/lib/python3.10/site-packages/cv2/qt/plugins" even though it was found.
```

**解决方案（已内置）：**
启动脚本已在 cv2 导入后、QApplication 创建前自动清除 cv2 设置的错误路径，该问题应不再出现。

**手动解决方案（如果问题仍然存在）：**
```bash
# 临时清除环境变量后启动
unset QT_QPA_PLATFORM_PLUGIN_PATH
python3 run_gui_sim.py

# 或者显式指定系统 Qt 插件路径
export QT_QPA_PLATFORM_PLUGIN_PATH=/usr/lib/x86_64-linux-gnu/qt5/plugins
python3 run_gui_sim.py
```
