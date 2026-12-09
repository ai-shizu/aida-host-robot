#include "drive_kinematics.h"

#include <cmath>

namespace aida::body {

DriveKinematics::DriveKinematics(DriveConfig config) : config_(config) {}

WheelArray<float> DriveKinematics::bodyToWheelSpeeds(Vec2 linear_velocity_m_s, float yaw_rate_rad_s) const {
    if (config_.layout == DriveLayout::Differential2) {
        // Differential wheels drive only the fore/aft direction.  Lateral
        // translation is intentionally not allocated: a diff-drive body must
        // yaw first instead of pretending the fixed wheels can slide sideways.
        const float forward = linear_velocity_m_s.x / config_.differential_wheel_radius_m;
        const float yaw_term = yaw_rate_rad_s * config_.differential_half_track_m / config_.differential_wheel_radius_m;
        return {
            forward - yaw_term,  // left wheel (+y contact)
            forward + yaw_term,  // right wheel (-y contact)
            0.0f,
            0.0f,
        };
    }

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

Vec2 DriveKinematics::wheelToBodyVelocity(const WheelArray<float>& wheel_speed_rad_s) const {
    auto clean = [&](float speed) {
        return std::fabs(speed) < config_.encoder_speed_deadband_rad_s ? 0.0f : speed;
    };
    if (config_.layout == DriveLayout::Differential2) {
        const float forward_mean = 0.5f * (clean(wheel_speed_rad_s[0]) + clean(wheel_speed_rad_s[1]));
        return {
            config_.differential_wheel_radius_m * forward_mean,
            0.0f,
        };
    }
    const float x_mean = 0.5f * (clean(wheel_speed_rad_s[0]) + clean(wheel_speed_rad_s[1]));
    const float y_mean = 0.5f * (clean(wheel_speed_rad_s[2]) + clean(wheel_speed_rad_s[3]));
    return {
        config_.wheel_radius_m * x_mean,
        config_.wheel_radius_m * y_mean,
    };
}

}  // namespace aida::body
