#include "../core/attitude_estimator.cpp"
#include "../core/body_controller.cpp"
#include "../core/body_firmware.cpp"
#include "../core/drive_kinematics.cpp"
#include "../core/encoder_odometry.cpp"
#include "../core/fusion_goal_bridge.cpp"
#include "../core/lqr_stabilizer.cpp"
#include "../core/motion_primitives.cpp"
#include "../core/neck_servo_controller.cpp"
#include "../core/rl_policy_bridge.cpp"
#include "../core/slip_monitor.cpp"
#include "../core/tof_safety.cpp"
#include "../core/types.cpp"
#include "../core/wheel_velocity_controller.cpp"

#if defined(AIDA_BODY_WIFI_CONTROL) && AIDA_BODY_WIFI_CONTROL
#include "../core/wifi_control_bridge.cpp"
#endif
