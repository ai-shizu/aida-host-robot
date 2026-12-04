#pragma once

#include "control_constants.h"
#include "types.h"

namespace aida::body {

struct CrossDriveConfig {
    float wheel_radius_m = constants::kWheelRadiusM;
    float yaw_rate_to_wheel_delta = 0.0f;
    float encoder_speed_deadband_rad_s = 0.05f;
};

class CrossDriveKinematics {
  public:
    explicit CrossDriveKinematics(CrossDriveConfig config = {});

    WheelArray<float> bodyToWheelSpeeds(Vec2 linear_velocity_m_s, float yaw_rate_rad_s) const;
    Vec2 wheelToBodyVelocity(const WheelArray<float>& wheel_speed_rad_s) const;

  private:
    CrossDriveConfig config_;
};

}  // namespace aida::body
