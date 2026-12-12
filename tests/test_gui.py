import json
from pathlib import Path
import subprocess
import sys
from threading import Thread
from types import SimpleNamespace

import numpy as np

from app import RegistrationDialogs
from detectors.yolo_detector import YOLODetector
from interfaces.Communication.gui_registration_controller import (
    GuiRegistrationController, GuiRegistrationNode,
)
from interfaces.YOLO import labels, predict_single_image


def test_dialog_delivery_and_recovery(home, app, dialogs):
    from main_window import MainWindow

    router = RegistrationDialogs(app)
    ctrl = GuiRegistrationController(on_arm_unavailable=router.alert.emit,
                                     on_guide_received=router.guide.emit)
    router.window = MainWindow(ctrl)
    node = GuiRegistrationNode(on_arm_unavailable=router.alert.emit)
    try:
        assert ctrl.get_status()["gui_registered"]
        def alert(status):
            msg = SimpleNamespace(data=json.dumps({"name": "A", "status": status}))
            thread = Thread(target=node.arm_unavailable_callback, args=(msg,))
            thread.start()
            thread.join()
            app.processEvents()

        alert("BUSY")
        assert not router.dialogs
        alert("OFFLINE")
        first = router.dialogs["alert", "A"]
        alert("OFFLINE")
        assert router.dialogs["alert", "A"] is first
        alert("AVAILABLE")
        assert not router.dialogs
        alert("OFFLINE")
        assert ("alert", "A") in router.dialogs
        alert("AVAILABLE")
        router.guide.emit({"name": "A"})
        app.processEvents()
        assert ("guide", "A") in router.dialogs
        router.dialogs["guide", "A"].reject()
    finally:
        router.window.close()


def test_switch_models_and_reset_labels(monkeypatch, tmp_path):
    first = tmp_path / "first.onnx"
    first.touch()
    (tmp_path / "data.yaml").write_text('names: {"0": apple, "1": pear}')
    second = tmp_path / "other/second.onnx"
    second.parent.mkdir()
    second.touch()
    monkeypatch.setattr(predict_single_image.cv2.dnn, "readNetFromONNX", lambda path: object())
    a = YOLODetector(str(first))
    assert a.class_names == ["apple", "pear"]
    assert YOLODetector(str(first))._net is a._net
    b = YOLODetector(str(second))
    assert b._net is not a._net
    assert b.class_names == labels.MODEL_LABELS
    assert a.class_names == ["apple", "pear"]


def test_bundled_model_inference():
    detector = YOLODetector()
    assert detector.is_loaded, detector.last_error
    assert detector.predict(np.zeros((480, 640, 3), dtype=np.uint8)) == []


def test_robot_arm_gui_local_status(home):
    # 两端使用同名 app/pages/interfaces 模块，需要在独立解释器里运行。
    robot = Path(__file__).resolve().parents[1] / "GUI-For-Robot-Arm-Part"
    subprocess.run([sys.executable, "-c", """
from types import SimpleNamespace
import run_gui_sim
from PyQt5.QtWidgets import QApplication, QMessageBox
from main_window import MainWindow

app = QApplication([])
window = MainWindow()
QMessageBox.question = lambda *args: QMessageBox.Yes
def receive(data):
    window.arm_bridge._on_global_arm_status_msg(SimpleNamespace(data=data))
    app.processEvents()
    return window.online_label.text()

assert receive('{"Arm_A":{"connection":"AVAILABLE"}}') == "在线"
assert window.connection_timeout.isActive()
assert receive('{"Arm_A":{"connection":"OFFLINE"}}') == "离线"
assert receive('{"Arm_B":{"connection":"AVAILABLE"}}') == "离线"
for bad in ("[1]", "broken", '{"Arm_A":null}'):
    assert receive(bad) == "离线"
window.arm_bridge.set_video_enabled(False)
assert not window.arm_bridge._video_subs
window.arm_bridge.select_local_arm("Arm_B")
assert not window.arm_bridge._video_subs
window.arm_bridge.set_video_enabled(True)
assert set(window.arm_bridge._video_subs) == {"Arm_B"}
assert receive('{"Arm_B":{"connection":"AVAILABLE"}}') == "在线"
window.connection_timeout.timeout.emit()
assert window.online_label.text() == "离线"
window.close()
assert not window.arm_bridge.is_connected()
"""], cwd=robot, check=True, timeout=20)
