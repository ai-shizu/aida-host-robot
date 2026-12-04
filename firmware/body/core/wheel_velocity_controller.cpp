#include "wheel_velocity_controller.h"

namespace aida::body {

WheelVelocityController::WheelVelocityController() = default;

WheelVelocityController::WheelVelocityController(WheelPidConfig config) : config_(config) {}

void WheelVelocityController::reset() {
    slewed_target_rad_s_ = 0.0f;
    integral_ = 0.0f;
    previous_error_ = 0.0f;
    initialized_ = false;
}

float WheelVelocityController::update(float target_speed_rad_s, float measured_speed_rad_s, float dt_s) {
    if (dt_s <= 0.0f) {
        return 0.0f;
    }
    if (!initialized_) {
        slewed_target_rad_s_ = measured_speed_rad_s;
        previous_error_ = target_speed_rad_s - measured_speed_rad_s;
        initialized_ = true;
    }

    const float target_delta = clamp(
        target_speed_rad_s - slewed_target_rad_s_,
        -config_.target_slew_rad_s2 * dt_s,
        config_.target_slew_rad_s2 * dt_s
    );
    slewed_target_rad_s_ += target_delta;

    const float error = slewed_target_rad_s_ - measured_speed_rad_s;
    const float candidate_integral = clamp(
        integral_ + error * dt_s,
        -config_.integral_limit,
        config_.integral_limit
    );
    const float derivative = (error - previous_error_) / dt_s;
    previous_error_ = error;

    const float unsaturated = config_.feedforward_duty_per_rad_s * slewed_target_rad_s_
        + config_.kp * error
        + config_.ki * candidate_integral
        + config_.kd * derivative;
    const float duty = clamp(unsaturated, -config_.max_duty, config_.max_duty);

    const bool saturated_same_direction = (unsaturated != duty)
        && ((unsaturated > 0.0f && error > 0.0f) || (unsaturated < 0.0f && error < 0.0f));
    if (!saturated_same_direction) {
        integral_ = candidate_integral;
    }

    return duty;
}

}  // namespace aida::body
