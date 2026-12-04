#include "encoder_odometry.h"

namespace aida::body {

EncoderOdometry::EncoderOdometry(EncoderOdometryConfig config) : config_(config) {}

void EncoderOdometry::reset() {
    previous_counts_ = {};
    initialized_ = false;
}

bool EncoderOdometry::update(
    const WheelArray<std::int64_t>& counts,
    float dt_s,
    WheelArray<float>& out_speed_rad_s
) {
    if (!initialized_ || dt_s <= 0.0f) {
        previous_counts_ = counts;
        initialized_ = true;
        out_speed_rad_s.fill(0.0f);
        return false;
    }

    for (std::size_t index = 0; index < kWheelCount; ++index) {
        const std::int64_t delta_counts = counts[index] - previous_counts_[index];
        const float revolutions = static_cast<float>(delta_counts) / config_.counts_per_output_revolution;
        out_speed_rad_s[index] = config_.direction_sign[index] * revolutions * 2.0f * kPi / dt_s;
    }
    previous_counts_ = counts;
    return true;
}

}  // namespace aida::body
