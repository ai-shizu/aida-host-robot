#pragma once

#include "attitude_estimator.h"
#include "drive_kinematics.h"
#include "lqr_stabilizer.h"
#include "motion_primitives.h"
#include "neck_servo_controller.h"
#include "slip_monitor.h"
#include "tof_safety.h"
#include "types.h"
#include "wheel_velocity_controller.h"

namespace aida::body {

struct BodyControllerConfig {
    float max_speed_m_s = 0.20f;
    float max_control_speed_m_s = 0.28f;
    float normal_acceleration_m_s2 = 0.12f;
    float head_retention_startup_time_s = 10.0f;
    float head_retention_torque_ramp_s = 10.0f;
    float head_retention_acceleration_limit_m_s2 = 0.002f;
    float head_retention_speed_limit_m_s = 0.01f;
    float head_retention_torque_limit_nm = 0.0005f;
    float head_retention_position_gain_scale = 0.0f;
    float head_retention_velocity_gain_scale = 0.0f;
    float head_retention_tilt_gain_scale = 0.05f;
    float head_retention_tilt_rate_gain_scale = 0.05f;
    float head_retention_centering_x_gain_m_s_per_rad = 0.1f;
    float head_retention_centering_y_gain_m_s_per_rad = 0.1f;
    float head_retention_release_time_s = 3.0f;
    float head_retention_operation_acceleration_limit_m_s2 = 0.06f;
    float head_retention_operation_speed_limit_m_s = 0.055f;
    float head_retention_operation_torque_limit_nm = 0.005f;
    float emergency_acceleration_m_s2 = 0.18f;
    float actuator_time_constant_s = 0.12f;
    float max_yaw_rate_dps = 90.0f;
    float max_yaw_bench_wheel_delta_rad_s = 2.0f;
    float max_wheel_bench_speed_rad_s = 5.0f;
    float max_position_error_m = 0.12f;
    float imu_fault_timeout_s = 0.25f;
    float encoder_fault_timeout_s = 0.25f;
    float encoder_stall_fault_time_s = 0.45f;
    float encoder_stall_duty_threshold = 0.20f;
    float encoder_stall_speed_rad_s = 0.40f;
    float sensor_recover_time_s = 0.20f;
    float edge_command_release_time_s = 0.30f;
    float stopped_speed_epsilon_m_s = 0.02f;
    float x_tilt_sign = -1.0f;
    float x_tilt_rate_sign = -1.0f;
    float y_tilt_sign = 1.0f;
    float y_tilt_rate_sign = 1.0f;

    AttitudeConfig attitude;
    DriveConfig drive;
    LqrConfig lqr;
    SlipConfig slip;
    TofSafetyConfig tof;
    WheelPidConfig wheel_pid;
    NeckServoConfig neck_servo;
    NoTofGuardConfig no_tof_guard;
};

class BodyController {
  public:
    explicit BodyController(BodyControllerConfig config = {});

    void reset();
    void setVelocityCommand(Vec2 normalized_velocity);
    bool startMotion(const MotionCommand& command, std::uint32_t now_us);
    bool startYawBench(float wheel_delta_rad_s, std::uint32_t duration_ms);
    bool startWheelBench(std::size_t wheel_index, float wheel_speed_rad_s, std::uint32_t duration_ms);
    void stopMotion();
    void setNeckServoAngle(float angle_deg);
    // Differential-drive direct targets used only by the opt-in RL bridge.
    // They remain subject to the controller safety states in update().
    void setExternalWheelSpeedTargets(float left_rad_s, float right_rad_s);
    void clearExternalWheelSpeedTargets();
    bool externalWheelSpeedOverrideActive() const;
    void emergencyStop();
    bool emergencyStopActive() const;
    void setHeadRetentionCenteringEnabled(bool enabled);
    void clearLatchedFaults();
    ControlOutput update(const SensorFrame& frame, float dt_s);

  private:
    enum class WheelBenchMode {
        Inactive,
        Yaw,
        SingleWheel,
    };

    bool wheelBenchActive() const { return wheel_bench_mode_ != WheelBenchMode::Inactive; }
    bool motionCommandsSuppressed() const;
    bool noTofGuardActive() const { return !config_.tof.enabled; }
    float headRetentionReleaseProgress() const;
    float headRetentionBlend(float startup_value, float operation_value) const;
    void advanceReference(Vec2 desired_normalized, float dt_s, bool emergency);
    HeadRetentionStatus makeHeadRetentionStatus(bool startup_active, float torque_scale, float slip_torque_scale) const;
    ControlOutput makeFaultOutput(const CommandStatus& command_status);
    ControlOutput makeEmergencyStopOutput();

    BodyControllerConfig config_;
    AttitudeEstimator attitude_;
    DriveKinematics kinematics_;
    LqrStabilizer stabilizer_;
    SlipMonitor slip_monitor_;
    TofSafety tof_safety_;
    MotionPrimitiveSequencer primitives_;
    NeckServoController neck_servo_;
    WheelArray<WheelVelocityController> wheel_controllers_{};

    Vec2 manual_command_;
    Vec2 primitive_anchor_position_m_;
    Vec2 reference_position_m_;
    Vec2 reference_velocity_m_s_;
    Vec2 estimated_position_m_;
    Vec2 estimated_velocity_m_s_;
    Vec2 torque_nm_;
    Vec2 latest_linear_accel_m_s2_;
    SlipStatus slip_status_;
    TofSafetyStatus tof_status_;
    ControlOutput last_output_;

    float imu_invalid_elapsed_s_ = 0.0f;
    float encoder_invalid_elapsed_s_ = 0.0f;
    WheelArray<float> encoder_stall_elapsed_s_{};
    float imu_recover_elapsed_s_ = 0.0f;
    float encoder_recover_elapsed_s_ = 0.0f;
    bool imu_fault_ = false;
    bool encoder_fault_ = false;
    bool encoder_stall_fault_ = false;
    bool emergency_stop_active_ = false;
    bool edge_latched_ = false;
    bool primitive_anchor_valid_ = false;
    float edge_release_elapsed_s_ = 0.0f;
    float control_elapsed_s_ = 0.0f;
    bool head_retention_centering_enabled_ = true;
    bool external_wheel_speed_override_active_ = false;
    float external_left_wheel_target_rad_s_ = 0.0f;
    float external_right_wheel_target_rad_s_ = 0.0f;
    WheelBenchMode wheel_bench_mode_ = WheelBenchMode::Inactive;
    WheelArray<float> wheel_bench_targets_rad_s_{};
    float wheel_bench_elapsed_s_ = 0.0f;
    float wheel_bench_duration_s_ = 0.0f;
    Vec2 no_tof_origin_m_;
    bool no_tof_bound_latched_ = false;
};

}  // namespace aida::body
