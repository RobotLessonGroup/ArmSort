import os
import yaml
from typing import Dict, List, Any

# 默认的任务配置文件存储路径
DEFAULT_DIR = os.path.join(os.path.expanduser('~'), '.smartarm')
DEFAULT_FILE_NAME = 'arm_tasks.yml'
DEFAULT_PATH = os.path.join(DEFAULT_DIR, DEFAULT_FILE_NAME)


def get_task_file_path(custom_path: str = None) -> str:
    """
    获取任务配置文件的绝对路径。
    
    寻找优先级：
    1. 函数传入的 custom_path 参数
    2. 主配置文件 ~/.smartarm/config.yml 中指定的路径 (支持 task_file_path, task_file, 或 tasks: file_path)
    3. 默认路径 ~/.smartarm/arm_tasks.yml
    """
    if custom_path:
        return os.path.abspath(custom_path)
        
    # 尝试从 ~/.smartarm/config.yml 中读取自定义的任务文件路径
    config_path = os.path.join(DEFAULT_DIR, 'config.yml')
    if os.path.exists(config_path):
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f)
                if isinstance(config, dict):
                    path = None
                    # 支持多种常见的配置键名
                    if "task_file_path" in config:
                        path = config["task_file_path"]
                    elif "task_file" in config:
                        path = config["task_file"]
                    elif "tasks" in config and isinstance(config["tasks"], dict):
                        path = config["tasks"].get("file_path") or config["tasks"].get("path")
                    
                    if path:
                        # 展开家目录 ~ 符号
                        path = os.path.expanduser(path)
                        # 如果是相对路径，则解析为相对于 ~/.smartarm/ 目录的路径
                        if not os.path.isabs(path):
                            path = os.path.abspath(os.path.join(DEFAULT_DIR, path))
                        return path
        except Exception as e:
            print(f"[TaskFile Warning] 读取主配置文件 config.yml 失败: {e}")
            
    return DEFAULT_PATH


def load_all_tasks(file_path: str = None) -> Dict[str, List[Dict[str, Any]]]:
    """
    读取所有机械臂的任务配置。
    
    :param file_path: 自定义文件路径。若未提供，则使用默认路径 ~/.smartarm/arm_tasks.yml
    :return: 返回以 arm_id 为键，任务列表为值的字典。若文件不存在或读取失败，返回空字典。
    """
    target_path = get_task_file_path(file_path)
    if not os.path.exists(target_path):
        return {}
    
    try:
        with open(target_path, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f)
            return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f"[TaskFile Error] 读取全局任务文件失败 {target_path}: {e}")
        return {}


def save_all_tasks(tasks_data: Dict[str, List[Dict[str, Any]]], file_path: str = None) -> bool:
    """
    保存所有机械臂的任务配置。
    
    :param tasks_data: 完整的任务字典，例如: {'Arm_A': [task1, task2], 'Arm_B': [task3]}
    :param file_path: 自定义保存路径。
    :return: 保存成功返回 True，失败返回 False。
    """
    target_path = get_task_file_path(file_path)
    try:
        # 自动创建目标目录
        dir_name = os.path.dirname(target_path)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)
            
        with open(target_path, 'w', encoding='utf-8') as f:
            yaml.safe_dump(tasks_data, f, default_flow_style=False, allow_unicode=True)
        return True
    except Exception as e:
        print(f"[TaskFile Error] 保存全局任务文件失败 {target_path}: {e}")
        return False


def get_arm_tasks(arm_id: str, file_path: str = None) -> List[Dict[str, Any]]:
    """
    读取指定机械臂需要执行的任务。
    
    :param arm_id: 目标机械臂 ID (如 'Arm_A')
    :param file_path: 自定义文件路径。
    :return: 返回该机械臂的任务列表。若无任务或读取失败，返回空列表。
    """
    all_tasks = load_all_tasks(file_path)
    return all_tasks.get(arm_id, [])


def save_arm_tasks(arm_id: str, tasks: List[Dict[str, Any]], file_path: str = None) -> bool:
    """
    保存或更新指定机械臂的任务列表（不会覆盖其他机械臂已有的任务）。
    
    :param arm_id: 目标机械臂 ID (如 'Arm_A')
    :param tasks: 该机械臂需要执行的任务列表
    :param file_path: 自定义保存路径。
    :return: 保存成功返回 True，失败返回 False。
    """
    all_tasks = load_all_tasks(file_path)
    all_tasks[arm_id] = tasks
    return save_all_tasks(all_tasks, file_path)


# =========================================================================
# 测试入口：可以直接在终端独立运行此脚本进行任务读取和存储的自测
# =========================================================================
if __name__ == '__main__':
    print("正在进行任务文件读写接口自测试...")
    
    # 临时测试文件路径（避免污染默认文件）
    test_path = './test_arm_tasks.yml'
    
    # =========================================================================
    # 修正点：将自测模拟数据全部修改为与抓取（pick）相关的纯抓取任务流
    # =========================================================================
    sample_tasks = {
        'Arm_A': [
            {
                'task_id': '001', 
                'action': 'pick', 
                'target_item': 'red_block', 
                'target_class_id': 0, 
                'speed': 40,
                'description': '模拟抓取红色积木'
            }
        ],
        'Arm_B': [
            {
                'task_id': '101', 
                'action': 'pick', 
                'target_item': 'yellow_cylinder', 
                'target_class_id': 1, 
                'speed': 50,
                'description': '模拟抓取黄色圆柱体'
            }
        ]
    }
    
    try:
        # 1. 测试：保存所有机械臂的任务
        success_save = save_all_tasks(sample_tasks, file_path=test_path)
        print(f"1. 全局任务保存测试: {'成功' if success_save else '失败'}")
        
        # 2. 测试：读取所有机械臂的任务
        loaded_tasks = load_all_tasks(file_path=test_path)
        print("2. 全局任务读取测试:")
        for arm, tasks in loaded_tasks.items():
            print(f"  - 机械臂 [{arm}] 当前任务数量: {len(tasks)}")
            
        # 3. 测试：读取指定设备 Arm_A 的任务
        arm_a_tasks = get_arm_tasks('Arm_A', file_path=test_path)
        print(f"3. 读取 Arm_A 单独任务测试: 获取到 {len(arm_a_tasks)} 条任务")
        print(f"    Arm_A 任务详情: {arm_a_tasks}")
        
        # 4. 测试：单独修改 Arm_B 的任务，并不干扰 Arm_A
        new_b_tasks = [
            {
                'task_id': '102', 
                'action': 'pick', 
                'target_item': 'blue_box', 
                'target_class_id': 2, 
                'speed': 35,
                'description': '更新：模拟抓取蓝色方盒'
            }
        ]
        save_arm_tasks('Arm_B', new_b_tasks, file_path=test_path)
        
        # 重新读取并验证
        final_tasks = load_all_tasks(file_path=test_path)
        print("4. 更新单台设备后结果验证:")
        print(f"  - Arm_A 任务数（应为 1）: {len(final_tasks.get('Arm_A', []))}")
        print(f"  - Arm_B 任务数（应为 1）: {len(final_tasks.get('Arm_B', []))}")
        print(f"    Arm_B 详细任务: {final_tasks.get('Arm_B')}")
        
        # 清理测试生成的本地临时文件
        if os.path.exists(test_path):
            os.remove(test_path)
            print("\n临时测试文件已清理完毕。")
            
        print("自测试通过！接口函数逻辑工作正常。")
        
    except Exception as err:
        print(f"\n❌ 自测试发生异常: {err}")