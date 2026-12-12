"""验证脚本可从任意工作目录调用。命令替身仅记录参数。"""
from pathlib import Path
import os
import shutil
import subprocess


def test_workspace_scripts(tmp_path):
    source = Path(__file__).resolve().parents[1] / 'MainPart'
    project = tmp_path / 'test project'
    project.mkdir()
    for script in source.glob('*.sh'):
        shutil.copy(script, project)
    (project / 'install').mkdir()
    setup = project / 'install/setup.bash'
    setup.write_text('export TEST_SETUP=ok\n')
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}",
               ROS_LOCALHOST_ONLY='1', ROS_DOMAIN_ID='108')
    for command in ['colcon', 'ros2']:
        stub = tmp_path / command
        stub.write_text('#!/bin/bash\necho "$ROS_LOCALHOST_ONLY $ROS_DOMAIN_ID $TEST_SETUP $*"\n')
        stub.chmod(0o755)

    def run(script, *args):
        return subprocess.check_output(['bash', project / script, *args],
                                       cwd=tmp_path, env=env, text=True).strip()

    for script in project.glob('build_*.sh'):
        assert run(script.name, '--parallel-workers', '2').endswith(
            'build --base-paths src --parallel-workers 2')
        assert setup.exists()
    assert run('run_driver_arm_bringup.sh', 'video_fps:=15') == (
        '1 108 ok launch arm_bringup driver.launch.py video_fps:=15')
    assert run('run_planning_arm_bringup.sh') == '1 108 ok launch arm_bringup planning.launch.py'
