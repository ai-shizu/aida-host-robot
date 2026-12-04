#pragma once

#include "types.h"

namespace aida::body {

struct AttitudeConfig {
    float complementary_alpha = 0.985f;
    float gravity_m_s2 = 9.81f;
};

class AttitudeEstimator {
  public:
    explicit AttitudeEstimator(AttitudeConfig config = {});

    void reset();
    void update(const ImuSample& sample, float dt_s);

    float rollRad() const { return roll_rad_; }
    float pitchRad() const { return pitch_rad_; }
    float rollRateRadS() const { return roll_rate_rad_s_; }
    float pitchRateRadS() const { return pitch_rate_rad_s_; }
    bool seeded() const { return seeded_; }

    Vec3 linearAcceleration(const ImuSample& sample) const;

  private:
    AttitudeConfig config_;
    float roll_rad_ = 0.0f;
    float pitch_rad_ = 0.0f;
    float roll_rate_rad_s_ = 0.0f;
    float pitch_rate_rad_s_ = 0.0f;
    bool seeded_ = false;
};

}  // namespace aida::body
