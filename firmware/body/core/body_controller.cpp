#include "body_controller.h"

#include "control_constants.h"

#include <algorithm>
#include <cmath>

namespace aida::body {

BodyController::BodyController(BodyControllerConfig config)
    : config_(config),
      attitude_(config.attitude),
      kinematics_(config.drive),
      stabilizer_(config.lqr),
      slip_monitor_(config.slip),
      tof_safety_(config.tof),
      neck_servo_(config.neck_servo) {
    for (WheelVelocityController& controller : wheel_controllers_) {
        controller = WheelVelocityController(config.wheel_pid);
    }
}

void BodyController::reset() {
    attitude_.reset();
    slip_monitor_.reset();
    tof_safety_.reset();
    primitives_.stop();
    neck_servo_.reset();
    wheel_bench_mode_ = WheelBenchMode::Inactive;
    external_wheel_speed_override_active_ = false;
    external_left_wheel_target_rad_s_ = 0.0f;
    external_right_wheel_target_rad_s_ = 0.0f;
    for (WheelVelocityController& controller : wheel_controllers_) {
        controller.reset();
    }
    manual_command_ = {};
    reference_position_m_ = {};
    reference_velocity_m_s_ = {};
    estimated_position_m_ = {};
    estimated_velocity_m_s_ = {};
    torque_nm_ = {};
    latest_linear_accel_m_s2_ = {};
    slip_status_ = {};
    tof_status_ = {};
    last_output_ = {};
    imu_invalid_elapsed_s_ = 0.0f;
    encoder_invalid_elapsed_s_ = 0.0f;
    encoder_stall_elapsed_s_.fill(0.0f);
    imu_recover_elapsed_s_ = 0.0f;
    encoder_recover_elapsed_s_ = 0.0f;
    imu_fault_ = false;
    encoder_fault_ = false;
    encoder_stall_fault_ = false;
    emergency_stop_active_ = false;
    edge_latched_ = false;
    primitive_anchor_valid_ = false;
    edge_release_elapsed_s_ = 0.0f;
    control_elapsed_s_ = 0.0f;
    no_tof_origin_m_ = {};
    no_tof_bound_latched_ = false;
}

void BodyController::setVelocityCommand(Vec2 normalized_velocity) {
    if (emergency_stop_active_ && norm(normalized_velocity) >= 0.001f) {
        return;
    }
    wheel_bench_mode_ = WheelBenchMode::Inactive;
    manual_command_ = clamped(normalized_velocity, -1.0f, 1.0f);
    if (norm(manual_command_) < 0.001f) {
        reference_position_m_ = estimated_position_m_;
        reference_velocity_m_s_ = {};
    }
}

bool BodyController::motionCommandsSuppressed() const {
    return imu_fault_ || encoder_fault_ || encoder_stall_fault_ || emergency_stop_active_
        || tof_status_.override_active || edge_latched_ || no_tof_bound_latched_;
}

bool BodyController::startMotion(const MotionCommand& command, std::uint32_t now_us) {
    if (motionCommandsSuppressed() && command.action != RobotAction::Hold) {
        return false;
    }
    MotionCommand bounded = command;
    if (noTofGuardActive() && bounded.duration_ms > config_.no_tof_guard.max_action_duration_ms) {
        bounded.duration_ms = config_.no_tof_guard.max_action_duration_ms;
    }
    wheel_bench_mode_ = WheelBenchMode::Inactive;
    if (!primitives_.start(bounded, now_us)) {
        return false;
    }
    neck_servo_.startMotion(bounded, now_us);
    reference_position_m_ = estimated_position_m_;
    reference_velocity_m_s_ = {};
    primitive_anchor_position_m_ = estimated_position_m_;
    primitive_anchor_valid_ = motionPrimitiveReturnsToOrigin(command.action);
    return true;
}

bool BodyController::startYawBench(float wheel_delta_rad_s, std::uint32_t duration_ms) {
    if (duration_ms == 0 || std::fabs(wheel_delta_rad_s) < 0.001f) {
        return false;
    }
    if (emergency_stop_active_ || no_tof_bound_latched_ || control_elapsed_s_ < config_.head_retention_startup_time_s) {
        return false;
    }
    if (noTofGuardActive()) {
        duration_ms = std::min(duration_ms, config_.no_tof_guard.max_bench_duration_ms);
    }
    const float delta = clamp(
        wheel_delta_rad_s,
        -config_.max_yaw_bench_wheel_delta_rad_s,
        config_.max_yaw_bench_wheel_delta_rad_s
    );
    primitives_.stop();
    neck_servo_.stopMotion();
    primitive_anchor_valid_ = false;
    manual_command_ = {};
    reference_position_m_ = estimated_position_m_;
    reference_velocity_m_s_ = {};
    wheel_bench_mode_ = WheelBenchMode::Yaw;
    wheel_bench_targets_rad_s_.fill(0.0f);
    if (config_.drive.layout == DriveLayout::Differential2) {
        wheel_bench_targets_rad_s_[0] = -delta;
        wheel_bench_targets_rad_s_[1] = delta;
    } else {
        wheel_bench_targets_rad_s_ = {delta, -delta, delta, -delta};
    }
    wheel_bench_elapsed_s_ = 0.0f;
    wheel_bench_duration_s_ = static_cast<float>(duration_ms) * 0.001f;
    return true;
}

bool BodyController::startWheelBench(std::size_t wheel_index, float wheel_speed_rad_s, std::uint32_t duration_ms) {
    if (wheel_index >= kinematics_.activeWheelCount() || duration_ms == 0 || std::fabs(wheel_speed_rad_s) < 0.001f) {
        return false;
    }
    if (emergency_stop_active_ || no_tof_bound_latched_ || control_elapsed_s_ < config_.head_retention_startup_time_s) {
        return false;
    }
    if (noTofGuardActive()) {
        duration_ms = std::min(duration_ms, config_.no_tof_guard.max_bench_duration_ms);
    }
    primitives_.stop();
    neck_servo_.stopMotion();
    primitive_anchor_valid_ = false;
    manual_command_ = {};
    reference_position_m_ = estimated_position_m_;
    reference_velocity_m_s_ = {};
    wheel_bench_mode_ = WheelBenchMode::SingleWheel;
    wheel_bench_targets_rad_s_.fill(0.0f);
    wheel_bench_targets_rad_s_[wheel_index] = clamp(
        wheel_speed_rad_s,
        -config_.max_wheel_bench_speed_rad_s,
        config_.max_wheel_bench_speed_rad_s
    );
    wheel_bench_elapsed_s_ = 0.0f;
    wheel_bench_duration_s_ = static_cast<float>(duration_ms) * 0.001f;
    return true;
}

void BodyController::stopMotion() {
    primitives_.stop();
    neck_servo_.stopMotion();
    primitive_anchor_valid_ = false;
    wheel_bench_mode_ = WheelBenchMode::Inactive;
}

void BodyController::setNeckServoAngle(float angle_deg) {
    neck_servo_.setAngleCommand(angle_deg);
}

void BodyController::setExternalWheelSpeedTargets(float left_rad_s, float right_rad_s) {
    if (config_.drive.layout != DriveLayout::Differential2) {
        return;
    }
    external_left_wheel_target_rad_s_ = clamp(left_rad_s, -25.0f, 25.0f);
    external_right_wheel_target_rad_s_ = clamp(right_rad_s, -25.0f, 25.0f);
    external_wheel_speed_override_active_ = true;
}

void BodyController::clearExternalWheelSpeedTargets() {
    external_wheel_speed_override_active_ = false;
    external_left_wheel_target_rad_s_ = 0.0f;
    external_right_wheel_target_rad_s_ = 0.0f;
}

bool BodyController::externalWheelSpeedOverrideActive() const {
    return external_wheel_speed_override_active_;
}

void BodyController::emergencyStop() {
    stopMotion();
    neck_servo_.setSafetyHalt(true);
    manual_command_ = {};
    torque_nm_ = {};
    head_retention_centering_enabled_ = false;
    emergency_stop_active_ = true;
    for (WheelVelocityController& controller : wheel_controllers_) {
        controller.reset();
    }
}

bool BodyController::emergencyStopActive() const {
    return emergency_stop_active_;
}

void BodyController::setHeadRetentionCenteringEnabled(bool enabled) {
    head_retention_centering_enabled_ = enabled;
}

void BodyController::clearLatchedFaults() {
    encoder_stall_fault_ = false;
    encoder_stall_elapsed_s_.fill(0.0f);
    emergency_stop_active_ = false;
    // RESET releases the no-ToF travel bound and re-arms it around the
    // current position, so the operator can recover after moving the robot.
    no_tof_bound_latched_ = false;
    no_tof_origin_m_ = estimated_position_m_;
}

HeadRetentionStatus BodyController::makeHeadRetentionStatus(
    bool startup_active,
    float torque_scale,
    float slip_torque_scale
) const {
    HeadRetentionStatus status;
    status.startup_active = startup_active;
    status.centering_enabled = head_retention_centering_enabled_;
    status.torque_scale = torque_scale;
    status.torque_limit_nm = config_.head_retention_torque_limit_nm * torque_scale;
    status.acceleration_limit_m_s2 = config_.normal_acceleration_m_s2 * slip_torque_scale;
    if (config_.head_retention_acceleration_limit_m_s2 > 0.0f) {
        status.acceleration_limit_m_s2 = std::min(
            status.acceleration_limit_m_s2,
            config_.head_retention_acceleration_limit_m_s2
        );
    }
    status.speed_limit_m_s = config_.max_speed_m_s;
    if (config_.head_retention_speed_limit_m_s > 0.0f) {
        status.speed_limit_m_s = std::min(status.speed_limit_m_s, config_.head_retention_speed_limit_m_s);
    }
    return status;
}

ControlOutput BodyController::makeFaultOutput(const CommandStatus& command_status) {
    reference_position_m_ = {};
    estimated_position_m_ = {};
    reference_velocity_m_s_ = {};
    torque_nm_ = {};
    manual_command_ = {};
    primitives_.stop();
    neck_servo_.stopMotion();
    wheel_bench_mode_ = WheelBenchMode::Inactive;
    for (WheelVelocityController& controller : wheel_controllers_) {
        controller.reset();
    }

    ControlOutput output;
    output.reference_position_m = reference_position_m_;
    output.reference_velocity_m_s = reference_velocity_m_s_;
    output.estimated_position_m = estimated_position_m_;
    output.estimated_velocity_m_s = estimated_velocity_m_s_;
    output.torque_nm = torque_nm_;
    output.roll_rad = attitude_.rollRad();
    output.pitch_rad = attitude_.pitchRad();
    output.slip_severity = slip_status_.severity;
    output.drive_state = DriveState::FaultStopped;
    output.tof = tof_status_;
    output.command = command_status;
    output.neck_servo = neck_servo_.status();
    const float torque_scale = config_.head_retention_torque_ramp_s > 0.0f
        ? clamp(control_elapsed_s_ / config_.head_retention_torque_ramp_s, 0.0f, 1.0f)
        : 1.0f;
    output.head_retention = makeHeadRetentionStatus(
        control_elapsed_s_ < config_.head_retention_startup_time_s,
        torque_scale,
        1.0f
    );
    output.motion_active = primitives_.active();
    output.brake_requested = true;
    last_output_ = output;
    return output;
}

ControlOutput BodyController::makeEmergencyStopOutput() {
    reference_position_m_ = estimated_position_m_;
    reference_velocity_m_s_ = {};
    torque_nm_ = {};
    for (WheelVelocityController& controller : wheel_controllers_) {
        controller.reset();
    }

    ControlOutput output;
    output.reference_position_m = reference_position_m_;
    output.reference_velocity_m_s = reference_velocity_m_s_;
    output.estimated_position_m = estimated_position_m_;
    output.estimated_velocity_m_s = estimated_velocity_m_s_;
    output.torque_nm = torque_nm_;
    output.roll_rad = attitude_.rollRad();
    output.pitch_rad = attitude_.pitchRad();
    output.slip_severity = slip_status_.severity;
    output.drive_state = DriveState::EmergencyStop;
    output.tof = tof_status_;
    output.neck_servo = neck_servo_.status();
    const float torque_scale = config_.head_retention_torque_ramp_s > 0.0f
        ? clamp(control_elapsed_s_ / config_.head_retention_torque_ramp_s, 0.0f, 1.0f)
        : 1.0f;
    output.head_retention = makeHeadRetentionStatus(
        control_elapsed_s_ < config_.head_retention_startup_time_s,
        torque_scale,
        1.0f
    );
    output.brake_requested = true;
    last_output_ = output;
    return output;
}

float BodyController::headRetentionReleaseProgress() const {
    if (config_.head_retention_release_time_s <= 0.0f) {
        return control_elapsed_s_ >= config_.head_retention_startup_time_s ? 1.0f : 0.0f;
    }
    return clamp(
        (control_elapsed_s_ - config_.head_retention_startup_time_s) / config_.head_retention_release_time_s,
        0.0f,
        1.0f
    );
}

float BodyController::headRetentionBlend(float startup_value, float operation_value) const {
    const float release = headRetentionReleaseProgress();
    return startup_value + (operation_value - startup_value) * release;
}

void BodyController::advanceReference(Vec2 desired_normalized, float dt_s, bool emergency) {
    float acceleration_limit = emergency
        ? config_.emergency_acceleration_m_s2
        : config_.normal_acceleration_m_s2 * slip_status_.torque_scale;
    if (!emergency && config_.head_retention_acceleration_limit_m_s2 > 0.0f) {
        acceleration_limit = std::min(
            acceleration_limit,
            headRetentionBlend(
                config_.head_retention_acceleration_limit_m_s2,
                config_.head_retention_operation_acceleration_limit_m_s2 > 0.0f
                    ? config_.head_retention_operation_acceleration_limit_m_s2
                    : config_.normal_acceleration_m_s2
            )
        );
    }
    Vec2 desired_clamped = clamped(desired_normalized, -1.0f, 1.0f);
    if (config_.drive.layout == DriveLayout::Differential2) {
        // Fixed differential wheels can never actuate the lateral axis, so the
        // unachievable y component must not consume acceleration or speed
        // budget that the x axis could use.  Higher layers steer by yawing
        // first instead of commanding lateral translation.
        desired_clamped.y = 0.0f;
    }
    const Vec2 desired_velocity = desired_clamped * config_.max_speed_m_s;
    const float max_delta = acceleration_limit * dt_s;
    Vec2 velocity_delta = desired_velocity - reference_velocity_m_s_;
    const float velocity_delta_norm = norm(velocity_delta);
    if (velocity_delta_norm > max_delta) {
        velocity_delta = velocity_delta * (max_delta / velocity_delta_norm);
    }
    reference_velocity_m_s_ = reference_velocity_m_s_ + velocity_delta;
    float reference_speed_limit = config_.max_speed_m_s;
    if (!emergency && config_.head_retention_speed_limit_m_s > 0.0f) {
        reference_speed_limit = std::min(
            reference_speed_limit,
            headRetentionBlend(
                config_.head_retention_speed_limit_m_s,
                config_.head_retention_operation_speed_limit_m_s > 0.0f
                    ? config_.head_retention_operation_speed_limit_m_s
                    : config_.max_speed_m_s
            )
        );
    }
    const float reference_speed = norm(reference_velocity_m_s_);
    if (reference_speed > reference_speed_limit) {
        reference_velocity_m_s_ = reference_velocity_m_s_ * (reference_speed_limit / reference_speed);
    }
    reference_position_m_ = reference_position_m_ + reference_velocity_m_s_ * dt_s;
}

ControlOutput BodyController::update(const SensorFrame& frame, float dt_s) {
    if (dt_s <= 0.0f) {
        return last_output_;
    }
    dt_s = clamp(dt_s, 0.0005f, 0.05f);
    control_elapsed_s_ += dt_s;

    if (frame.imu.valid) {
        imu_invalid_elapsed_s_ = 0.0f;
        imu_recover_elapsed_s_ += dt_s;
        if (imu_fault_ && imu_recover_elapsed_s_ >= config_.sensor_recover_time_s) {
            imu_fault_ = false;
        }
        attitude_.update(frame.imu, dt_s);
    } else {
        imu_invalid_elapsed_s_ += dt_s;
        imu_recover_elapsed_s_ = 0.0f;
        if (imu_invalid_elapsed_s_ >= config_.imu_fault_timeout_s) {
            imu_fault_ = true;
        }
    }

    if (frame.encoders_valid) {
        encoder_invalid_elapsed_s_ = 0.0f;
        encoder_recover_elapsed_s_ += dt_s;
        if (encoder_fault_ && encoder_recover_elapsed_s_ >= config_.sensor_recover_time_s) {
            encoder_fault_ = false;
        }
        estimated_velocity_m_s_ = kinematics_.wheelToBodyVelocity(frame.wheel_speed_rad_s);
    } else {
        encoder_invalid_elapsed_s_ += dt_s;
        encoder_recover_elapsed_s_ = 0.0f;
        estimated_velocity_m_s_ = {};
        if (encoder_invalid_elapsed_s_ >= config_.encoder_fault_timeout_s) {
            encoder_fault_ = true;
        }
    }
    estimated_position_m_ = estimated_position_m_ + estimated_velocity_m_s_ * dt_s;

    if (frame.encoders_valid) {
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            const bool driven = std::fabs(last_output_.motor_duty[index]) >= config_.encoder_stall_duty_threshold;
            const bool moving = std::fabs(frame.wheel_speed_rad_s[index]) >= config_.encoder_stall_speed_rad_s;
            if (driven && !moving) {
                encoder_stall_elapsed_s_[index] += dt_s;
                if (encoder_stall_elapsed_s_[index] >= config_.encoder_stall_fault_time_s) {
                    encoder_stall_fault_ = true;
                }
            } else {
                encoder_stall_elapsed_s_[index] = 0.0f;
            }
        }
    }

    if (frame.imu.valid) {
        const Vec3 linear_acceleration = attitude_.linearAcceleration(frame.imu);
        latest_linear_accel_m_s2_ = {linear_acceleration.x, linear_acceleration.y};
        slip_status_ = slip_monitor_.update(
            estimated_velocity_m_s_,
            latest_linear_accel_m_s2_,
            dt_s
        );
    }

    tof_status_ = tof_safety_.update(frame.tof, dt_s);
    if (noTofGuardActive() && !no_tof_bound_latched_) {
        const Vec2 travel{
            estimated_position_m_.x - no_tof_origin_m_.x,
            estimated_position_m_.y - no_tof_origin_m_.y,
        };
        if (norm(travel) > config_.no_tof_guard.travel_radius_m) {
            no_tof_bound_latched_ = true;
            primitives_.stop();
            manual_command_ = {};
            wheel_bench_mode_ = WheelBenchMode::Inactive;
        }
    }
    neck_servo_.setSafetyHalt(motionCommandsSuppressed());
    neck_servo_.update(
        frame.imu.valid ? frame.imu.gyro_rad_s.z : 0.0f,
        frame.timestamp_us,
        dt_s
    );

    Vec2 desired_normalized = manual_command_;
    float requested_yaw_rate_dps = 0.0f;
    const PrimitiveOutput primitive = primitives_.sample(frame.timestamp_us);
    if (primitive.active) {
        desired_normalized = primitive.normalized_velocity;
        requested_yaw_rate_dps = primitive.yaw_rate_dps;
    }
    float wheel_yaw_rate_dps = config_.neck_servo.enabled ? 0.0f : requested_yaw_rate_dps;
    if (noTofGuardActive()) {
        const float scale = clamp(config_.no_tof_guard.velocity_scale, 0.0f, 1.0f);
        desired_normalized = desired_normalized * scale;
        wheel_yaw_rate_dps *= scale;
    }
    const CommandStatus command_status{
        desired_normalized,
        requested_yaw_rate_dps,
        norm(desired_normalized) >= 0.001f || std::fabs(requested_yaw_rate_dps) >= 0.001f,
    };
    if (imu_fault_ || encoder_fault_ || encoder_stall_fault_) {
        return makeFaultOutput(command_status);
    }
    if (emergency_stop_active_) {
        return makeEmergencyStopOutput();
    }

    if (tof_status_.edge_detected) {
        edge_latched_ = true;
        edge_release_elapsed_s_ = 0.0f;
    }

    const bool high_level_command_zero = norm(desired_normalized) < 0.001f
        && std::fabs(requested_yaw_rate_dps) < 0.001f;
    const bool safety_override = tof_status_.override_active || edge_latched_ || no_tof_bound_latched_;
    if (safety_override) {
        desired_normalized = {};
        wheel_yaw_rate_dps = 0.0f;
    }
    if (edge_latched_) {
        if (high_level_command_zero && tof_status_.state == TofSafetyState::Clear) {
            edge_release_elapsed_s_ += dt_s;
            if (edge_release_elapsed_s_ >= config_.edge_command_release_time_s) {
                edge_latched_ = false;
                edge_release_elapsed_s_ = 0.0f;
            }
        } else {
            edge_release_elapsed_s_ = 0.0f;
        }
    }

    const bool head_retention_startup = control_elapsed_s_ < config_.head_retention_startup_time_s;
    if (head_retention_startup && !safety_override) {
        desired_normalized = {};
        wheel_yaw_rate_dps = 0.0f;
    }
    advanceReference(desired_normalized, dt_s, safety_override);
    if (head_retention_startup && !safety_override) {
        reference_position_m_ = estimated_position_m_;
    }
    if (primitive.finished && primitive_anchor_valid_) {
        reference_position_m_ = primitive_anchor_position_m_;
        reference_velocity_m_s_ = {};
        primitive_anchor_valid_ = false;
    }
    if (safety_override) {
        reference_position_m_ = estimated_position_m_;
    }

    const float position_error_x = clamp(
        estimated_position_m_.x - reference_position_m_.x,
        -config_.max_position_error_m,
        config_.max_position_error_m
    );
    const float position_error_y = clamp(
        estimated_position_m_.y - reference_position_m_.y,
        -config_.max_position_error_m,
        config_.max_position_error_m
    );

    const PlanarAxisState x_state{
        reference_position_m_.x + position_error_x,
        estimated_velocity_m_s_.x,
        config_.x_tilt_sign * attitude_.pitchRad(),
        config_.x_tilt_rate_sign * attitude_.pitchRateRadS(),
    };
    const PlanarAxisState y_state{
        reference_position_m_.y + position_error_y,
        estimated_velocity_m_s_.y,
        config_.y_tilt_sign * attitude_.rollRad(),
        config_.y_tilt_rate_sign * attitude_.rollRateRadS(),
    };
    const PlanarAxisReference x_reference{reference_position_m_.x, reference_velocity_m_s_.x};
    const PlanarAxisReference y_reference{reference_position_m_.y, reference_velocity_m_s_.y};

    float head_retention_torque_scale = 1.0f;
    if (config_.head_retention_torque_ramp_s > 0.0f) {
        head_retention_torque_scale = clamp(control_elapsed_s_ / config_.head_retention_torque_ramp_s, 0.0f, 1.0f);
    }
    PlanarAxisGainScale gain_scale{
        headRetentionBlend(config_.head_retention_position_gain_scale, 1.0f),
        headRetentionBlend(config_.head_retention_velocity_gain_scale, 1.0f),
        headRetentionBlend(config_.head_retention_tilt_gain_scale, 1.0f),
        headRetentionBlend(config_.head_retention_tilt_rate_gain_scale, 1.0f),
    };
    torque_nm_ = {
        stabilizer_.axisTorqueNm(x_state, x_reference, gain_scale) * slip_status_.torque_scale * head_retention_torque_scale,
        stabilizer_.axisTorqueNm(y_state, y_reference, gain_scale) * slip_status_.torque_scale * head_retention_torque_scale,
    };
    if (config_.head_retention_torque_limit_nm > 0.0f) {
        const float torque_limit = headRetentionBlend(
            config_.head_retention_torque_limit_nm,
            config_.head_retention_operation_torque_limit_nm > 0.0f
                ? config_.head_retention_operation_torque_limit_nm
                : constants::kTorqueLimitNm
        );
        const float ramped_torque_limit = torque_limit * head_retention_torque_scale;
        torque_nm_.x = clamp(torque_nm_.x, -ramped_torque_limit, ramped_torque_limit);
        torque_nm_.y = clamp(torque_nm_.y, -ramped_torque_limit, ramped_torque_limit);
    }

    const float velocity_correction = constants::kTranslationalInputCoefficient * config_.actuator_time_constant_s;
    const bool stationary_centering = head_retention_centering_enabled_ && (head_retention_startup || high_level_command_zero);
    const float x_centering_scale = stationary_centering || (head_retention_centering_enabled_ && std::fabs(desired_normalized.x) > 0.001f) ? 1.0f : 0.0f;
    const float y_centering_scale = stationary_centering ? 1.0f : 0.0f;
    Vec2 target_linear_velocity{
        reference_velocity_m_s_.x + torque_nm_.x * velocity_correction
            + x_centering_scale * config_.head_retention_centering_x_gain_m_s_per_rad * x_state.tilt_rad,
        reference_velocity_m_s_.y + torque_nm_.y * velocity_correction
            + y_centering_scale * config_.head_retention_centering_y_gain_m_s_per_rad * y_state.tilt_rad,
    };
    float control_speed_limit = config_.max_control_speed_m_s;
    if (config_.head_retention_speed_limit_m_s > 0.0f) {
        control_speed_limit = std::min(
            control_speed_limit,
            headRetentionBlend(
                config_.head_retention_speed_limit_m_s,
                config_.head_retention_operation_speed_limit_m_s > 0.0f
                    ? config_.head_retention_operation_speed_limit_m_s
                    : config_.max_control_speed_m_s
            )
        );
    }
    const float target_speed = norm(target_linear_velocity);
    if (target_speed > control_speed_limit) {
        target_linear_velocity = target_linear_velocity * (control_speed_limit / target_speed);
    }

    const float yaw_rate_rad_s = degreesToRadians(clamp(
        wheel_yaw_rate_dps,
        -config_.max_yaw_rate_dps,
        config_.max_yaw_rate_dps
    ));
    WheelArray<float> target_wheel_speeds = kinematics_.bodyToWheelSpeeds(target_linear_velocity, yaw_rate_rad_s);
    if (wheelBenchActive()) {
        wheel_bench_elapsed_s_ += dt_s;
        if (wheel_bench_elapsed_s_ >= wheel_bench_duration_s_ || safety_override) {
            wheel_bench_mode_ = WheelBenchMode::Inactive;
            reference_position_m_ = estimated_position_m_;
            reference_velocity_m_s_ = {};
            target_wheel_speeds.fill(0.0f);
        } else {
            target_wheel_speeds = wheel_bench_targets_rad_s_;
        }
    }
    const bool external_wheel_override = external_wheel_speed_override_active_
        && config_.drive.layout == DriveLayout::Differential2
        && !safety_override
        && !head_retention_startup;
    if (external_wheel_override) {
        target_wheel_speeds.fill(0.0f);
        target_wheel_speeds[0] = external_left_wheel_target_rad_s_;
        target_wheel_speeds[1] = external_right_wheel_target_rad_s_;
    }

    ControlOutput output;
    output.target_wheel_speed_rad_s = target_wheel_speeds;
    output.measured_wheel_speed_rad_s = frame.wheel_speed_rad_s;
    for (std::size_t index = 0; index < kWheelCount; ++index) {
        if (index >= kinematics_.activeWheelCount()) {
            // Unpopulated slots must never be driven, even if noise or wiring
            // faults put non-zero values on their encoder inputs.
            output.motor_duty[index] = 0.0f;
            continue;
        }
        output.motor_duty[index] = wheel_controllers_[index].update(
            target_wheel_speeds[index],
            frame.wheel_speed_rad_s[index],
            dt_s
        );
    }

    output.reference_position_m = reference_position_m_;
    output.reference_velocity_m_s = reference_velocity_m_s_;
    output.estimated_position_m = estimated_position_m_;
    output.estimated_velocity_m_s = estimated_velocity_m_s_;
    output.torque_nm = torque_nm_;
    output.roll_rad = attitude_.rollRad();
    output.pitch_rad = attitude_.pitchRad();
    output.yaw_rate_rad_s = frame.imu.valid ? frame.imu.gyro_rad_s.z : 0.0f;
    output.slip_severity = slip_status_.severity;
    output.tof = tof_status_;
    output.command = command_status;
    output.neck_servo = neck_servo_.status();
    output.head_retention = makeHeadRetentionStatus(
        head_retention_startup,
        head_retention_torque_scale,
        slip_status_.torque_scale
    );
    output.motion_active = primitive.active;
    output.no_tof_bound_latched = no_tof_bound_latched_;

    if (tof_status_.state == TofSafetyState::Braking) {
        output.drive_state = DriveState::EdgeBraking;
    } else if (tof_status_.state == TofSafetyState::Hold || edge_latched_ || no_tof_bound_latched_) {
        output.drive_state = DriveState::EdgeHold;
    } else if (slip_status_.traction_limited) {
        output.drive_state = DriveState::TractionLimited;
    } else if (primitive.active) {
        output.drive_state = DriveState::MotionPrimitive;
    } else if (wheel_bench_mode_ == WheelBenchMode::Yaw) {
        output.drive_state = DriveState::YawBench;
    } else if (wheelBenchActive()) {
        output.drive_state = DriveState::WheelBench;
    } else if (external_wheel_override) {
        output.drive_state = DriveState::RlPolicy;
    } else if (norm(manual_command_) > 0.001f) {
        output.drive_state = DriveState::ManualVelocity;
    } else {
        output.drive_state = DriveState::Ready;
    }

    output.brake_requested = (tof_status_.override_active || edge_latched_ || no_tof_bound_latched_)
        && norm(reference_velocity_m_s_) < config_.stopped_speed_epsilon_m_s
        && norm(estimated_velocity_m_s_) < config_.stopped_speed_epsilon_m_s;

    last_output_ = output;
    return output;
}

}  // namespace aida::body
