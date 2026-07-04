#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import subprocess
from datetime import datetime

def get_lshw_serial() -> str:
    """
    通过运行 sudo lshw -class system 获取系统序列号 (serial)。
    
    :return: 成功时返回序列号字符串，失败或未找到时返回空字符串 ""
    """
    cmd = ["sudo", "lshw", "-class", "system"]
    try:
        # 限制执行超时时间，避免因 sudo 权限导致无限挂起
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                line = line.strip()
                if line.startswith("serial:"):
                    parts = line.split(":", 1)
                    if len(parts) > 1:
                        return parts[1].strip()
    except Exception:
        pass
    return ""

def create_arm_config(
    name: str, 
    arm_type: str, 
    serial_no: str = None, 
    production_date: str = None, 
    save_path: str = None
) -> str:
    """
    生成并保存机械臂配置文件。可被外部作为接口直接调用。
    
    :param name: 机械臂名称 (如 "Arm_A")
    :param arm_type: 机械臂类型 (如 "6-DOF-Arm" 或 "Magnetic-suction-cup")
    :param serial_no: 序列号。若为 None，则尝试自动通过 lshw 获取；若获取不到，则使用 "UNKNOWN_SERIAL"
    :param production_date: 生产日期 (YYYY-MM-DD)。若为 None，则默认为当天
    :param save_path: 文件保存路径。若为 None，则默认为 ~/.smartarm/arm_info.yml
    :return: 成功保存的文件绝对路径
    """
    # 1. 处理序列号
    if not serial_no:
        serial_no = get_lshw_serial() or "UNKNOWN_SERIAL"
    
    # 2. 处理日期
    if not production_date:
        production_date = datetime.now().strftime("%Y-%m-%d")
        
    # 3. 规范化机械臂类型 (将 "6-DOF-Arm" 转换为 "6-DOF"，或保持其他原样)
    if arm_type in ["6-DOF-Arm", "6-DOF"]:
        normalized_type = "6-DOF"
    else:
        normalized_type = arm_type

    # 4. 组装 YAML 内容
    yaml_content = f"""# ~/.smartarm/arm_info.yml

# 下位机基本信息 (使用标准的嵌套键值对结构，无减号)
normal:
  name: "{name}"
  serial_no: "{serial_no}"
  production_date: "{production_date}"
  types_of_robotic_arms: "{normalized_type}"

# 网络通信配置
mqtt:
  ip: "127.0.0.1"
  port: 1883
  state_topic: "state"
  control_topic: "control"
"""

    # 5. 计算并创建目标路径
    if not save_path:
        target_dir = os.path.expanduser("~/.smartarm")
        save_path = os.path.join(target_dir, "arm_info.yml")
    else:
        save_path = os.path.abspath(save_path)
        target_dir = os.path.dirname(save_path)
        
    os.makedirs(target_dir, exist_ok=True)
    
    # 6. 写入文件
    with open(save_path, "w", encoding="utf-8") as f:
        f.write(yaml_content)
        
    return save_path


# ==========================================
# 以下部分仅在直接运行该脚本时生效，用于本地调试与交互式测试
# ==========================================
if __name__ == "__main__":
    print("=== 进入 register 模块调试模式 ===")
    
    # 1. 测试自动获取序列号接口
    print("正在尝试读取硬件序列号...")
    auto_serial = get_lshw_serial()
    if auto_serial:
        print(f"成功获取硬件序列号: {auto_serial}")
    else:
        print("未检测到硬件序列号，调试过程将使用默认/手动输入值。")
    
    # 2. 交互式输入数据进行接口测试
    arm_name = input("\n请输入机械臂名称 (例如 Arm_A): ").strip()
    while not arm_name:
        arm_name = input("名称不能为空，请重新输入: ").strip()
        
    print("\n请选择机械臂类型:")
    print("1. 6-DOF-Arm")
    print("2. Magnetic-suction-cup")
    
    selected_type = ""
    while True:
        choice = input("请输入序号 (1-2): ").strip()
        if choice == '1':
            selected_type = "6-DOF-Arm"
            break
        elif choice == '2':
            selected_type = "Magnetic-suction-cup"
            break
        else:
            print("输入无效，请重新输入。")
            
    # 3. 模拟调用核心接口生成配置
    try:
        # 如果自动读取到了序列号则传入，否则传入 None 让接口自行处理
        param_serial = auto_serial if auto_serial else None
        
        saved_file = create_arm_config(
            name=arm_name, 
            arm_type=selected_type, 
            serial_no=param_serial
        )
        
        print(f"\n[调试成功] 配置文件已生成并写入至: {saved_file}")
        
        # 打印文件内容验证
        with open(saved_file, "r", encoding="utf-8") as f:
            print("\n--- 生成的文件内容预览 ---")
            print(f.read())
            print("-------------------------")
            
    except Exception as e:
        print(f"\n[调试失败] 生成配置时抛出异常: {e}")