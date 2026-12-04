#pragma once

#include "types.h"

namespace aida::body {

struct WheelPidConfig {
    float kp = 0.040f;
    float ki = 0.28f;
    float kd = 0.0f;
    float feedforward_duty_per_rad_s = 0.035f;
    float max_duty = 0.75f;
    float integral_limit = 1.5f;
    float target_slew_rad_s2 = 14.0f;
};

class WheelVelocityController {
  public:
    WheelVelocityController();
    explicit WheelVelocityController(WheelPidConfig config);

    void reset();
    float update(float target_speed_rad_s, float measured_speed_rad_s, float dt_s);
    float slewedTargetRadS() const { return slewed_target_rad_s_; }

  private:
    WheelPidConfig config_;
    float slewed_target_rad_s_ = 0.0f;
    float integral_ = 0.0f;
    float previous_error_ = 0.0f;
    bool initialized_ = false;
};

}  // namespace aida::body
