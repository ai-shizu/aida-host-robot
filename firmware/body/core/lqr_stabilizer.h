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

struct LqrConfig {
    float torque_limit_nm = constants::kTorqueLimitNm;
};

class LqrStabilizer {
  public:
    explicit LqrStabilizer(LqrConfig config = {});

    float axisTorqueNm(const PlanarAxisState& state, const PlanarAxisReference& reference) const;

  private:
    LqrConfig config_;
};

}  // namespace aida::body
