#include "cross_drive_kinematics.h"

#include <cmath>

namespace aida::body {

CrossDriveKinematics::CrossDriveKinematics(CrossDriveConfig config) : config_(config) {}

WheelArray<float> CrossDriveKinematics::bodyToWheelSpeeds(Vec2 linear_velocity_m_s, float yaw_rate_rad_s) const {
    const float x_term = linear_velocity_m_s.x / config_.wheel_radius_m;
    const float y_term = linear_velocity_m_s.y / config_.wheel_radius_m;
    const float yaw_term = yaw_rate_rad_s * config_.yaw_rate_to_wheel_delta;
    return {
        x_term + yaw_term,
        x_term - yaw_term,
        y_term + yaw_term,
        y_term - yaw_term,
    };
}

Vec2 CrossDriveKinematics::wheelToBodyVelocity(const WheelArray<float>& wheel_speed_rad_s) const {
    auto clean = [&](float speed) {
        return std::fabs(speed) < config_.encoder_speed_deadband_rad_s ? 0.0f : speed;
    };
    const float x_mean = 0.5f * (clean(wheel_speed_rad_s[0]) + clean(wheel_speed_rad_s[1]));
    const float y_mean = 0.5f * (clean(wheel_speed_rad_s[2]) + clean(wheel_speed_rad_s[3]));
    return {
        config_.wheel_radius_m * x_mean,
        config_.wheel_radius_m * y_mean,
    };
}

}  // namespace aida::body
