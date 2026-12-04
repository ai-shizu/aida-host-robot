#pragma once

#include "types.h"

namespace aida::body {

struct SlipConfig {
    float velocity_filter_time_s = 0.06f;
    float acceleration_filter_time_s = 0.10f;
    float residual_trigger_m_s2 = 0.45f;
    float residual_release_m_s2 = 0.25f;
    float severe_residual_m_s2 = 1.0f;
    float trigger_time_s = 0.08f;
    float release_time_s = 0.25f;
    float traction_torque_scale = 0.45f;
};

struct SlipStatus {
    float severity = 0.0f;
    float residual_m_s2 = 0.0f;
    bool traction_limited = false;
    float torque_scale = 1.0f;
};

class SlipMonitor {
  public:
    explicit SlipMonitor(SlipConfig config = {});

    void reset();
    SlipStatus update(Vec2 encoder_velocity_m_s, Vec2 imu_linear_accel_m_s2, float dt_s);

  private:
    SlipConfig config_;
    Vec2 filtered_encoder_velocity_m_s_;
    Vec2 filtered_encoder_accel_m_s2_;
    Vec2 filtered_imu_accel_m_s2_;
    Vec2 previous_encoder_velocity_m_s_;
    float trigger_elapsed_s_ = 0.0f;
    float release_elapsed_s_ = 0.0f;
    bool initialized_ = false;
    bool traction_limited_ = false;
};

}  // namespace aida::body
