from Communication.action_controller import ActionController
import time

def main():
    # 1. 实例化控制器（内部会自动初始化 rclpy 并建立发布者长连接）
    controller = ActionController()

    print("准备发送第一条动作...")
    # 2. 像普通函数一样调用（此时发布者处于长连接状态，调用瞬间即可发出）
    controller.send_command(command="init", robot_name="Arm_A")
    
    time.sleep(3.0) # 等待动作执行完毕
    
    print("准备发送第二条动作...")
    controller.send_command(command="bow", robot_name="Arm_A")

    # 3. 运行结束时清理（如果它是独立启动的）
    controller.destroy()

if __name__ == '__main__':
    main()