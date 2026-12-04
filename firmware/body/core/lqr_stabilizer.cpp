#include "lqr_stabilizer.h"

namespace aida::body {

LqrStabilizer::LqrStabilizer(LqrConfig config) : config_(config) {}

float LqrStabilizer::axisTorqueNm(const PlanarAxisState& state, const PlanarAxisReference& reference) const {
    const float position_error = state.position_m - reference.position_m;
    const float velocity_error = state.velocity_m_s - reference.velocity_m_s;
    const float torque = -(
        constants::kLqrPositionGain * position_error
        + constants::kLqrVelocityGain * velocity_error
        + constants::kLqrTiltGain * state.tilt_rad
        + constants::kLqrTiltRateGain * state.tilt_rate_rad_s
    );
    return clamp(torque, -config_.torque_limit_nm, config_.torque_limit_nm);
}

}  // namespace aida::body
