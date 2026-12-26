#pragma once

#include <cstddef>
#include <cstdint>

#include "types.h"
#include "aida_policy.hpp"

static_assert(AIDA_POLICY_OBS_DIM == 26, "RL bridge requires the 26-slot onboard AIDA observation");
static_assert(AIDA_POLICY_ACTION_DIM == 3, "RL bridge requires the 3-action AIDA policy");

namespace aida::body::rl {

inline constexpr std::size_t kObsDim = AIDA_POLICY_OBS_DIM;
inline constexpr std::size_t kActionDim = AIDA_POLICY_ACTION_DIM;
inline constexpr float kMotorMaxSpeedRadS = 14.0f;
inline constexpr float kWheelAccelLimitRadS2 = 30.0f;
inline constexpr float kDefaultServoLagTimeConstantS = 0.075f;
inline constexpr float kDefaultServoMaxRateRadS = 286.0f * kPi / 180.0f;
inline constexpr float kDefaultServoMinAngleRad = -60.0f * kPi / 180.0f;
inline constexpr float kDefaultServoMaxAngleRad = 60.0f * kPi / 180.0f;
inline constexpr float kCruiseSpeedMinMps = 0.15f;
inline constexpr float kCruiseSpeedMaxMps = 0.20f;
inline constexpr float kDifferentialWheelRadiusM = 0.016f;
inline constexpr float kDifferentialHalfTrackM = 0.025f;

// Availability is grouped strictly at onboard sensor boundaries.  Both bits
// are required because every actor input is measurable on the ESP32-S3 robot:
// IMU attitude/gyro/accelerometer and differential wheel encoders.
enum RlInputAvailability : std::uint32_t {
    kRlInputImu = 1U << 0,
    kRlInputWheelEncoders = 1U << 1,
    kRlInputAll = (1U << 2) - 1U,
};

// Local odometry in the frame captured when RL is enabled (or when a new goal
// arrives while active).  Integration consumes each 10 ms sensor sample once,
// before observation construction, exactly as the MJX environment does after
// each control step.
struct RlOdometry {
    float x_m = 0.0f;
    float y_m = 0.0f;
    float yaw_rad = 0.0f;
};

void resetRlOdometry(RlOdometry& odometry);
void integrateRlOdometry(
    RlOdometry& odometry,
    float wheel_left_rad_s,
    float wheel_right_rad_s,
    float gyro_z_rad_s,
    float dt_s
);

// Strictly onboard policy input.  Exact 26-slot observation order:
// 0 odom_goal_dx_body_m, 1 odom_goal_dy_body_m,
// 2 sin(odom_heading_error), 3 cos(odom_heading_error),
// 4 odom_goal_distance_m, 5 odom_linear_velocity_m_s,
// 6 odom_angular_velocity_rad_s, 7 imu_gyro_x_rad_s,
// 8 imu_gyro_y_rad_s, 9 imu_gyro_z_rad_s, 10 roll_rad,
// 11 pitch_rad, 12 imu_accel_x_m_s2, 13 imu_accel_y_m_s2,
// 14 imu_accel_z_m_s2, 15 wheel_left_rad_s, 16 wheel_right_rad_s,
// 17 modeled_yaw_servo_angle_rad, 18 modeled_yaw_servo_rate_rad_s,
// 19-21 prev_action[0..2], 22 target_cruise_speed_m_s,
// 23 sin(head_yaw_cmd_rel), 24 cos(head_yaw_cmd_rel),
// 25 wrap(head_yaw_cmd_rel - modeled_yaw_servo_angle) / pi,
// where head_yaw_cmd_rel = wrap(head_yaw_cmd - odom_yaw) and head_yaw_cmd is
// the odometry-frame head-yaw command (RL head <yaw_rad>, default 0).
struct RlObservationInput {
    float goal_x_m = 0.0f;
    float goal_y_m = 0.0f;
    float goal_yaw_rad = 0.0f;

    float odom_x_m = 0.0f;
    float odom_y_m = 0.0f;
    float odom_yaw_rad = 0.0f;

    float wheel_left_rad_s = 0.0f;
    float wheel_right_rad_s = 0.0f;

    float imu_gyro_x_rad_s = 0.0f;
    float imu_gyro_y_rad_s = 0.0f;
    float imu_gyro_z_rad_s = 0.0f;
    float roll_rad = 0.0f;
    float pitch_rad = 0.0f;
    float imu_accel_x_m_s2 = 0.0f;
    float imu_accel_y_m_s2 = 0.0f;
    float imu_accel_z_m_s2 = 9.81f;

    float modeled_yaw_servo_angle_rad = 0.0f;
    float modeled_yaw_servo_rate_rad_s = 0.0f;

    float prev_action[kActionDim] = {0.0f, 0.0f, 0.0f};
    float target_cruise_speed_m_s = 0.175f;
    // Head-yaw command in the local odometry frame (same convention as the
    // MJX environment).  Onboard command input, not a sensor.
    float head_yaw_cmd_rad = 0.0f;
};

struct RlObservationFlags {
    bool nonfinite_input = false;
    bool nonfinite_output = false;
};

float wrapRlAngle(float angle_rad);
bool finiteRlObservationInput(const RlObservationInput& input);
void buildRlObservation(const RlObservationInput& input, float obs[kObsDim], RlObservationFlags* flags = nullptr);

struct RlActionDecoderConfig {
    float motor_max_speed_rad_s = kMotorMaxSpeedRadS;
    float wheel_accel_limit_rad_s2 = kWheelAccelLimitRadS2;
    float servo_min_angle_rad = kDefaultServoMinAngleRad;
    float servo_max_angle_rad = kDefaultServoMaxAngleRad;
    float servo_max_rate_rad_s = kDefaultServoMaxRateRadS;
    float servo_lag_time_constant_s = kDefaultServoLagTimeConstantS;
};

struct RlActionDecoderState {
    float smoothed_action[kActionDim] = {0.0f, 0.0f, 0.0f};
    float servo_angle_rad = 0.0f;
};

struct RlDecodedAction {
    float raw_action[kActionDim] = {0.0f, 0.0f, 0.0f};
    float smoothed_action[kActionDim] = {0.0f, 0.0f, 0.0f};
    float wheel_left_target_rad_s = 0.0f;
    float wheel_right_target_rad_s = 0.0f;
    float yaw_servo_target_rad = 0.0f;
    bool nonfinite_action = false;
};

RlDecodedAction decodeRlAction(
    const float raw_action[kActionDim],
    float dt_s,
    const RlActionDecoderConfig& config,
    RlActionDecoderState& state
);

enum class RlControlMode {
    Manual,
    RlPolicy,
};

enum class RlStopReason {
    None,
    Cross4Layout,
    MissingInputs,
    GoalNotSet,
    InvalidCruiseSpeed,
    CommandTimeout,
    SensorTimeout,
    NonfiniteObservation,
    NonfiniteAction,
    EmergencyStop,
    ManualOverride,
    ControllerSafety,
};

const char* rlStopReasonName(RlStopReason reason);

struct RlPolicyConfig {
    DriveLayout drive_layout = DriveLayout::Differential2;
    std::uint32_t command_timeout_ms = 2000;
    std::uint32_t sensor_timeout_ms = 100;
    RlActionDecoderConfig decoder;
};

struct RlPolicyStatus {
    RlControlMode mode = RlControlMode::Manual;
    bool active = false;
    bool safe_stop_latched = false;
    bool goal_valid = false;
    RlStopReason stop_reason = RlStopReason::None;
    RlStopReason refusal_reason = RlStopReason::None;
    std::uint32_t missing_inputs = 0;
    bool nonfinite_observation = false;
};

struct RlPolicyOutput {
    bool override_outputs = false;
    bool active = false;
    bool safe_stop_latched = false;
    RlStopReason stop_reason = RlStopReason::None;
    std::uint32_t missing_inputs = 0;
    float wheel_left_target_rad_s = 0.0f;
    float wheel_right_target_rad_s = 0.0f;
    float yaw_servo_target_rad = 0.0f;
    float raw_action[kActionDim] = {0.0f, 0.0f, 0.0f};
    float smoothed_action[kActionDim] = {0.0f, 0.0f, 0.0f};
    float obs[kObsDim] = {};
    bool nonfinite_observation = false;
};

class RlPolicyController {
  public:
    explicit RlPolicyController(RlPolicyConfig config = {});

    RlControlMode mode() const { return mode_; }
    bool safeStopLatched() const { return safe_stop_latched_; }
    RlStopReason stopReason() const { return stop_reason_; }
    RlStopReason refusalReason() const { return refusal_reason_; }
    bool goalValid() const { return goal_valid_; }
    float targetCruiseSpeed() const { return target_cruise_speed_m_s_; }
    float headYawCommand() const { return head_yaw_cmd_rad_; }
    RlPolicyStatus status(std::uint32_t availability_mask = kRlInputAll) const;

    bool setGoal(float x_m, float y_m, float yaw_rad, std::uint32_t now_ms);
    bool setTargetCruiseSpeed(float speed_m_s, std::uint32_t now_ms);
    bool setHeadYawCommand(float head_yaw_cmd_rad, std::uint32_t now_ms);
    bool requestEnable(std::uint32_t now_ms, std::uint32_t availability_mask, float current_servo_angle_rad = 0.0f);
    void requestDisable();
    void notifyManualCommand();
    void emergencyStop();
    void notifyControllerSafety();

    RlPolicyOutput update(
        const RlObservationInput& sensed_input,
        std::uint32_t availability_mask,
        std::uint32_t sensor_timestamp_ms,
        std::uint32_t now_ms,
        float dt_s
    );

  private:
    void latchSafeStop(RlStopReason reason);
    bool commandFresh(std::uint32_t now_ms) const;
    bool sensorFresh(std::uint32_t sensor_timestamp_ms, std::uint32_t now_ms) const;
    bool cruiseSpeedValid() const;

    RlPolicyConfig config_;
    RlControlMode mode_ = RlControlMode::Manual;
    bool safe_stop_latched_ = false;
    RlStopReason stop_reason_ = RlStopReason::None;
    RlStopReason refusal_reason_ = RlStopReason::None;
    bool goal_valid_ = false;
    float goal_x_m_ = 0.0f;
    float goal_y_m_ = 0.0f;
    float goal_yaw_rad_ = 0.0f;
    float head_yaw_cmd_rad_ = 0.0f;
    float target_cruise_speed_m_s_ = 0.175f;
    std::uint32_t last_command_ms_ = 0;
    float prev_action_[kActionDim] = {0.0f, 0.0f, 0.0f};
    RlActionDecoderState decoder_state_;
    RlOdometry odometry_;
    float modeled_yaw_servo_rate_rad_s_ = 0.0f;
    float held_servo_angle_rad_ = 0.0f;
};

}  // namespace aida::body::rl
