#include "attitude_estimator.h"

#include <cmath>

namespace aida::body {

AttitudeEstimator::AttitudeEstimator(AttitudeConfig config) : config_(config) {}

void AttitudeEstimator::reset() {
    roll_rad_ = 0.0f;
    pitch_rad_ = 0.0f;
    roll_rate_rad_s_ = 0.0f;
    pitch_rate_rad_s_ = 0.0f;
    seeded_ = false;
}

void AttitudeEstimator::update(const ImuSample& sample, float dt_s) {
    if (!sample.valid || dt_s <= 0.0f) {
        return;
    }

    const float accel_roll = std::atan2(sample.accel_m_s2.y, sample.accel_m_s2.z);
    const float accel_pitch = std::atan2(
        -sample.accel_m_s2.x,
        std::sqrt(sample.accel_m_s2.y * sample.accel_m_s2.y + sample.accel_m_s2.z * sample.accel_m_s2.z)
    );

    if (!seeded_) {
        roll_rad_ = accel_roll;
        pitch_rad_ = accel_pitch;
        seeded_ = true;
    } else {
        const float alpha = clamp(config_.complementary_alpha, 0.0f, 0.999f);
        roll_rad_ = alpha * (roll_rad_ + sample.gyro_rad_s.x * dt_s) + (1.0f - alpha) * accel_roll;
        pitch_rad_ = alpha * (pitch_rad_ + sample.gyro_rad_s.y * dt_s) + (1.0f - alpha) * accel_pitch;
    }

    roll_rate_rad_s_ = sample.gyro_rad_s.x;
    pitch_rate_rad_s_ = sample.gyro_rad_s.y;
}

Vec3 AttitudeEstimator::linearAcceleration(const ImuSample& sample) const {
    const float cr = std::cos(roll_rad_);
    const float sr = std::sin(roll_rad_);
    const float cp = std::cos(pitch_rad_);
    const float sp = std::sin(pitch_rad_);

    const float ax = sample.accel_m_s2.x;
    const float ay = sample.accel_m_s2.y;
    const float az = sample.accel_m_s2.z;

    return {
        cp * ax + sp * sr * ay + sp * cr * az,
        cr * ay - sr * az,
        -sp * ax + cp * sr * ay + cp * cr * az - config_.gravity_m_s2,
    };
}

}  // namespace aida::body
