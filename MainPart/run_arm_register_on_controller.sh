#!/usr/bin/env bash
set -e
source "$(dirname -- "${BASH_SOURCE[0]}")/runit.sh"
exec ros2 run arm_planning planning_register_node "$@"
