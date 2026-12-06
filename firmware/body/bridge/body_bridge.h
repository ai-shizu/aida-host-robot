#pragma once

#include <cstdint>

#include "aida/protocol.h"
#include "motion_primitives.h"
#include "types.h"

namespace aida::body {

struct BodyMotionDistribution {
    bool valid = false;
    MotionCommand body_command;
    bool has_motion_cue = false;
    protocol::MotionCuePayload motion_cue{};
};

BodyMotionDistribution distributeMotionCommand(const MotionCommand& command, std::uint16_t command_id);

}  // namespace aida::body
