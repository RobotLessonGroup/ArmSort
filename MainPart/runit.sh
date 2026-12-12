#!/usr/bin/env bash
# 在当前终端 source 时保留调用方设置的域、网络范围和工作目录。
export ROS_LOCALHOST_ONLY="${ROS_LOCALHOST_ONLY:-0}"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-30}"
smartarm_setup="$(dirname -- "${BASH_SOURCE[0]}")/install/setup.bash"
if [[ ! -f "$smartarm_setup" ]]; then
    echo '请先构建 MainPart 工作区。' >&2
    unset smartarm_setup
    return 1 2>/dev/null || exit 1
fi
source "$smartarm_setup"
unset smartarm_setup
