#include "neck_servo_controller.h"

#include <algorithm>
#include <cmath>

namespace aida::body {
namespace {

float wrapDegrees180(float angle_deg) {
    float wrapped = std::fmod(angle_deg, 360.0f);
    if (wrapped > 180.0f) {
        wrapped -= 360.0f;
    } else if (wrapped < -180.0f) {
        wrapped += 360.0f;
    }
    return wrapped;
}

}  // namespace

NeckServoController::NeckServoController(NeckServoConfig config)
    : config_(config) {}

void NeckServoController::reset() {
    command_ = {};
    start_time_us_ = 0;
    motion_start_head_goal_yaw_deg_ = 0.0f;
    turn_travel_limit_deg_ = 0.0f;
    head_goal_yaw_deg_ = 0.0f;
    chassis_yaw_deg_ = 0.0f;
    target_angle_deg_ = 0.0f;
    commanded_angle_deg_ = 0.0f;
    hold_angle_deg_ = 0.0f;
    motion_active_ = false;
    safety_halted_ = false;
}

void NeckServoController::startMotion(const MotionCommand& command, std::uint32_t now_us) {
    const bool uses_neck_servo = command.action == RobotAction::TurnTo || command.action == RobotAction::Deny;
    if (!uses_neck_servo || !config_.enabled || command.duration_ms == 0 || command.duration_ms > 5000) {
        return;
    }
    command_ = command;
    command_.intensity = clamp(command_.intensity, 0.0f, 1.0f);
    start_time_us_ = now_us;
    motion_start_head_goal_yaw_deg_ = head_goal_yaw_deg_;
    if (command_.action == RobotAction::TurnTo) {
        const float start_relative_angle_deg = clamp(
            wrapDegrees180(head_goal_yaw_deg_ - chassis_yaw_deg_),
            config_.min_angle_deg,
            config_.max_angle_deg
        );
        const float available_travel_deg = turnRateDps() >= 0.0f
            ? config_.max_angle_deg - start_relative_angle_deg
            : start_relative_angle_deg - config_.min_angle_deg;
        turn_travel_limit_deg_ = clamp(
            available_travel_deg,
            0.0f,
            config_.max_angle_deg - config_.min_angle_deg
        );
    }
    motion_active_ = true;
}

void NeckServoController::stopMotion() {
    motion_active_ = false;
}

void NeckServoController::setSafetyHalt(bool halted) {
    if (!config_.enabled) {
        return;
    }
    if (halted) {
        motion_active_ = false;
        if (!safety_halted_) {
            hold_angle_deg_ = commanded_angle_deg_;
            safety_halted_ = true;
        }
        return;
    }
    if (!safety_halted_) {
        return;
    }
    safety_halted_ = false;
    head_goal_yaw_deg_ = wrapDegrees180(chassis_yaw_deg_ + hold_angle_deg_);
    target_angle_deg_ = hold_angle_deg_;
}

void NeckServoController::setAngleCommand(float angle_deg) {
    if (!config_.enabled) {
        return;
    }
    motion_active_ = false;
    const float clamped_angle = clamp(angle_deg, config_.min_angle_deg, config_.max_angle_deg);
    head_goal_yaw_deg_ = wrapDegrees180(chassis_yaw_deg_ + clamped_angle);
}

float NeckServoController::turnRateDps() const {
    const float fallback_rate = kDefaultTurnYawRateDps * clamp(command_.intensity, 0.15f, 1.0f);
    const float requested_rate = command_.head_yaw_rate_dps != 0.0f
        ? command_.head_yaw_rate_dps
        : fallback_rate;
    return clamp(requested_rate, -config_.max_head_yaw_rate_dps, config_.max_head_yaw_rate_dps);
}

NeckServoStatus NeckServoController::update(
    float chassis_yaw_rate_rad_s,
    std::uint32_t now_us,
    float dt_s
) {
    if (!config_.enabled || dt_s <= 0.0f) {
        return status();
    }

    chassis_yaw_deg_ = wrapDegrees180(
        chassis_yaw_deg_ + radiansToDegrees(chassis_yaw_rate_rad_s) * dt_s
    );

    if (safety_halted_) {
        head_goal_yaw_deg_ = wrapDegrees180(chassis_yaw_deg_ + hold_angle_deg_);
        target_angle_deg_ = hold_angle_deg_;
        commanded_angle_deg_ = approach(
            commanded_angle_deg_,
            target_angle_deg_,
            config_.max_rate_dps * dt_s
        );
        return status();
    }

    float gesture_angle_deg = 0.0f;
    if (motion_active_) {
        const std::uint32_t elapsed_us = now_us - start_time_us_;
        const std::uint32_t duration_us = command_.duration_ms * 1000U;
        const bool finished = elapsed_us >= duration_us;
        const float u = finished
            ? 1.0f
            : static_cast<float>(elapsed_us) / static_cast<float>(duration_us);

        if (command_.action == RobotAction::TurnTo) {
            const float duration_s = static_cast<float>(command_.duration_ms) * 0.001f;
            const float rate_dps = turnRateDps();
            const float direction = rate_dps >= 0.0f ? 1.0f : -1.0f;
            const float travel_deg = std::min(
                std::fabs(rate_dps) * duration_s * u,
                turn_travel_limit_deg_
            );
            head_goal_yaw_deg_ = wrapDegrees180(
                motion_start_head_goal_yaw_deg_ + direction * travel_deg
            );
        } else if (command_.action == RobotAction::Deny && !finished) {
            const float amplitude = config_.deny_amplitude_deg * clamp(command_.intensity, 0.15f, 1.0f);
            gesture_angle_deg = amplitude * std::sin(2.0f * kPi * config_.deny_cycles * u);
        }

        if (finished) {
            motion_active_ = false;
        }
    }

    const float base_angle_deg = clamp(
        wrapDegrees180(head_goal_yaw_deg_ - chassis_yaw_deg_),
        config_.min_angle_deg,
        config_.max_angle_deg
    );
    target_angle_deg_ = clamp(
        base_angle_deg + gesture_angle_deg,
        config_.min_angle_deg,
        config_.max_angle_deg
    );
    commanded_angle_deg_ = approach(
        commanded_angle_deg_,
        target_angle_deg_,
        config_.max_rate_dps * dt_s
    );
    return status();
}

NeckServoStatus NeckServoController::status() const {
    NeckServoStatus status;
    status.target_angle_deg = config_.enabled ? target_angle_deg_ : 0.0f;
    status.commanded_angle_deg = config_.enabled ? commanded_angle_deg_ : 0.0f;
    status.head_goal_yaw_deg = config_.enabled ? head_goal_yaw_deg_ : 0.0f;
    status.chassis_yaw_deg = config_.enabled ? chassis_yaw_deg_ : 0.0f;
    status.motion_active = config_.enabled && motion_active_;
    status.enabled = config_.enabled;
    return status;
}

}  // namespace aida::body
