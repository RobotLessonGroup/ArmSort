from Communication.register_controller import get_registered_arms, get_machine_details, is_machine_online

def main():
    # 1. 获取注册中心的所有已注册机械臂信息
    arms = get_registered_arms(timeout_sec=2.0)
    
    if not arms:
        print("未能获取到任何已注册机械臂信息。")
        return
    
    print("已注册机械臂信息:")
    for sn, info in arms.items():
        print(f"序列号: {sn}, 名称: {info.get('name')}, IP: {info.get('ip')}, 端口: {info.get('port')}")
    
    # 2. 检查某个机械臂是否在线
    test_name_or_sn = list(arms.keys())[0]  # 取第一个
    online_status = is_machine_online(test_name_or_sn)
    print(f"机械臂 '{test_name_or_sn}' 在线状态: {'在线' if online_status else '离线'}")

    # 3. 获取某个机械臂的详细信息
    details = get_machine_details(test_name_or_sn)
    if details:
        print(f"机械臂 '{test_name_or_sn}' 详细信息: {details}")

if __name__ == '__main__':
    main()