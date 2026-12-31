#include "fusion_goal_bridge.h"

#include "types.h"

namespace aida::body::fusion {

FusionAction action_from_fusion_target(const protocol::FusionTargetPayload& target) {
    FusionAction action;
    const bool edge_stop =
        (target.flags & protocol::kFusionFlagTableEdgePresent) != 0 &&
        (target.flags & protocol::kFusionFlagEdgeInGoalDirection) != 0;
    if (edge_stop) {
        action.type = FusionActionType::kEmergencyStop;
        return action;
    }
    if ((target.flags & protocol::kFusionFlagGoalValid) == 0) {
        return action;
    }
    action.type = FusionActionType::kSetGoal;
    action.goal_x_m = static_cast<float>(target.goal_forward_mm) / 1000.0F;
    action.goal_y_m = static_cast<float>(target.goal_left_mm) / 1000.0F;
    action.goal_yaw_rad = degreesToRadians(static_cast<float>(target.goal_yaw_cdeg) / 100.0F);
    return action;
}

}  // namespace aida::body::fusion
