#!/bin/bash

cd ~/project114514/MainPart

# 彻底删除旧路径残留的编译目录
rm -r build install log

# 重新进行干净的编译
colcon build --symlink-install