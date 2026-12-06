#pragma once

#include <cstdint>

#include "types.h"

namespace aida::body {

constexpr std::uint32_t kMaxMotionPrimitiveDurationMs = 5000;

inline bool validMotionPrimitiveDuration(std::uint32_t duration_ms) {
    return duration_ms > 0 && duration_ms <= kMaxMotionPrimitiveDurationMs;
}

bool motionPrimitiveReturnsToOrigin(RobotAction action);

struct PrimitiveOutput {
    Vec2 normalized_velocity;
    float yaw_rate_dps = 0.0f;
    bool active = false;
    bool finished = false;
};

class MotionPrimitiveSequencer {
  public:
    bool start(const MotionCommand& command, std::uint32_t now_us);
    void stop();
    PrimitiveOutput sample(std::uint32_t now_us);
    bool active() const { return active_; }
    RobotAction activeAction() const { return command_.action; }

  private:
    MotionCommand command_;
    std::uint32_t start_time_us_ = 0;
    bool active_ = false;
};

}  // namespace aida::body
