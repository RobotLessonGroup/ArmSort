from .hqyj_mqtt import MQTTClient
import time

class ArmActionPack:

    @classmethod
    def bow(cls, mqtt_client: MQTTClient):
        mqtt_client.arm_servo_control([1], [500], 2000)
        time.sleep(0.5)
        mqtt_client.arm_servo_control([2], [350], 2000)
        time.sleep(0.5)
        mqtt_client.arm_servo_control([4], [350], 2000)
        time.sleep(0.5)
        mqtt_client.arm_servo_control([4], [500], 2000)
        time.sleep(0.5)
        mqtt_client.arm_servo_control([2], [500], 2000)
        time.sleep(0.5)
        mqtt_client.arm_servo_control([1], [500], 2000)

    @classmethod
    def standby_and_release_claw(cls, mqtt_client: MQTTClient):
        """处于预备状态，然后松开爪子"""
        mqtt_client.arm_group_control(0, 1)

    @classmethod
    def pick_up_from_position_1(cls, mqtt_client: MQTTClient):
        """抓起位置 1 的东西"""
        mqtt_client.arm_group_control(1, 1)

    @classmethod
    def pick_up_from_position_2(cls, mqtt_client: MQTTClient):
        """抓起位置 2 的东西"""
        mqtt_client.arm_group_control(2, 1)

    @classmethod
    def pick_up_from_position_3(cls, mqtt_client: MQTTClient):
        """抓起位置 3 的东西"""
        mqtt_client.arm_group_control(3, 1)

    @classmethod
    def pick_up_from_position_4(cls, mqtt_client: MQTTClient):
        """抓起位置 4 的东西"""
        mqtt_client.arm_group_control(4, 1)

    @classmethod
    def place_at_position_5(cls, mqtt_client: MQTTClient):
        """放在位置 5"""
        mqtt_client.arm_group_control(5, 1)

    @classmethod
    def place_at_position_6(cls, mqtt_client: MQTTClient):
        """放在位置 6"""
        mqtt_client.arm_group_control(6, 1)

    @classmethod
    def place_at_position_7(cls, mqtt_client: MQTTClient):
        """放在位置 7"""
        mqtt_client.arm_group_control(7, 1)

    @classmethod
    def place_at_position_8(cls, mqtt_client: MQTTClient):
        """放在位置 8"""
        mqtt_client.arm_group_control(8, 1)

    @classmethod
    def restore_initial_state(cls, mqtt_client: MQTTClient):
        """恢复初始状态"""
        mqtt_client.arm_group_control(9, 1)

    @classmethod
    def pick_up_and_place(cls, mqtt_client: MQTTClient, pick_position: int, place_position: int):
        """抓取并放置"""
        if pick_position not in range(1, 5) or place_position not in range(5, 9):
            raise ValueError("抓取位置应在 1-4，放置位置应在 5-8")
        
        # 抓取动作
        mqtt_client.arm_group_control(pick_position, 1)
        time.sleep(5)  # 等待抓取完成
        
        # 放置动作
        mqtt_client.arm_group_control(place_position, 1)
        time.sleep(5)  # 等待放置完成