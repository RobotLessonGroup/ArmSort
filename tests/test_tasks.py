from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from controller_interfaces import arm_tsak_info as store
from dialogs.task_reassign_dialog import TaskReassignDialog
from pages.overview_page import OverviewPage, TaskReassignPerTaskDialog
from pages.task_page import TaskEditDialog, TaskPage
from task_store import read_tasks, task_path


def test_registration_legacy_and_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DEFAULT_DIR", str(tmp_path))
    (tmp_path / "config.yml").write_text("tasks: {file_path: work/tasks.yml}")
    path = tmp_path / "work/tasks.yml"
    store.register_arm("Arm_A")
    assert yaml.safe_load(path.read_text()) == {"Arm_A": []}
    data = {"Arm_A": {"tasks": [{"task_id": "a"}], "info": 1}, "_config_A": {},
            "arm_default": {"tasks": [{"task_id": "example"}]}, "other": [1, 2]}
    assert store.save_all_tasks(data)
    store.register_arm("Arm_B")
    store.register_arm("Arm_A")
    assert set(store.task_lists(store.load_all_tasks())) == {"Arm_A", "Arm_B"}
    assert store.get_arm_tasks("Arm_B") == data["arm_default"]["tasks"]
    assert store.get_arm_tasks("Arm_A") == [{"task_id": "a"}]
    assert store.save_arm_tasks("Arm_A", [])
    assert store.load_all_tasks()["Arm_A"] == {"tasks": [], "info": 1}
    assert store.load_all_tasks()["other"] == [1, 2]


@pytest.mark.parametrize("content", ["Arm_A: [", "[]", "Arm_A: [invalid]"])
def test_invalid_file_is_not_overwritten(tmp_path, content):
    path = tmp_path / "tasks.yml"
    path.write_text(content)
    assert not store.save_arm_tasks("Arm_A", [], path)
    assert path.read_text() == content


def test_atomic_and_concurrent_updates(tmp_path):
    path = tmp_path / "tasks.yml"
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda n: store.register_arm(f"Arm_{n}", path), range(12)))
    assert len(store.load_all_tasks(path)) == 12
    before = path.read_bytes()
    assert not store.save_all_tasks({"A": [object()]}, path)
    assert path.read_bytes() == before


def test_new_arm_and_delete_last_task(home, dialogs):
    page = TaskPage()
    page.set_arm_list(["A"])
    page._apply_edit("A", page._all_tasks, {"task_id": "1", "active": False})
    assert read_tasks()["A"][0]["active"] is False
    assert not (home / ".smartarm/arm_tasks.yml").exists()
    page.task_table.selectRow(0)
    page._delete_task()
    assert read_tasks() == {"A": []}
    assert page.add_btn.isEnabled()
    assert not page.delete_btn.isEnabled()
    assert not dialogs


def test_edit_defaults_and_capacity(home, dialogs, monkeypatch):
    legacy = {"task_id": "1", "position": [5, 6]}
    task = TaskEditDialog(task=legacy).get_task()
    assert task["active"] and task["speed"] == 40 and task["position"] == [5, 6]
    data = {"A": [{"task_id": str(i)} for i in range(4)] + [{"task_id": "4", "active": "false"}]}
    assert store.save_all_tasks(data, task_path())
    page = TaskPage()
    page.refresh()
    monkeypatch.setattr(page, "_ask_deactivate", lambda *args: None)
    page._apply_edit("A", page._all_tasks, {"task_id": "4", "active": True}, 4)
    assert read_tasks() == data
    page._apply_edit("A", page._all_tasks, {"task_id": "5", "active": False})
    assert len(read_tasks()["A"]) == 6
    assert not read_tasks()["A"][-1]["active"]
    assert not dialogs


def test_dialog_transfers_once_and_retains_registration(home, dialogs):
    data = {"A": [{"task_id": "a"}], "B": [], "_config_A": {"type": 1}, "tags": ["test"]}
    assert store.save_all_tasks(data, task_path())
    dlg = TaskReassignDialog({"name": "A"})
    dlg._on_reassign()
    assert store.load_all_tasks(task_path()) == {**data, "A": [], "B": data["A"]}
    assert not dialogs


def test_stale_dialog_does_not_undo_changes(home, dialogs):
    assert store.save_all_tasks({"A": [{"task_id": "a"}], "B": []}, task_path())
    dlg = TaskReassignDialog({"name": "A"})
    assert store.save_arm_tasks("B", [{"task_id": "b"}], task_path())
    before = Path(task_path()).read_bytes()
    dlg._on_reassign()
    assert dialogs and Path(task_path()).read_bytes() == before


def test_manual_reassignment_keeps_inactive(home, dialogs):
    data = {"A": [{"task_id": "x", "active": False}], "B": [{} for _ in range(4)]}
    assert store.save_all_tasks(data, task_path())
    dlg = TaskReassignPerTaskDialog("A")
    dlg._on_confirm()
    assert read_tasks() == {"A": [], "B": data["B"] + data["A"]}
    assert not dialogs


def test_partial_auto_transfer_without_unique_ids(home):
    tasks = [{"n": 1}, {"n": 2, "active": False}, {"n": 3}, {"n": 4}]
    data = {"A": tasks, "B": [{} for _ in range(3)], "C": [], "D": []}
    assert store.save_all_tasks(data, task_path())
    states = {"A": {"connection": "OFFLINE", "types_of_robotic_arms": "type1"},
              "B": {"connection": "AVAILABLE", "types_of_robotic_arms": "type1"},
              "C": {"connection": "AVAILABLE", "types_of_robotic_arms": "type2"},
              "D": {"connection": "OFFLINE"}}
    page = SimpleNamespace(status_ctrl=SimpleNamespace(get_all_statuses=lambda: states),
                           _auto_reassigned_arms=set())
    OverviewPage._auto_reassign_if_possible(page, "A")
    assert read_tasks() == {**data, "A": tasks[1:], "B": data["B"] + tasks[:1]}
    assert "A" not in page._auto_reassigned_arms
    states["D"] = states["B"]
    OverviewPage._auto_reassign_if_possible(page, "A")
    assert read_tasks()["A"] == tasks[1:2]
    assert read_tasks()["D"] == tasks[2:]
    assert "A" in page._auto_reassigned_arms


def test_planner_reloads_only_when_files_change(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "DEFAULT_DIR", str(tmp_path))
    config = tmp_path / "config.yml"
    config.write_text("task_file: a.yml")
    (tmp_path / "a.yml").write_text("A: [{task_id: first}]")
    (tmp_path / "b.yml").write_text("A: []")
    reads = []
    load = yaml.safe_load

    def trace(stream):
        reads.append(Path(stream.name).name)
        return load(stream)

    monkeypatch.setattr(yaml, "safe_load", trace)
    for _ in range(30):
        snapshot = store.get_arm_tasks("A")
        assert snapshot[0]["task_id"] == "first"
        snapshot.clear()
    assert reads == ["config.yml", "a.yml"]
    (tmp_path / "updated").write_text("A: [{task_id: other}]")
    (tmp_path / "updated").replace(tmp_path / "a.yml")
    assert store.get_arm_tasks("A")[0]["task_id"] == "other"
    config.write_text("task_file: b.yml")
    assert store.get_arm_tasks("A") == []
    assert reads[-3:] == ["a.yml", "config.yml", "b.yml"]


def test_edit_legacy_task_without_id(dialogs):
    original = {"description": "legacy", "active": False}
    edited = TaskEditDialog(task=original).get_task()
    assert edited["task_id"] and not edited["active"]
    assert "task_id" not in original


def test_reassignment_rechecks_live_target(home, dialogs):
    data = {"A": [{"task_id": "1"}], "B": []}
    assert store.save_all_tasks(data, task_path())
    dialog = TaskReassignDialog({"name": "A"})
    states = {"A": {"connection": "OFFLINE", "types_of_robotic_arms": "type1"},
              "B": {"connection": "AVAILABLE", "types_of_robotic_arms": "type2"}}
    dialog._status_ctrl = SimpleNamespace(get_all_statuses=lambda: states)
    assert not dialog._eligible("B")
    states["B"]["types_of_robotic_arms"] = "type1"
    assert dialog._eligible("B")
    states["B"]["connection"] = "BUSY"
    dialog._on_reassign()
    assert dialogs and read_tasks() == data
