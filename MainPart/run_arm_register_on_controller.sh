#!/bin/bash
export ROS_LOCALHOST_ONLY=0
export ROS_DOMAIN_ID=30

source install/setup.bash

ros2 run arm_planning planning_register_node