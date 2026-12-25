#pragma once

#include <cstddef>
#include <cstdint>

#include "types.h"
#include "aida_policy.hpp"

static_assert(AIDA_POLICY_OBS_DIM == 26, "RL bridge requires the 26-slot AIDA observation");
static_assert(AIDA_POLICY_ACTION_DIM == 3, "RL bridge requires the 3-action AIDA policy");

namespace aida::body::rl {

inline constexpr std::size_t kObsDim = AIDA_POLICY_OBS_DIM;
inline constexpr std::size_t kActionDim = AIDA_POLICY_ACTION_DIM;
inline constexpr float kMotorMaxSpeedRadS = 25.0f;
inline constexpr float kWheelAccelLimitRadS2 = 30.0f;
inline constexpr float kDefaultServoLagTimeConstantS = 0.075f;
inline constexpr float kDefaultServoMaxRateRadS = 286.0f * kPi / 180.0f;
inline constexpr float kDefaultServoMinAngleRad = -60.0f * kPi / 180.0f;
inline constexpr float kDefaultServoMaxAngleRad = 60.0f * kPi / 180.0f;
inline constexpr float kCruiseSpeedMinMps = 0.15f;
inline constexpr float kCruiseSpeedMaxMps = 0.20f;

// Availability is grouped at sensor boundaries.  Every bit is required for RL
// activation because the policy was trained with all 26 observation slots.
enum RlInputAvailability : std::uint32_t {
    kRlInputGoalAndPose = 1U << 0,
    kRlInputShellVelocity = 1U << 1,
    kRlInputChassisAttitude = 1U << 2,
    kRlInputHeadMastOffset = 1U << 3,
    kRlInputHeadYaw = 1U << 4,
    kRlInputWheelSpeeds = 1U << 5,
    kRlInputMastYawJoint = 1U << 6,
    kRlInputMagnetForceGap = 1U << 7,
    kRlInputAll = (1U << 8) - 1U,
};

struct RlObservationInput {
    float goal_x_m = 0.0f;
    float goal_y_m = 0.0f;
    float shell_x_m = 0.0f;
    float shell_y_m = 0.0f;
    float robot_yaw_rad = 0.0f;
    float goal_yaw_rad = 0.0f;

    float shell_vel_world_x_m_s = 0.0f;
    float shell_vel_world_y_m_s = 0.0f;
    float chassis_yaw_rate_rad_s = 0.0f;

    float chassis_z_world_x = 0.0f;
    float chassis_z_world_y = 0.0f;
    float chassis_z_world_z = 1.0f;

    float head_mast_offset_world_x_m = 0.0f;
    float head_mast_offset_world_y_m = 0.0f;

    float head_yaw_cmd_rad = 0.0f;
    float head_yaw_rad = 0.0f;
    float head_yaw_rate_rad_s = 0.0f;

    float wheel_left_rad_s = 0.0f;
    float wheel_right_rad_s = 0.0f;

    float mast_yaw_joint_pos_rad = 0.0f;
    float mast_yaw_joint_vel_rad_s = 0.0f;

    float prev_action[kActionDim] = {0.0f, 0.0f, 0.0f};
    float smoothed_yaw_action = 0.0f;

    float magnet_normal_force_n = 0.0f;
    float magnet_gap_m = 0.0f;
    float target_cruise_speed_m_s = 0.175f;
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
    RlPolicyStatus status(std::uint32_t availability_mask = kRlInputAll) const;

    bool setGoal(float x_m, float y_m, float yaw_rad, std::uint32_t now_ms);
    bool setTargetCruiseSpeed(float speed_m_s, std::uint32_t now_ms);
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
    float target_cruise_speed_m_s_ = 0.175f;
    std::uint32_t last_command_ms_ = 0;
    float prev_action_[kActionDim] = {0.0f, 0.0f, 0.0f};
    RlActionDecoderState decoder_state_;
    float held_servo_angle_rad_ = 0.0f;
};

}  // namespace aida::body::rl
