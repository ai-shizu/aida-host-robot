#include "encoder_odometry.h"

namespace aida::body {

EncoderOdometry::EncoderOdometry(EncoderOdometryConfig config) : config_(config) {}

void EncoderOdometry::reset() {
    previous_counts_ = {};
    filtered_speed_rad_s_ = {};
    initialized_ = false;
    speed_initialized_ = false;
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

    const float alpha = dt_s / (config_.velocity_filter_time_s + dt_s);
    for (std::size_t index = 0; index < kWheelCount; ++index) {
        const std::int64_t delta_counts = counts[index] - previous_counts_[index];
        const float revolutions = static_cast<float>(delta_counts) / config_.counts_per_output_revolution;
        const float raw_speed = config_.direction_sign[index] * revolutions * 2.0f * kPi / dt_s;
        if (!speed_initialized_) {
            filtered_speed_rad_s_[index] = raw_speed;
        } else {
            filtered_speed_rad_s_[index] += (raw_speed - filtered_speed_rad_s_[index]) * alpha;
        }
        out_speed_rad_s[index] = filtered_speed_rad_s_[index];
    }
    speed_initialized_ = true;
    previous_counts_ = counts;
    return true;
}

}  // namespace aida::body
