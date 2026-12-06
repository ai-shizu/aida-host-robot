#include "body_bridge.h"

#include <cmath>

namespace aida::body {
namespace {

bool motionCueForAction(RobotAction action, protocol::MotionCue* cue) {
    switch (action) {
        case RobotAction::Nod:
            *cue = protocol::MotionCue::kNod;
            return true;
        case RobotAction::Deny:
            *cue = protocol::MotionCue::kDeny;
            return true;
        case RobotAction::Joy:
            *cue = protocol::MotionCue::kJoy;
            return true;
        case RobotAction::Prompt:
            *cue = protocol::MotionCue::kPrompt;
            return true;
        case RobotAction::Retreat:
            *cue = protocol::MotionCue::kRetreat;
            return true;
        case RobotAction::Hold:
        case RobotAction::Approach:
        case RobotAction::TurnTo:
            return false;
    }
    return false;
}

}  // namespace

BodyMotionDistribution distributeMotionCommand(const MotionCommand& command, std::uint16_t command_id) {
    BodyMotionDistribution distribution;
    distribution.body_command = command;
    distribution.body_command.intensity = clamp(command.intensity, 0.0f, 1.0f);
    if (!validMotionPrimitiveDuration(command.duration_ms)) {
        return distribution;
    }
    distribution.valid = true;

    protocol::MotionCue cue;
    if (!motionCueForAction(command.action, &cue)) {
        return distribution;
    }
    distribution.has_motion_cue = true;
    distribution.motion_cue.command_id = command_id;
    distribution.motion_cue.cue = cue;
    distribution.motion_cue.intensity_percent = static_cast<std::uint8_t>(
        std::lround(distribution.body_command.intensity * 100.0f)
    );
    distribution.motion_cue.duration_ms = static_cast<std::uint16_t>(command.duration_ms);
    return distribution;
}

}  // namespace aida::body
