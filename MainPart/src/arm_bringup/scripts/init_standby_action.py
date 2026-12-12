#!/usr/bin/env python3
"""Send a standalone standby command over MQTT when explicitly requested."""
import sys
import yaml
import os

from arm_sdk.hqyj_mqtt import MQTTClient


def main():
    robot_name = sys.argv[1] if len(sys.argv) > 1 else "default_arm"

    # 读取配置文件获取 MQTT 参数
    config_path = os.path.expanduser("~/.smartarm/arm_info.yml")
    mqtt_ip = "127.0.0.1"
    mqtt_port = 1883
    state_topic = "state"
    control_topic = "control"

    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f) or {}
            mqtt = config.get("mqtt", {})
            mqtt_ip = mqtt.get("ip", "127.0.0.1")
            mqtt_port = mqtt.get("port", 1883)
            state_topic = mqtt.get("state_topic", "state")
            control_topic = mqtt.get("control_topic", "control")
        except Exception as e:
            print(f"[init] 读取配置文件失败，使用默认 MQTT 参数: {e}")

    print(f"[init] 连接 MQTT {mqtt_ip}:{mqtt_port}，发送初始化指令 command=0...")
    client = MQTTClient(mqtt_ip, mqtt_port, state_topic, control_topic)
    try:
        if not client.wait_until_connected():
            raise ConnectionError("MQTT 连接超时，未发送初始化指令")
        client.arm_group_control(0, 1)
        print(f"[init] 已向 {robot_name} 发送初始化指令 command=0 (standby_and_release_claw)")
    finally:
        client.disconnect()


if __name__ == '__main__':
    main()
