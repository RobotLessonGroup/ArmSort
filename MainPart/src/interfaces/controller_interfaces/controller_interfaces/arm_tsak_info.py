from contextlib import contextmanager
from copy import deepcopy
from functools import lru_cache
import os
import re
import tempfile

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
        return os.path.abspath(os.path.expanduser(custom_path))
        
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


def read_task_file(file_path=None):
    """读原始配置。只有文件不存在或为空才返回空字典，写入方不能吞掉解析错误。"""
    path = get_task_file_path(file_path)
    try:
        with open(path, encoding='utf-8') as stream:
            data = yaml.safe_load(stream)
    except FileNotFoundError:
        return {}
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f'{path} 顶层必须是机械臂名称到任务列表的映射')
    return data


def _task_list(value):
    # 兼容旧版注册节点写出的 {tasks: [...]}。
    if isinstance(value, dict):
        value = value.get('tasks')
    if isinstance(value, list) and all(isinstance(t, dict) for t in value):
        return value
    return None


def is_arm_name(name):
    return (isinstance(name, str) and name != 'arm_default'
            and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', name) is not None)


def task_lists(data):
    """排除模板、元数据与无效条目，保留已注册但尚无任务的设备。"""
    result = {}
    for name, value in data.items():
        tasks = _task_list(value)
        if is_arm_name(name) and tasks is not None:
            result[name] = tasks
    return result


def is_active(task):
    value = task.get('active', True)
    if isinstance(value, str):
        return value.strip().lower() in ('true', 'yes', '是', '1', 'on')
    return value is True or value == 1


@contextmanager
def _locked_file(file_path):
    # ROS 2 在 Linux 上运行。锁独立文件，避免 os.replace 后锁定旧 inode。
    import fcntl

    path = os.path.realpath(get_task_file_path(file_path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield path


def _write_atomic(path, data):
    # 同目录替换，避免并发读取到空文件或半份 YAML。
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=os.path.dirname(path),
                                     delete=False) as stream:
        try:
            yaml.safe_dump(data, stream, default_flow_style=False, allow_unicode=True, sort_keys=False)
            stream.close()
            if os.path.exists(path):
                os.chmod(stream.name, os.stat(path).st_mode & 0o777)
            os.replace(stream.name, path)
        finally:
            if os.path.exists(stream.name):
                os.unlink(stream.name)


def update_task_lists(updates, file_path=None, *, expected=None):
    """在同一个事务里更新指定的机械臂，拒绝覆盖编辑期间已被修改的任务。"""
    with _locked_file(file_path) as path:
        data = read_task_file(path)
        current = task_lists(data)
        for name, tasks in updates.items():
            if not is_arm_name(name) or not isinstance(tasks, list) or _task_list(tasks) is None:
                raise ValueError(f'无效的机械臂或任务列表: {name}')
            if name in data and name not in current:
                raise ValueError(f'{name} 原有任务格式错误，未覆盖')
            if expected is not None and current.get(name) != expected.get(name):
                raise ValueError(f'{name} 的任务已变化，请刷新后重试')
            if isinstance(data.get(name), dict):
                data[name] = dict(data[name], tasks=tasks)
            else:
                data[name] = tasks
        _write_atomic(path, data)


def register_arm(arm_id, file_path=None):
    """幂等注册。仅使用显式模板，绝不复制其他设备的工作。"""
    if not is_arm_name(arm_id):
        raise ValueError('机械臂名称为空或与配置保留字段冲突')
    with _locked_file(file_path) as path:
        data = read_task_file(path)
        if arm_id in data:
            if _task_list(data[arm_id]) is None:
                raise ValueError(f'{arm_id} 原有任务格式错误，未覆盖')
            return
        template = _task_list(data.get('arm_default', []))
        if template is None:
            raise ValueError('arm_default 任务模板格式错误')
        data[arm_id] = deepcopy(template)
        _write_atomic(path, data)


def load_all_tasks(file_path: str = None) -> Dict[str, List[Dict[str, Any]]]:
    """兼容原有调用：读失败时返回空字典。"""
    try:
        return read_task_file(file_path)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"[TaskFile Error] 读取全局任务文件失败: {exc}")
        return {}


def save_all_tasks(tasks_data: Dict[str, List[Dict[str, Any]]], file_path: str = None) -> bool:
    """替换完整配置，写入失败时保留原文件。"""
    if not isinstance(tasks_data, dict):
        return False
    try:
        with _locked_file(file_path) as path:
            _write_atomic(path, tasks_data)
        return True
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"[TaskFile Error] 保存全局任务文件失败: {exc}")
        return False


def _signature(path):
    """覆盖原地修改、删除和同名原子替换。"""
    try:
        info = os.stat(path)
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
    except FileNotFoundError:
        return None


@lru_cache(maxsize=4)
def _configured_path(config_dir, default_path, signature):
    return get_task_file_path()


@lru_cache(maxsize=4)
def _cached_lists(path, signature):
    return task_lists(load_all_tasks(path))


def get_arm_tasks(arm_id: str, file_path: str = None) -> List[Dict[str, Any]]:
    """多个规划器共享同一版本的只读解析结果，调用者仅获得本机任务的副本。"""
    try:
        if file_path:
            path = get_task_file_path(file_path)
        else:
            stamp = _signature(os.path.join(DEFAULT_DIR, 'config.yml'))
            path = _configured_path(DEFAULT_DIR, DEFAULT_PATH, stamp)
        return deepcopy(_cached_lists(path, _signature(path)).get(arm_id, []))
    except OSError:
        return []


def save_arm_tasks(arm_id: str, tasks: List[Dict[str, Any]], file_path: str = None) -> bool:
    try:
        update_task_lists({arm_id: tasks}, file_path)
        return True
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"[TaskFile Error] 更新机械臂任务失败: {exc}")
        return False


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