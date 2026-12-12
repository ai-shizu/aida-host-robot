#pragma once

#include "control_constants.h"
#include "types.h"

namespace aida::body {

struct DriveConfig {
    DriveLayout layout = DriveLayout::Cross4;
    float wheel_radius_m = constants::kCross4WheelRadiusM;
    float differential_wheel_radius_m = 0.016f;
    float differential_half_track_m = 0.025f;
    float yaw_rate_to_wheel_delta = 0.0f;
    float encoder_speed_deadband_rad_s = 0.05f;
};

class DriveKinematics {
  public:
    explicit DriveKinematics(DriveConfig config = {});

    WheelArray<float> bodyToWheelSpeeds(Vec2 linear_velocity_m_s, float yaw_rate_rad_s) const;
    Vec2 wheelToBodyVelocity(const WheelArray<float>& wheel_speed_rad_s) const;
    std::size_t activeWheelCount() const { return aida::body::activeWheelCount(config_.layout); }
    DriveLayout layout() const { return config_.layout; }

  private:
    DriveConfig config_;
};

}  // namespace aida::body
