#!/bin/bash
cd ~/projects/MainPart
rm -rf build install log

colcon build --symlink-install