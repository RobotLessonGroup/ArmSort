# src/interfaces/arm_sdk/arm_sdk/arm_info.py

import os
import yaml

def get_raw_yaml_config():
    """
    自适应寻找并加载原始的 YAML 配置文件数据
    """
    # 1. 优先查找用户主目录 (~/.smartarm/arm_info.yml)
    home_dir = os.path.expanduser('~')
    config_path = os.path.join(home_dir, '.smartarm', 'arm_info.yml')
    
    # 2. 如果主目录中不存在，尝试在当前工作目录下查找 (./.smartarm/arm_info.yml)
    if not os.path.exists(config_path):
        config_path = os.path.join(os.getcwd(), '.smartarm', 'arm_info.yml')

    # 3. 如果依然不存在，抛出明确的异常路径提示
    if not os.path.exists(config_path):
        raise FileNotFoundError(
            f"未能找到机械臂本地配置文件。\n"
            f"请确保该文件存在于以下路径之一:\n"
            f"  - {os.path.join(home_dir, '.smartarm', 'arm_info.yml')}\n"
            f"  - {os.path.join(os.getcwd(), '.smartarm', 'arm_info.yml')}"
        )

    # 4. 加载并解析 YAML 文件
    with open(config_path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
        
    return data


def flatten_list(target_list):
    """
    辅助函数：将带有减号的列表形式字典扁平化为普通字典。
    例如：将 [{'name': 'Arm_A'}, {'serial_no': 'SN01'}] 
    自动转换为：{'name': 'Arm_A', 'serial_no': 'SN01'}
    """
    flat_dict = {}
    if isinstance(target_list, list):
        for item in target_list:
            if isinstance(item, dict):
                flat_dict.update(item)
    return flat_dict


def get_arm_info():
    """
    自适应格式化配置读取函数（供 ROS 2 驱动节点导入使用）。
    自动处理列表和字典格式差异，返回统一、便于 Key 直接读取的标准嵌套字典。
    """
    try:
        raw_data = get_raw_yaml_config()
        if not raw_data:
            return {}
        
        parsed_data = {}

        # 1. 解析 normal (下位机信息) 节点
        raw_normal = raw_data.get('normal', {})
        if isinstance(raw_normal, list):
            # 兼容处理 `- name: "Arm_A"` 的列表结构
            parsed_data['normal'] = flatten_list(raw_normal)
        elif isinstance(raw_normal, dict):
            # 处理标准 `name: "Arm_A"` 键值对结构
            parsed_data['normal'] = raw_normal
        else:
            parsed_data['normal'] = {}

        # 2. 解析 mqtt (网络通信) 节点
        raw_mqtt = raw_data.get('mqtt', {})
        if isinstance(raw_mqtt, list):
            parsed_data['mqtt'] = flatten_list(raw_mqtt)
        elif isinstance(raw_mqtt, dict):
            parsed_data['mqtt'] = raw_mqtt
        else:
            parsed_data['mqtt'] = {}

        return parsed_data

    except Exception as e:
        # 将异常信息抛出，交由 ROS 2 节点主入口捕获并打印 warning 日志
        raise RuntimeError(f"解析 arm_info.yml 失败: {str(e)}")


# =========================================================================
# 测试入口：可以直接在终端独立运行此脚本进行 YAML 配置和路径的调试
# 运行命令: python3 src/interfaces/arm_sdk/arm_sdk/arm_info.py
# =========================================================================
if __name__ == '__main__':
    print("正在进行 arm_info.py 配置读取自测试...")
    try:
        # 获取格式化后的配置数据
        info = get_arm_info()
        print("\n--- 读取并解析成功！解析后的标准数据结构如下 ---")
        import pprint
        pprint.pprint(info)
        
        # 模拟节点端的数据字段提取测试
        normal_data = info.get('normal', {})
        mqtt_data = info.get('mqtt', {})
        print("\n--- 数据字段模拟提取测试 ---")
        print(f" 机器人名称: {normal_data.get('name', '未找到')}")
        print(f" 机器人序列号: {normal_data.get('serial_no', '未找到')}")
        print(f" 出厂日期: {normal_data.get('production_date', '未找到')}")
        print(f" 机械臂类型: {normal_data.get('types_of_robotic_arms', '未找到')}")
        print(f" MQTT 代理 IP: {mqtt_data.get('ip', '未找到')}")
        print(f" MQTT 监听端口: {mqtt_data.get('port', '未找到')}")
        print("自测试通过！代码及配置无语法和兼容性错误。")
        
    except Exception as err:
        print(f"\n❌ 自测试失败: {err}")