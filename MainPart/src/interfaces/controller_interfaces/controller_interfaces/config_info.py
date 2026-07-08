import os
import yaml


def get_config_path():
    """
    获取家目录 ~/.smartarm/ 下的 config.yml 路径
    """
    return os.path.expanduser(os.path.join("~", ".smartarm", "config.yml"))


def read_config(config_file=None):
    """
    读取 ~/.smartarm/config.yml
    """
    if config_file is None:
        config_file = get_config_path()

    if not os.path.exists(config_file):
        return {}

    try:
        with open(config_file, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
            return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f"读取配置文件 {config_file} 失败: {e}")
        return {}


def write_config(config_data, config_file=None):
    """
    写入 ~/.smartarm/config.yml。
    如果家目录下的 .smartarm 文件夹不存在，会自动创建。
    """
    if config_file is None:
        config_file = get_config_path()

    try:
        # 自动创建家目录下的 .smartarm 文件夹
        dir_name = os.path.dirname(config_file)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)

        with open(config_file, "w", encoding="utf-8") as f:
            yaml.safe_dump(
                config_data,
                f,
                default_flow_style=False,
                allow_unicode=True,
                sort_keys=False,
            )
        return True
    except Exception as e:
        print(f"写入配置文件 {config_file} 失败: {e}")
        return False


def get_model_path(config_file=None):
    """
    获取模型路径。
    1. 如果 config.yml 中配置了模型路径，则读取它（支持相对路径如 'best.onnx'，会自动补全为 '~/.smartarm/best.onnx'）。
    2. 如果 config.yml 中未配置路径，则默认返回家目录下的 '~/.smartarm/best.onnx' 作为默认路径。
    """
    if config_file is None:
        config_file = get_config_path()

    config = read_config(config_file)
    path = None

    # 读取配置中的路径
    if "model_path" in config:
        path = config["model_path"]
    else:
        model_cfg = config.get("model")
        if isinstance(model_cfg, dict):
            path = model_cfg.get("path")

    config_dir = os.path.dirname(os.path.abspath(config_file))

    # 如果配置文件里没有写模型路径，默认返回 ~/.smartarm/best.onnx
    if not path:
        return os.path.join(config_dir, "best.onnx")

    # 展开 ~ 符号并处理相对路径
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        path = os.path.abspath(os.path.join(config_dir, path))

    return path


def set_model_path(model_path, config_file=None):
    """
    设置并保存模型路径至 ~/.smartarm/config.yml
    """
    if config_file is None:
        config_file = get_config_path()

    config = read_config(config_file)

    if "model" in config and isinstance(config["model"], dict):
        config["model"]["path"] = model_path
        if "model_path" in config:
            config["model_path"] = model_path
    else:
        config["model_path"] = model_path

    return write_config(config, config_file)


# ==================== 本地功能测试 ====================
if __name__ == "__main__":
    print("--- 开始测试 config_info.py (路径已绑定至家目录 ~/.smartarm/) ---")

    resolved_config_path = get_config_path()
    print(f"配置文件保存目标: {resolved_config_path}")

    # 1. 测试读取
    current_path = get_model_path()
    print(f"1. 读取到的完整模型路径: {current_path}")

    # 2. 测试写入
    test_filename = "best.onnx"
    print(f"2. 写入配置信息 '{test_filename}' 到配置文件中...")
    success = set_model_path(test_filename)

    if success:
        print("   -> 成功创建文件夹并保存配置。")
        # 3. 验证读取
        updated_path = get_model_path()
        print(f"3. 重新读取并补全后的完整路径为: {updated_path}")
    else:
        print("   -> 写入失败。")