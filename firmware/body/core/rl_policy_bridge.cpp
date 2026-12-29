#include "rl_policy_bridge.h"

#include <cmath>

namespace aida::body::rl {
namespace {

bool finite(float value) {
    return std::isfinite(value);
}

float sanitize(float value, bool& nonfinite) {
    if (std::isnan(value)) {
        nonfinite = true;
        return 0.0f;
    }
    if (value == INFINITY) {
        nonfinite = true;
        return 10.0f;
    }
    if (value == -INFINITY) {
        nonfinite = true;
        return -10.0f;
    }
    return value;
}

float clampFloat(float value, float minimum, float maximum) {
    return value < minimum ? minimum : (value > maximum ? maximum : value);
}

bool elapsedAtLeast(std::uint32_t now_ms, std::uint32_t then_ms, std::uint32_t timeout_ms) {
    return static_cast<std::uint32_t>(now_ms - then_ms) >= timeout_ms;
}

}  // namespace

float wrapRlAngle(float angle_rad) {
    return std::atan2(std::sin(angle_rad), std::cos(angle_rad));
}

void resetRlOdometry(RlOdometry& odometry) {
    odometry.x_m = 0.0f;
    odometry.y_m = 0.0f;
    odometry.yaw_rad = 0.0f;
}

void integrateRlOdometry(
    RlOdometry& odometry,
    float wheel_left_rad_s,
    float wheel_right_rad_s,
    float gyro_z_rad_s,
    float dt_s
) {
    const float velocity_m_s = kDifferentialWheelRadiusM * 0.5f * (wheel_left_rad_s + wheel_right_rad_s);
    const float yaw_mid = odometry.yaw_rad + 0.5f * gyro_z_rad_s * dt_s;
    odometry.x_m += velocity_m_s * std::cos(yaw_mid) * dt_s;
    odometry.y_m += velocity_m_s * std::sin(yaw_mid) * dt_s;
    odometry.yaw_rad = wrapRlAngle(odometry.yaw_rad + gyro_z_rad_s * dt_s);
}

bool finiteRlObservationInput(const RlObservationInput& input) {
    const float values[] = {
        input.goal_x_m, input.goal_y_m, input.goal_yaw_rad,
        input.odom_x_m, input.odom_y_m, input.odom_yaw_rad,
        input.wheel_left_rad_s, input.wheel_right_rad_s,
        input.imu_gyro_x_rad_s, input.imu_gyro_y_rad_s, input.imu_gyro_z_rad_s,
        input.roll_rad, input.pitch_rad,
        input.imu_accel_x_m_s2, input.imu_accel_y_m_s2, input.imu_accel_z_m_s2,
        input.modeled_yaw_servo_angle_rad, input.modeled_yaw_servo_rate_rad_s,
        input.prev_action[0], input.prev_action[1], input.prev_action[2],
        input.target_cruise_speed_m_s,
        input.head_yaw_cmd_rad,
    };
    for (float value : values) {
        if (!finite(value)) {
            return false;
        }
    }
    return true;
}

void buildRlObservation(const RlObservationInput& input, float obs[kObsDim], RlObservationFlags* flags) {
    RlObservationFlags local_flags;
    local_flags.nonfinite_input = !finiteRlObservationInput(input);

    const float dx = input.goal_x_m - input.odom_x_m;
    const float dy = input.goal_y_m - input.odom_y_m;
    const float c = std::cos(input.odom_yaw_rad);
    const float s = std::sin(input.odom_yaw_rad);
    const float heading_error = wrapRlAngle(input.goal_yaw_rad - input.odom_yaw_rad);
    const float encoder_forward_speed_m_s = kDifferentialWheelRadiusM
        * 0.5f * (input.wheel_left_rad_s + input.wheel_right_rad_s);
    const float encoder_yaw_rate_rad_s = kDifferentialWheelRadiusM
        * (input.wheel_right_rad_s - input.wheel_left_rad_s)
        / (2.0f * kDifferentialHalfTrackM);
    const float head_yaw_cmd_rel = wrapRlAngle(input.head_yaw_cmd_rad - input.odom_yaw_rad);
    const float mast_tracking_error = wrapRlAngle(head_yaw_cmd_rel - input.modeled_yaw_servo_angle_rad);

    const float raw_obs[kObsDim] = {
        c * dx + s * dy,
        -s * dx + c * dy,
        std::sin(heading_error),
        std::cos(heading_error),
        std::sqrt(dx * dx + dy * dy),
        encoder_forward_speed_m_s,
        encoder_yaw_rate_rad_s,
        input.imu_gyro_x_rad_s,
        input.imu_gyro_y_rad_s,
        input.imu_gyro_z_rad_s,
        input.roll_rad,
        input.pitch_rad,
        input.imu_accel_x_m_s2,
        input.imu_accel_y_m_s2,
        input.imu_accel_z_m_s2,
        input.wheel_left_rad_s,
        input.wheel_right_rad_s,
        input.modeled_yaw_servo_angle_rad,
        input.modeled_yaw_servo_rate_rad_s,
        input.prev_action[0],
        input.prev_action[1],
        input.prev_action[2],
        input.target_cruise_speed_m_s,
        std::sin(head_yaw_cmd_rel),
        std::cos(head_yaw_cmd_rel),
        mast_tracking_error / kPi,
    };

    bool nonfinite_output = false;
    for (std::size_t index = 0; index < kObsDim; ++index) {
        obs[index] = sanitize(raw_obs[index], nonfinite_output);
    }
    local_flags.nonfinite_output = nonfinite_output;
    if (flags != nullptr) {
        *flags = local_flags;
    }
}

RlDecodedAction decodeRlAction(
    const float raw_action[kActionDim],
    float dt_s,
    const RlActionDecoderConfig& config,
    RlActionDecoderState& state
) {
    RlDecodedAction decoded;
    if (!(dt_s > 0.0f) || !finite(dt_s)) {
        decoded.nonfinite_action = true;
        decoded.yaw_servo_target_rad = state.servo_angle_rad;
        return decoded;
    }

    for (std::size_t index = 0; index < kActionDim; ++index) {
        if (!finite(raw_action[index])) {
            decoded.nonfinite_action = true;
        }
        decoded.raw_action[index] = clampFloat(raw_action[index], -1.0f, 1.0f);
    }
    if (decoded.nonfinite_action) {
        decoded.yaw_servo_target_rad = state.servo_angle_rad;
        return decoded;
    }

    const float max_wheel_delta = config.wheel_accel_limit_rad_s2 * dt_s / config.motor_max_speed_rad_s;
    for (std::size_t index = 0; index < 2; ++index) {
        const float delta = clampFloat(
            decoded.raw_action[index] - state.smoothed_action[index],
            -max_wheel_delta,
            max_wheel_delta
        );
        decoded.smoothed_action[index] = clampFloat(state.smoothed_action[index] + delta, -1.0f, 1.0f);
    }

    const float lag_timeconstant = config.servo_lag_time_constant_s < 0.0f ? 0.0f : config.servo_lag_time_constant_s;
    const float lag_alpha = dt_s / (dt_s + lag_timeconstant);
    decoded.smoothed_action[2] = clampFloat(
        state.smoothed_action[2] + lag_alpha * (decoded.raw_action[2] - state.smoothed_action[2]),
        -1.0f,
        1.0f
    );

    for (std::size_t index = 0; index < kActionDim; ++index) {
        state.smoothed_action[index] = decoded.smoothed_action[index];
    }

    decoded.wheel_left_target_rad_s = clampFloat(
        decoded.smoothed_action[0] * config.motor_max_speed_rad_s,
        -config.motor_max_speed_rad_s,
        config.motor_max_speed_rad_s
    );
    decoded.wheel_right_target_rad_s = clampFloat(
        decoded.smoothed_action[1] * config.motor_max_speed_rad_s,
        -config.motor_max_speed_rad_s,
        config.motor_max_speed_rad_s
    );

    const float unclamped_servo_target = decoded.smoothed_action[2] * kPi;
    const float angle_target = clampFloat(
        unclamped_servo_target,
        config.servo_min_angle_rad,
        config.servo_max_angle_rad
    );
    const float max_servo_delta = config.servo_max_rate_rad_s * dt_s;
    const float servo_delta = clampFloat(angle_target - state.servo_angle_rad, -max_servo_delta, max_servo_delta);
    state.servo_angle_rad += servo_delta;
    decoded.yaw_servo_target_rad = state.servo_angle_rad;
    return decoded;
}

const char* rlStopReasonName(RlStopReason reason) {
    switch (reason) {
        case RlStopReason::None: return "none";
        case RlStopReason::Cross4Layout: return "cross4_layout";
        case RlStopReason::MissingInputs: return "missing_inputs";
        case RlStopReason::GoalNotSet: return "goal_not_set";
        case RlStopReason::InvalidCruiseSpeed: return "invalid_cruise_speed";
        case RlStopReason::CommandTimeout: return "command_timeout";
        case RlStopReason::SensorTimeout: return "sensor_timeout";
        case RlStopReason::NonfiniteObservation: return "nonfinite_observation";
        case RlStopReason::NonfiniteAction: return "nonfinite_action";
        case RlStopReason::EmergencyStop: return "emergency_stop";
        case RlStopReason::ManualOverride: return "manual_override";
        case RlStopReason::ControllerSafety: return "controller_safety";
    }
    return "unknown";
}

RlPolicyController::RlPolicyController(RlPolicyConfig config) : config_(config) {}

RlPolicyStatus RlPolicyController::status(std::uint32_t availability_mask) const {
    RlPolicyStatus status;
    status.mode = mode_;
    status.active = mode_ == RlControlMode::RlPolicy && !safe_stop_latched_;
    status.safe_stop_latched = safe_stop_latched_;
    status.goal_valid = goal_valid_;
    status.stop_reason = stop_reason_;
    status.refusal_reason = refusal_reason_;
    status.missing_inputs = static_cast<std::uint32_t>(kRlInputAll) & ~availability_mask;
    return status;
}

bool RlPolicyController::setGoal(float x_m, float y_m, float yaw_rad, std::uint32_t now_ms) {
    if (!finite(x_m) || !finite(y_m) || !finite(yaw_rad)) {
        if (mode_ == RlControlMode::RlPolicy) {
            latchSafeStop(RlStopReason::NonfiniteObservation);
        }
        return false;
    }
    goal_x_m_ = x_m;
    goal_y_m_ = y_m;
    goal_yaw_rad_ = yaw_rad;
    goal_valid_ = true;
    if (mode_ == RlControlMode::RlPolicy) {
        // A goal received during active RL is defined relative to the current
        // robot pose, so the local odometry frame restarts at zero here.
        resetRlOdometry(odometry_);
#if defined(AIDA_POLICY_RECURRENT)
        aida_policy_reset();
#endif
    }
    last_command_ms_ = now_ms;
    return true;
}

bool RlPolicyController::setHeadYawCommand(float head_yaw_cmd_rad, std::uint32_t now_ms) {
    if (!finite(head_yaw_cmd_rad)) {
        if (mode_ == RlControlMode::RlPolicy) {
            latchSafeStop(RlStopReason::NonfiniteObservation);
        }
        return false;
    }
    // Stored in the local odometry frame; unlike a new goal this does not
    // restart odometry, so the command stays relative to the RL-enable pose.
    head_yaw_cmd_rad_ = wrapRlAngle(head_yaw_cmd_rad);
    last_command_ms_ = now_ms;
    return true;
}

bool RlPolicyController::setTargetCruiseSpeed(float speed_m_s, std::uint32_t now_ms) {
    if (!finite(speed_m_s) || speed_m_s < kCruiseSpeedMinMps || speed_m_s > kCruiseSpeedMaxMps) {
        if (mode_ == RlControlMode::RlPolicy) {
            latchSafeStop(RlStopReason::InvalidCruiseSpeed);
        } else {
            refusal_reason_ = RlStopReason::InvalidCruiseSpeed;
        }
        return false;
    }
    target_cruise_speed_m_s_ = speed_m_s;
    last_command_ms_ = now_ms;
    return true;
}

bool RlPolicyController::requestEnable(
    std::uint32_t now_ms,
    std::uint32_t availability_mask,
    float current_servo_angle_rad
) {
    refusal_reason_ = RlStopReason::None;
    if (config_.drive_layout == DriveLayout::Cross4) {
        refusal_reason_ = RlStopReason::Cross4Layout;
        mode_ = RlControlMode::Manual;
        return false;
    }
    if ((availability_mask & kRlInputAll) != kRlInputAll) {
        refusal_reason_ = RlStopReason::MissingInputs;
        mode_ = RlControlMode::Manual;
        return false;
    }
    if (!goal_valid_) {
        refusal_reason_ = RlStopReason::GoalNotSet;
        mode_ = RlControlMode::Manual;
        return false;
    }
    if (!cruiseSpeedValid()) {
        refusal_reason_ = RlStopReason::InvalidCruiseSpeed;
        mode_ = RlControlMode::Manual;
        return false;
    }

    mode_ = RlControlMode::RlPolicy;
    safe_stop_latched_ = false;
    stop_reason_ = RlStopReason::None;
    last_command_ms_ = now_ms;
    prev_action_[0] = 0.0f;
    prev_action_[1] = 0.0f;
    prev_action_[2] = 0.0f;
    decoder_state_ = {};
    decoder_state_.servo_angle_rad = clampFloat(
        finite(current_servo_angle_rad) ? current_servo_angle_rad : 0.0f,
        config_.decoder.servo_min_angle_rad,
        config_.decoder.servo_max_angle_rad
    );
    resetRlOdometry(odometry_);
#if defined(AIDA_POLICY_RECURRENT)
    aida_policy_reset();
#endif
    modeled_yaw_servo_rate_rad_s_ = 0.0f;
    held_servo_angle_rad_ = decoder_state_.servo_angle_rad;
    return true;
}

void RlPolicyController::requestDisable() {
    mode_ = RlControlMode::Manual;
}

void RlPolicyController::notifyManualCommand() {
    if (mode_ == RlControlMode::RlPolicy) {
        latchSafeStop(RlStopReason::ManualOverride);
    }
    mode_ = RlControlMode::Manual;
}

void RlPolicyController::emergencyStop() {
    if (mode_ == RlControlMode::RlPolicy) {
        latchSafeStop(RlStopReason::EmergencyStop);
    } else {
        stop_reason_ = RlStopReason::EmergencyStop;
    }
    mode_ = RlControlMode::Manual;
}

void RlPolicyController::notifyControllerSafety() {
    if (mode_ == RlControlMode::RlPolicy) {
        latchSafeStop(RlStopReason::ControllerSafety);
    }
}

RlPolicyOutput RlPolicyController::update(
    const RlObservationInput& sensed_input,
    std::uint32_t availability_mask,
    std::uint32_t sensor_timestamp_ms,
    std::uint32_t now_ms,
    float dt_s
) {
    RlPolicyOutput output;
    output.safe_stop_latched = safe_stop_latched_;
    output.stop_reason = stop_reason_;
    output.yaw_servo_target_rad = held_servo_angle_rad_;
    if (mode_ != RlControlMode::RlPolicy) {
        return output;
    }

    output.override_outputs = true;
    output.missing_inputs = static_cast<std::uint32_t>(kRlInputAll) & ~availability_mask;

    if (safe_stop_latched_) {
        output.safe_stop_latched = true;
        output.stop_reason = stop_reason_;
        return output;
    }
    if (output.missing_inputs != 0) {
        latchSafeStop(RlStopReason::MissingInputs);
    } else if (!cruiseSpeedValid()) {
        latchSafeStop(RlStopReason::InvalidCruiseSpeed);
    } else if (!commandFresh(now_ms)) {
        latchSafeStop(RlStopReason::CommandTimeout);
    } else if (!sensorFresh(sensor_timestamp_ms, now_ms)) {
        latchSafeStop(RlStopReason::SensorTimeout);
    }

    if (safe_stop_latched_) {
        output.safe_stop_latched = true;
        output.stop_reason = stop_reason_;
        output.missing_inputs = static_cast<std::uint32_t>(kRlInputAll) & ~availability_mask;
        return output;
    }

    // Consume this 10 ms sensor sample once before building the observation.
    // The first update after enable therefore matches the first MJX env.step.
    integrateRlOdometry(
        odometry_,
        sensed_input.wheel_left_rad_s,
        sensed_input.wheel_right_rad_s,
        sensed_input.imu_gyro_z_rad_s,
        dt_s
    );

    RlObservationInput input = sensed_input;
    input.goal_x_m = goal_x_m_;
    input.goal_y_m = goal_y_m_;
    input.goal_yaw_rad = goal_yaw_rad_;
    input.odom_x_m = odometry_.x_m;
    input.odom_y_m = odometry_.y_m;
    input.odom_yaw_rad = odometry_.yaw_rad;
    input.target_cruise_speed_m_s = target_cruise_speed_m_s_;
    input.head_yaw_cmd_rad = head_yaw_cmd_rad_;
    input.modeled_yaw_servo_angle_rad = decoder_state_.servo_angle_rad;
    input.modeled_yaw_servo_rate_rad_s = modeled_yaw_servo_rate_rad_s_;
    for (std::size_t index = 0; index < kActionDim; ++index) {
        input.prev_action[index] = prev_action_[index];
    }

    RlObservationFlags obs_flags;
    buildRlObservation(input, output.obs, &obs_flags);
    output.nonfinite_observation = obs_flags.nonfinite_input || obs_flags.nonfinite_output;
    if (output.nonfinite_observation) {
        latchSafeStop(RlStopReason::NonfiniteObservation);
        output.safe_stop_latched = true;
        output.stop_reason = stop_reason_;
        return output;
    }

    float raw_action[kActionDim] = {0.0f, 0.0f, 0.0f};
    aida_policy_infer(output.obs, raw_action);
    const float servo_angle_before_decode = decoder_state_.servo_angle_rad;
    RlDecodedAction decoded = decodeRlAction(raw_action, dt_s, config_.decoder, decoder_state_);
    if (decoded.nonfinite_action) {
        latchSafeStop(RlStopReason::NonfiniteAction);
        output.safe_stop_latched = true;
        output.stop_reason = stop_reason_;
        return output;
    }

    for (std::size_t index = 0; index < kActionDim; ++index) {
        prev_action_[index] = decoded.raw_action[index];
        output.raw_action[index] = decoded.raw_action[index];
        output.smoothed_action[index] = decoded.smoothed_action[index];
    }
    modeled_yaw_servo_rate_rad_s_ = (decoded.yaw_servo_target_rad - servo_angle_before_decode) / dt_s;
    held_servo_angle_rad_ = decoded.yaw_servo_target_rad;
    output.wheel_left_target_rad_s = decoded.wheel_left_target_rad_s;
    output.wheel_right_target_rad_s = decoded.wheel_right_target_rad_s;
    output.yaw_servo_target_rad = decoded.yaw_servo_target_rad;
    output.active = true;
    return output;
}

void RlPolicyController::latchSafeStop(RlStopReason reason) {
    safe_stop_latched_ = true;
    stop_reason_ = reason;
}

bool RlPolicyController::commandFresh(std::uint32_t now_ms) const {
    if (config_.command_timeout_ms == 0) {
        return true;
    }
    return !elapsedAtLeast(now_ms, last_command_ms_, config_.command_timeout_ms);
}

bool RlPolicyController::sensorFresh(std::uint32_t sensor_timestamp_ms, std::uint32_t now_ms) const {
    if (config_.sensor_timeout_ms == 0) {
        return true;
    }
    return !elapsedAtLeast(now_ms, sensor_timestamp_ms, config_.sensor_timeout_ms);
}

bool RlPolicyController::cruiseSpeedValid() const {
    return finite(target_cruise_speed_m_s_)
        && target_cruise_speed_m_s_ >= kCruiseSpeedMinMps
        && target_cruise_speed_m_s_ <= kCruiseSpeedMaxMps;
}

}  // namespace aida::body::rl
