"""在无 ROS 环境下测试控制端和后端，设备端另起进程避免同名模块冲突。"""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
for directory in (
    "GUI-For-Controller-Part",
    "MainPart/src/interfaces/controller_interfaces",
    "MainPart/src/algorithms/arm_planning",
    "MainPart/src/controllers/arm_driver",
    "MainPart/src/interfaces/arm_sdk",
):
    sys.path.insert(0, str(ROOT / directory))

import run_gui_sim  # noqa: F401
import rclpy
from PyQt5.QtWidgets import QApplication, QMessageBox

assert rclpy._STUB_MARKER, "仅允许使用模拟 ROS 接口"


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def dialogs(app, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda parent, title, msg: warnings.append(msg))
    return warnings
