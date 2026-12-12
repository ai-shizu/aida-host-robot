#pragma once

#include <cstdint>

#include "types.h"

namespace aida::body {

struct NeckServoConfig {
    bool enabled = false;
    float min_angle_deg = -60.0f;
    float max_angle_deg = 60.0f;
    float max_rate_dps = 286.0f;
    float max_head_yaw_rate_dps = 180.0f;
    float deny_amplitude_deg = 20.0f;
    float deny_cycles = 2.0f;
};

class NeckServoController {
  public:
    explicit NeckServoController(NeckServoConfig config = {});

    void reset();
    void startMotion(const MotionCommand& command, std::uint32_t now_us);
    void stopMotion();
    void setSafetyHalt(bool halted);
    void setAngleCommand(float angle_deg);
    NeckServoStatus update(float chassis_yaw_rate_rad_s, std::uint32_t now_us, float dt_s);
    NeckServoStatus status() const;

  private:
    float turnRateDps() const;

    NeckServoConfig config_;
    MotionCommand command_;
    std::uint32_t start_time_us_ = 0;
    float motion_start_head_goal_yaw_deg_ = 0.0f;
    float turn_travel_limit_deg_ = 0.0f;
    float head_goal_yaw_deg_ = 0.0f;
    float chassis_yaw_deg_ = 0.0f;
    float target_angle_deg_ = 0.0f;
    float commanded_angle_deg_ = 0.0f;
    float hold_angle_deg_ = 0.0f;
    bool motion_active_ = false;
    bool safety_halted_ = false;
};

}  // namespace aida::body
