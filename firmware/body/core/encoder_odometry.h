#pragma once

#include <cstdint>

#include "types.h"

namespace aida::body {

struct EncoderOdometryConfig {
    float counts_per_output_revolution = 1400.0f;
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
    bool initialized_ = false;
};

}  // namespace aida::body
