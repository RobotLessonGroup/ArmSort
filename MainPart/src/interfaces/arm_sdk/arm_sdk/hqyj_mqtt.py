# -*- coding: utf-8 -*-
# @Time    : 2023/5/10 10:49
# @Author  : Project Contributor
# @File    : main.py
# @Description :用户的MQTT的类，用于连接、订阅与发布

from threading import Event
import json
import paho.mqtt.client as mqtt


class MQTTClient:
    """
    mqtt
    """

    def __init__(self, target_ip, default_port, sub_topic, pub_topic, q_mqtt_data=None):
        """
        初始化
        :param target_ip: mqtt服务器IP
        :param default_port: mqtt端口号
        :param sub_topic: sub的topic
        :param pub_topic: pub的topic
        """
        self.sub_topic = sub_topic
        self.pub_topic = pub_topic
        self.message = ""
        self._connected = Event()
        if hasattr(mqtt, "CallbackAPIVersion"):
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        else:
            self.client = mqtt.Client()
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message
        self.client.on_disconnect = self.on_disconnect
        self.client.connect_async(target_ip, int(default_port))
        self.client.loop_start()

    @property
    def mqtt_conn_status(self):
        return "AVAILABLE" if self.client.is_connected() else "OFFLINE"

    def on_connect(self, client, userdata, flags, rc, properties=None):
        # 每次重连都需要重新订阅。
        if rc == 0:
            client.subscribe(self.sub_topic, qos=0)
            self._connected.set()
        else:
            print(f"MQTT connection failed: {rc}")

    def on_disconnect(self, client, userdata, *args):
        self._connected.clear()

    def wait_until_connected(self, timeout=5.0):
        return self._connected.wait(timeout)

    def disconnect(self):
        self.client.disconnect()
        self.client.loop_stop()

    def on_message(self, client, userdata, msg):
        """
        接收数据
        :param client: MQTT client实例
        :param userdata:
        :param msg: 接收到的信息
        :return: none
        """
        pass
        # self.q_mqtt_data.put(json.loads(msg.payload))  # 将接收到的MQTT数据解码后加入消息队列



    def send_mqtt(self, data):
        """
        发送mqtt
        :param data: 发送的数据
        :return: none
        """
        result = self.client.publish(self.pub_topic, payload=data, qos=0)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionError(f"MQTT 发布失败: {mqtt.error_string(result.rc)}")

    def arm_servo_control(self, servo_id: list, angle: list, move_time: int):
        """
        控制机械臂舵机转动到指定角度，并在指定时间内完成。

        参数:
            servo_id (list): 舵机 ID 列表。
            angle (list): 对应的目标角度列表（范围 0~1000）。
            move_time (int): 运动时间（毫秒）。

        一些研究：
            servo_id = 1 时，控制的是底部的旋转，angle = 500 是面对计算机（实验箱里面的）屏幕
            servo_id = 2 时，控制的是第一个关节的俯仰，angle = 0 是俯下，angle = 500 是直立，angle = 1000 是反方向俯下
            servo_id = 3 时，控制的是第二个关节的俯仰，angle = 0 是俯下，angle = 500 是直立，angle = 1000 是反方向俯下
            servo_id = 4 时，控制的是第三个关节的俯仰，angle = 0 是俯下，angle = 500 是直立，angle = 1000 是反方向俯下
            servo_id = 5 时，控制的是摄像头的偏移，angle = 0 是向左，angle = 500 是正中间，angle = 1000 是向右
            servo_id = 6 时，控制的是夹子的收放，angle = 0 是收紧，angle = 500 是正常，angle = 1000 是张开


        注意:
            - servo_id 与 angle 长度需一致。
            - servo_id 是从下到上排的，最下面是底座圆盘
            - 发送指令后延时 0.5 秒。
        """
        data = {
            "version_2_0": {
                "sensor": "arm",
                "type": "servo_control",
                "id": 0,
                "control": True,
                "data": [
                    {
                        "data_attr": "id",
                        "data_val": servo_id
                    },
                    {
                        "data_attr": "angle",
                        "data_val": angle
                    },
                    {
                        "data_attr": "time",
                        "data_val": move_time
                    }
                ]
            }
        }
        self.send_mqtt(json.dumps(data))
        # sleep(0.2)

    def arm_group_control(self, group_id: int, num: int):
        """
        控制机械臂执行预设动作组。

        参数:
            group_id (int): 动作组 ID。
            num (int): 动作组重复执行次数。

        一些研究：
            group_id = 0：处于预备状态，然后松开爪子
            group_id = 1：抓起位置 1 的东西
            group_id = 2：抓起位置 2 的东西
            group_id = 3：抓起位置 3 的东西
            group_id = 4：抓起位置 4 的东西
            group_id = 5：放在位置 5
            group_id = 6：放在位置 6
            group_id = 7：放在位置 7
            group_id = 8：放在位置 8
            group_id = 9：恢复初始状态

        注意:
            - 指令通过 MQTT 发送，发送后延时 0.5 秒。
        """
        data = {
            "version_2_0": {
                "sensor": "arm",
                "type": "action_group",
                "id": 0,
                "control": True,
                "data": [
                    {
                        "data_attr": "group_id", 
                        "data_val": group_id
                    },
                    {
                        "data_attr": "num", 
                        "data_val": num
                    }
                ]
            }
        }
        self.send_mqtt(json.dumps(data))
        # sleep(0.1)


# mqtt_client = MQTTClient("127.0.0.1", 1883, "state", "control")
# """ ⬇️⬇️⬇️ for test ⬇️⬇️⬇️ """
# mqtt_client.arm_servo_control([1, 2, 3, 4, 5, 6], [500, 500, 500, 500, 500, 500], 1000)
# sleep(3)
# mqtt_client.arm_group_control(0, 1)
# sleep(0.5)
# """ ⬆️⬆️⬆️ for test ⬆️⬆️⬆️ """