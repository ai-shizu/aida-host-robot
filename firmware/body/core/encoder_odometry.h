#pragma once

#include <cstdint>

#include "types.h"

namespace aida::body {

struct EncoderOdometryConfig {
    float counts_per_output_revolution = 1400.0f;
    float velocity_filter_time_s = 0.06f;
    WheelArray<float> direction_sign{1.0f, 1.0f, 1.0f, 1.0f};
};

class EncoderOdometry {
  public:
    explicit EncoderOdometry(EncoderOdometryConfig config = {});

    void reset();
    bool update(const WheelArray<std::int64_t>& counts, float dt_s, WheelArray<float>& out_speed_rad_s);

  private:
    EncoderOdometryConfig config_;
    WheelArray<std::int64_t> previous_counts_{};
    WheelArray<float> filtered_speed_rad_s_{};
    bool speed_initialized_ = false;
    bool initialized_ = false;
};

}  // namespace aida::body
