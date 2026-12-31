// Host tests for conversion of head camera/ToF fusion summaries into body
// RlPolicyController goal updates and table-edge stops.

#include <cmath>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>

#include "fusion_goal_bridge.h"
#include "rl_policy_bridge.h"

namespace {

using aida::body::fusion::FusionAction;
using aida::body::fusion::FusionActionType;
using aida::body::fusion::action_from_fusion_target;
using aida::body::rl::RlPolicyController;
using aida::protocol::FusionTargetPayload;

int g_checks = 0;

void expect(bool condition, const std::string& message) {
    ++g_checks;
    if (!condition) {
        throw std::runtime_error(message);
    }
}

bool near(float a, float b, float tolerance) {
    return std::fabs(a - b) <= tolerance;
}

FusionTargetPayload goal_payload() {
    FusionTargetPayload target;
    target.frame_id = 9;
    target.flags = aida::protocol::kFusionFlagGoalValid | aida::protocol::kFusionFlagRangeValid;
    target.goal_forward_mm = 501;
    target.goal_left_mm = -123;
    target.goal_yaw_cdeg = 1201;
    return target;
}

void test_goal_conversion_units() {
    const FusionAction action = action_from_fusion_target(goal_payload());
    expect(action.type == FusionActionType::kSetGoal, "valid fusion target becomes setGoal action");
    expect(near(action.goal_x_m, 0.501F, 1e-4F), "goal forward mm to m");
    expect(near(action.goal_y_m, -0.123F, 1e-4F), "goal left mm to m");
    expect(near(action.goal_yaw_rad, 0.209591F, 1e-4F), "goal yaw centideg to rad");
}

void test_edge_in_goal_direction_overrides_goal() {
    FusionTargetPayload target = goal_payload();
    target.flags |= aida::protocol::kFusionFlagTableEdgePresent |
                    aida::protocol::kFusionFlagEdgeInGoalDirection;
    const FusionAction action = action_from_fusion_target(target);
    expect(action.type == FusionActionType::kEmergencyStop, "edge in driving direction requests stop");
}

void test_edge_outside_goal_direction_does_not_override_goal() {
    FusionTargetPayload target = goal_payload();
    target.flags |= aida::protocol::kFusionFlagTableEdgePresent;
    const FusionAction action = action_from_fusion_target(target);
    expect(action.type == FusionActionType::kSetGoal, "edge outside driving direction does not block goal");
}

void test_invalid_goal_produces_no_action() {
    FusionTargetPayload target = goal_payload();
    target.flags = 0;
    const FusionAction action = action_from_fusion_target(target);
    expect(action.type == FusionActionType::kNone, "invalid fusion goal ignored");
}

void test_action_feeds_rl_policy_controller_set_goal() {
    RlPolicyController controller;
    expect(!controller.goalValid(), "controller starts without a goal");
    const FusionAction action = action_from_fusion_target(goal_payload());
    expect(action.type == FusionActionType::kSetGoal, "test fixture action is a goal");
    expect(controller.setGoal(action.goal_x_m, action.goal_y_m, action.goal_yaw_rad, 1000),
           "RlPolicyController::setGoal accepts converted fusion action");
    expect(controller.goalValid(), "controller records fusion goal");
}

struct TestCase {
    const char* name;
    void (*fn)();
};

}  // namespace

int main() {
    const TestCase tests[] = {
        {"goal conversion units", test_goal_conversion_units},
        {"edge in goal direction overrides goal", test_edge_in_goal_direction_overrides_goal},
        {"edge outside goal direction does not override goal", test_edge_outside_goal_direction_does_not_override_goal},
        {"invalid goal produces no action", test_invalid_goal_produces_no_action},
        {"action feeds RlPolicyController setGoal", test_action_feeds_rl_policy_controller_set_goal},
    };
    int failures = 0;
    for (const auto& test : tests) {
        try {
            test.fn();
            std::cout << "PASS: " << test.name << '\n';
        } catch (const std::exception& error) {
            ++failures;
            std::cout << "FAIL: " << test.name << ": " << error.what() << '\n';
        }
    }
    const std::size_t count = sizeof(tests) / sizeof(tests[0]);
    std::cout << (count - static_cast<std::size_t>(failures)) << '/' << count
              << " fusion goal bridge tests passed (" << g_checks << " checks)\n";
    return failures == 0 ? 0 : 1;
}
