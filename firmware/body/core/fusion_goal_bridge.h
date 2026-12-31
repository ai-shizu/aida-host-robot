#pragma once

// Converts the compact head camera/ToF fusion summary into the body action
// that uses RlPolicyController::setGoal.  Kept Arduino-independent so host
// tests can verify the exact conversion without the ESP32 adapter.

#include "aida/protocol.h"

namespace aida::body::fusion {

enum class FusionActionType {
    kNone,
    kSetGoal,
    kEmergencyStop,
};

struct FusionAction {
    FusionActionType type = FusionActionType::kNone;
    float goal_x_m = 0.0F;
    float goal_y_m = 0.0F;
    float goal_yaw_rad = 0.0F;
};

FusionAction action_from_fusion_target(const protocol::FusionTargetPayload& target);

}  // namespace aida::body::fusion
