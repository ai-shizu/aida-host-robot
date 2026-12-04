#include "slip_monitor.h"

namespace aida::body {

SlipMonitor::SlipMonitor(SlipConfig config) : config_(config) {}

void SlipMonitor::reset() {
    filtered_encoder_velocity_m_s_ = {};
    filtered_encoder_accel_m_s2_ = {};
    filtered_imu_accel_m_s2_ = {};
    previous_encoder_velocity_m_s_ = {};
    trigger_elapsed_s_ = 0.0f;
    release_elapsed_s_ = 0.0f;
    initialized_ = false;
    traction_limited_ = false;
}

SlipStatus SlipMonitor::update(Vec2 encoder_velocity_m_s, Vec2 imu_linear_accel_m_s2, float dt_s) {
    if (dt_s <= 0.0f) {
        return {};
    }

    const float velocity_alpha = dt_s / (config_.velocity_filter_time_s + dt_s);
    const float acceleration_alpha = dt_s / (config_.acceleration_filter_time_s + dt_s);
    if (!initialized_) {
        filtered_encoder_velocity_m_s_ = encoder_velocity_m_s;
        previous_encoder_velocity_m_s_ = encoder_velocity_m_s;
        filtered_imu_accel_m_s2_ = imu_linear_accel_m_s2;
        initialized_ = true;
    } else {
        filtered_encoder_velocity_m_s_ = filtered_encoder_velocity_m_s_
            + (encoder_velocity_m_s - filtered_encoder_velocity_m_s_) * velocity_alpha;
        filtered_imu_accel_m_s2_ = filtered_imu_accel_m_s2_
            + (imu_linear_accel_m_s2 - filtered_imu_accel_m_s2_) * acceleration_alpha;
    }

    const Vec2 raw_encoder_accel = (filtered_encoder_velocity_m_s_ - previous_encoder_velocity_m_s_) / dt_s;
    previous_encoder_velocity_m_s_ = filtered_encoder_velocity_m_s_;
    filtered_encoder_accel_m_s2_ = filtered_encoder_accel_m_s2_
        + (raw_encoder_accel - filtered_encoder_accel_m_s2_) * acceleration_alpha;

    const Vec2 residual = filtered_encoder_accel_m_s2_ - filtered_imu_accel_m_s2_;
    const float residual_norm = norm(residual);

    if (traction_limited_) {
        if (residual_norm < config_.residual_release_m_s2) {
            release_elapsed_s_ += dt_s;
        } else {
            release_elapsed_s_ = 0.0f;
        }
        if (release_elapsed_s_ >= config_.release_time_s) {
            traction_limited_ = false;
            trigger_elapsed_s_ = 0.0f;
            release_elapsed_s_ = 0.0f;
        }
    } else {
        if (residual_norm > config_.residual_trigger_m_s2) {
            trigger_elapsed_s_ += dt_s;
        } else {
            trigger_elapsed_s_ = 0.0f;
        }
        if (trigger_elapsed_s_ >= config_.trigger_time_s) {
            traction_limited_ = true;
            release_elapsed_s_ = 0.0f;
        }
    }

    const float severity = clamp(residual_norm / config_.severe_residual_m_s2, 0.0f, 1.0f);
    return {
        severity,
        residual_norm,
        traction_limited_,
        traction_limited_ ? config_.traction_torque_scale : 1.0f,
    };
}

}  // namespace aida::body
