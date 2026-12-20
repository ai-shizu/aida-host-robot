#pragma once

#include "control_constants.h"
#include "types.h"

namespace aida::body {

struct PlanarAxisState {
    float position_m = 0.0f;
    float velocity_m_s = 0.0f;
    float tilt_rad = 0.0f;
    float tilt_rate_rad_s = 0.0f;
};

struct PlanarAxisReference {
    float position_m = 0.0f;
    float velocity_m_s = 0.0f;
};

struct PlanarAxisGainScale {
    float position = 1.0f;
    float velocity = 1.0f;
    float tilt = 1.0f;
    float tilt_rate = 1.0f;
};

struct LqrConfig {
    float torque_limit_nm = constants::kTorqueLimitNm;
    float position_gain = constants::kCross4LqrPositionGain;
    float velocity_gain = constants::kCross4LqrVelocityGain;
    float tilt_gain = constants::kCross4LqrTiltGain;
    float tilt_rate_gain = constants::kCross4LqrTiltRateGain;
};

class LqrStabilizer {
  public:
    explicit LqrStabilizer(LqrConfig config = {});

    float axisTorqueNm(
        const PlanarAxisState& state,
        const PlanarAxisReference& reference,
        PlanarAxisGainScale gain_scale = {}
    ) const;

  private:
    LqrConfig config_;
};

}  // namespace aida::body
