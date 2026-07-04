cd ~/projects/MainPart

# 确保完全删除这三个目录（注意：build、install、log 之间都有空格）
rm -rf build install log

# 重新编译整个工作空间
colcon build --symlink-install