#pragma once

#include "types.h"

namespace aida::body {

struct TofSafetyConfig {
    std::uint16_t edge_trigger_mm = 140;
    std::uint16_t clear_mm = 100;
    float min_braking_time_s = 0.25f;
    float clear_hold_time_s = 0.40f;
    bool invalid_triggers_edge = true;
    // false = ToF-less build (2027-01-18 demo). ToF safety then always reports
    // Clear and the body controller applies the no-ToF software guard instead.
    bool enabled = true;
};

class TofSafety {
  public:
    explicit TofSafety(TofSafetyConfig config = {});

    void reset();
    TofSafetyStatus update(const TofArray<TofSample>& samples, float dt_s);

  private:
    bool edgeTriggered(const TofArray<TofSample>& samples) const;
    bool tableClear(const TofArray<TofSample>& samples) const;

    TofSafetyConfig config_;
    TofSafetyState state_ = TofSafetyState::Clear;
    float braking_elapsed_s_ = 0.0f;
    float clear_elapsed_s_ = 0.0f;
};

}  // namespace aida::body
