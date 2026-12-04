#include "lqr_stabilizer.h"

namespace aida::body {

LqrStabilizer::LqrStabilizer(LqrConfig config) : config_(config) {}

float LqrStabilizer::axisTorqueNm(
    const PlanarAxisState& state,
    const PlanarAxisReference& reference,
    PlanarAxisGainScale gain_scale
) const {
    const float position_error = state.position_m - reference.position_m;
    const float velocity_error = state.velocity_m_s - reference.velocity_m_s;
    const float torque = -(
        constants::kLqrPositionGain * gain_scale.position * position_error
        + constants::kLqrVelocityGain * gain_scale.velocity * velocity_error
        + constants::kLqrTiltGain * gain_scale.tilt * state.tilt_rad
        + constants::kLqrTiltRateGain * gain_scale.tilt_rate * state.tilt_rate_rad_s
    );
    return clamp(torque, -config_.torque_limit_nm, config_.torque_limit_nm);
}

}  // namespace aida::body
