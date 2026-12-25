#include <cmath>
#include <cstdint>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>

#include "rl_policy_bridge.h"

namespace {

using namespace aida::body;
using namespace aida::body::rl;

void expect(bool condition, const std::string& message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

void expect_near(float actual, float expected, float tolerance, const std::string& message) {
    if (std::fabs(actual - expected) > tolerance) {
        throw std::runtime_error(
            message + ": expected " + std::to_string(expected) + ", got " + std::to_string(actual)
        );
    }
}

RlObservationInput nominalInput() {
    RlObservationInput input;
    input.goal_x_m = 2.0f;
    input.goal_y_m = 4.0f;
    input.shell_x_m = 1.0f;
    input.shell_y_m = 2.0f;
    input.robot_yaw_rad = kPi / 2.0f;
    input.goal_yaw_rad = kPi;
    input.shell_vel_world_x_m_s = 0.11f;
    input.shell_vel_world_y_m_s = -0.12f;
    input.chassis_yaw_rate_rad_s = 0.31f;
    input.chassis_z_world_x = 0.0f;
    input.chassis_z_world_y = 0.6f;
    input.chassis_z_world_z = 0.8f;
    input.head_mast_offset_world_x_m = 0.004f;
    input.head_mast_offset_world_y_m = -0.005f;
    input.head_yaw_cmd_rad = 1.2f;
    input.head_yaw_rad = 0.4f;
    input.head_yaw_rate_rad_s = -0.7f;
    input.wheel_left_rad_s = 3.0f;
    input.wheel_right_rad_s = -2.0f;
    input.mast_yaw_joint_pos_rad = 0.21f;
    input.mast_yaw_joint_vel_rad_s = -0.22f;
    input.prev_action[0] = 0.1f;
    input.prev_action[1] = -0.2f;
    input.prev_action[2] = 0.3f;
    input.magnet_normal_force_n = 1.1f;
    input.magnet_gap_m = 0.018f;
    input.smoothed_yaw_action = 0.4f;
    input.target_cruise_speed_m_s = 0.18f;
    return input;
}

void test_observation_slot_order_hand_computed() {
    float obs[kObsDim] = {};
    RlObservationFlags flags;
    buildRlObservation(nominalInput(), obs, &flags);
    expect(!flags.nonfinite_input, "nominal input is finite");
    expect(!flags.nonfinite_output, "nominal output is finite");

    expect_near(obs[0], 2.0f, 2e-6f, "slot 0 body x uses yaw rotation");
    expect_near(obs[1], -1.0f, 2e-6f, "slot 1 body y uses yaw rotation");
    expect_near(obs[2], 1.0f, 2e-6f, "slot 2 sin heading error");
    expect_near(obs[3], 0.0f, 2e-6f, "slot 3 cos heading error");
    expect_near(obs[4], std::sqrt(5.0f), 1e-6f, "slot 4 distance");
    expect_near(obs[5], 0.11f, 1e-7f, "slot 5 shell world vx");
    expect_near(obs[6], -0.12f, 1e-7f, "slot 6 shell world vy");
    expect_near(obs[7], 0.31f, 1e-7f, "slot 7 chassis yaw rate");
    expect_near(obs[8], std::atan2(0.6f, 0.8f), 1e-6f, "slot 8 roll");
    expect_near(obs[9], 0.0f, 1e-7f, "slot 9 pitch");
    expect_near(obs[10], 0.004f, 1e-7f, "slot 10 offset x");
    expect_near(obs[11], -0.005f, 1e-7f, "slot 11 offset y");
    expect_near(obs[12], std::sin(0.8f), 1e-6f, "slot 12 sin head yaw error");
    expect_near(obs[13], std::cos(0.8f), 1e-6f, "slot 13 cos head yaw error");
    expect_near(obs[14], -0.7f, 1e-7f, "slot 14 head yaw rate");
    expect_near(obs[15], 3.0f, 1e-7f, "slot 15 left wheel");
    expect_near(obs[16], -2.0f, 1e-7f, "slot 16 right wheel");
    expect_near(obs[17], 0.21f, 1e-7f, "slot 17 mast position");
    expect_near(obs[18], -0.22f, 1e-7f, "slot 18 mast velocity");
    expect_near(obs[19], 0.1f, 1e-7f, "slot 19 previous action 0");
    expect_near(obs[20], -0.2f, 1e-7f, "slot 20 previous action 1");
    expect_near(obs[21], 0.3f, 1e-7f, "slot 21 previous action 2");
    expect_near(obs[22], 1.1f, 1e-7f, "slot 22 magnet force");
    expect_near(obs[23], 0.018f, 1e-7f, "slot 23 magnet gap");
    expect_near(obs[24], 0.4f, 1e-7f, "slot 24 smoothed yaw action");
    expect_near(obs[25], 0.18f, 1e-7f, "slot 25 cruise speed");
}

void test_wrapped_heading_angles() {
    RlObservationInput input = nominalInput();
    input.robot_yaw_rad = kPi - 0.1f;
    input.goal_yaw_rad = -kPi + 0.1f;
    input.head_yaw_rad = kPi - 0.2f;
    input.head_yaw_cmd_rad = -kPi + 0.1f;
    float obs[kObsDim] = {};
    buildRlObservation(input, obs);
    expect_near(obs[2], std::sin(0.2f), 2e-6f, "heading error wraps across pi");
    expect_near(obs[3], std::cos(0.2f), 2e-6f, "heading cosine wraps across pi");
    expect_near(obs[12], std::sin(0.3f), 2e-6f, "head yaw error wraps across pi");
    expect_near(obs[13], std::cos(0.3f), 2e-6f, "head yaw cosine wraps across pi");
}

void test_observation_sanitizes_and_reports_nonfinite() {
    RlObservationInput input = nominalInput();
    input.goal_x_m = std::numeric_limits<float>::quiet_NaN();
    input.wheel_left_rad_s = std::numeric_limits<float>::infinity();
    input.magnet_gap_m = -std::numeric_limits<float>::infinity();
    float obs[kObsDim] = {};
    RlObservationFlags flags;
    buildRlObservation(input, obs, &flags);
    expect(flags.nonfinite_input, "nonfinite input is reported");
    expect(flags.nonfinite_output, "nonfinite derived output is reported");
    for (float value : obs) {
        expect(std::isfinite(value), "sanitized observation is finite");
    }
    expect_near(obs[0], 0.0f, 1e-7f, "NaN maps to zero");
    expect_near(obs[15], 10.0f, 1e-7f, "positive infinity maps to ten");
    expect_near(obs[23], -10.0f, 1e-7f, "negative infinity maps to minus ten");
}

void test_action_decoder_rate_limits_clamps_and_lags() {
    RlActionDecoderConfig config;
    config.servo_lag_time_constant_s = 0.01f;
    RlActionDecoderState state;
    const float raw[3] = {2.0f, -2.0f, 1.0f};
    RlDecodedAction first = decodeRlAction(raw, 0.01f, config, state);
    expect(!first.nonfinite_action, "finite raw action accepted");
    expect_near(first.raw_action[0], 1.0f, 1e-7f, "raw positive action clipped");
    expect_near(first.raw_action[1], -1.0f, 1e-7f, "raw negative action clipped");
    expect_near(first.smoothed_action[0], 0.012f, 1e-6f, "wheel acceleration uses normalized training limit");
    expect_near(first.wheel_left_target_rad_s, 0.3f, 1e-5f, "left wheel target after first rate-limited step");
    expect_near(first.wheel_right_target_rad_s, -0.3f, 1e-5f, "right wheel target after first rate-limited step");
    expect_near(first.smoothed_action[2], 0.5f, 1e-6f, "servo lag alpha matches first-order training form");
    expect_near(first.yaw_servo_target_rad, config.servo_max_rate_rad_s * 0.01f, 1e-5f, "servo rate clamp is active");

    RlDecodedAction output;
    for (int step = 0; step < 200; ++step) {
        output = decodeRlAction(raw, 0.01f, config, state);
    }
    expect_near(output.wheel_left_target_rad_s, 25.0f, 1e-5f, "left wheel clamps at motor maximum");
    expect_near(output.wheel_right_target_rad_s, -25.0f, 1e-5f, "right wheel clamps at motor maximum");
    expect_near(output.yaw_servo_target_rad, kPi / 3.0f, 2e-3f, "servo angle clamps at plus sixty degrees");
}

void test_action_decoder_rejects_nonfinite_without_state_mutation() {
    RlActionDecoderConfig config;
    RlActionDecoderState state;
    state.smoothed_action[0] = 0.2f;
    state.servo_angle_rad = 0.1f;
    const float raw[3] = {std::numeric_limits<float>::quiet_NaN(), 0.0f, 0.0f};
    const RlDecodedAction output = decodeRlAction(raw, 0.01f, config, state);
    expect(output.nonfinite_action, "NaN action is reported");
    expect_near(state.smoothed_action[0], 0.2f, 1e-7f, "NaN action does not mutate smoothed wheel state");
    expect_near(state.servo_angle_rad, 0.1f, 1e-7f, "NaN action does not mutate servo state");
}

bool enableController(RlPolicyController& controller, std::uint32_t now_ms = 1000) {
    expect(controller.setGoal(0.2f, 0.1f, 0.3f, now_ms), "goal accepted");
    expect(controller.setTargetCruiseSpeed(0.18f, now_ms), "cruise speed accepted");
    return controller.requestEnable(now_ms, kRlInputAll, 0.0f);
}

void test_default_manual_and_explicit_opt_in() {
    RlPolicyController controller;
    const RlPolicyOutput manual = controller.update(nominalInput(), kRlInputAll, 900, 1000, 0.01f);
    expect(controller.mode() == RlControlMode::Manual, "controller boots in manual mode");
    expect(!manual.override_outputs, "manual mode does not override outputs");
    expect(!manual.active, "manual mode is inactive");

    expect(enableController(controller), "explicit opt-in succeeds with all inputs");
    const RlPolicyOutput output = controller.update(nominalInput(), kRlInputAll, 1000, 1010, 0.01f);
    expect(output.override_outputs, "RL mode owns outputs");
    expect(output.active, "RL mode is active when healthy");
    expect_near(output.wheel_left_target_rad_s, 0.0f, 1e-7f, "placeholder left action is zero");
    expect_near(output.wheel_right_target_rad_s, 0.0f, 1e-7f, "placeholder right action is zero");
    expect_near(output.yaw_servo_target_rad, 0.0f, 1e-7f, "placeholder servo action is zero");
    expect_near(output.raw_action[0], 0.0f, 1e-7f, "placeholder policy raw action zero");
}

void test_cross4_refusal_and_missing_inputs() {
    RlPolicyConfig cross_config;
    cross_config.drive_layout = DriveLayout::Cross4;
    RlPolicyController cross(cross_config);
    cross.setGoal(0.2f, 0.0f, 0.0f, 1000);
    expect(!cross.requestEnable(1000, kRlInputAll), "Cross4 refuses RL");
    expect(cross.mode() == RlControlMode::Manual, "Cross4 refusal stays manual");
    expect(cross.refusalReason() == RlStopReason::Cross4Layout, "Cross4 refusal reason is reported");

    RlPolicyController controller;
    controller.setGoal(0.2f, 0.0f, 0.0f, 1000);
    expect(!controller.requestEnable(1000, kRlInputAll & ~kRlInputMagnetForceGap), "missing magnet input refuses RL");
    expect(controller.refusalReason() == RlStopReason::MissingInputs, "missing input refusal reason is reported");

    expect(enableController(controller), "controller can later be enabled with complete inputs");
    const RlPolicyOutput output = controller.update(
        nominalInput(), kRlInputAll & ~kRlInputMastYawJoint, 1000, 1010, 0.01f
    );
    expect(!output.active, "runtime missing input stops RL");
    expect(output.safe_stop_latched, "runtime missing input latches safe stop");
    expect(output.stop_reason == RlStopReason::MissingInputs, "runtime missing input reason is reported");
    expect_near(output.wheel_left_target_rad_s, 0.0f, 1e-7f, "safe stop left wheel target is zero");
}

void test_watchdogs_and_invalid_cruise_speed_safe_stop() {
    RlPolicyController command_timeout;
    expect(enableController(command_timeout), "command timeout controller enabled");
    RlPolicyOutput output = command_timeout.update(nominalInput(), kRlInputAll, 2999, 2999, 0.01f);
    expect(output.active, "controller is active before command timeout");
    output = command_timeout.update(nominalInput(), kRlInputAll, 3000, 3000, 0.01f);
    expect(!output.active && output.safe_stop_latched, "command timeout safe-stops");
    expect(output.stop_reason == RlStopReason::CommandTimeout, "command timeout reason");

    RlPolicyController sensor_timeout;
    expect(enableController(sensor_timeout), "sensor timeout controller enabled");
    output = sensor_timeout.update(nominalInput(), kRlInputAll, 900, 1001, 0.01f);
    expect(!output.active && output.safe_stop_latched, "stale sensor safe-stops");
    expect(output.stop_reason == RlStopReason::SensorTimeout, "sensor timeout reason");

    RlPolicyController wrapped_clock;
    expect(enableController(wrapped_clock, 0xfffffff0U), "wrapped clock controller enabled");
    output = wrapped_clock.update(nominalInput(), kRlInputAll, 0xfffffff0U, 0x0000000fU, 0.01f);
    expect(output.active, "sensor freshness survives millisecond clock wrap");

    RlPolicyController invalid_speed;
    expect(!invalid_speed.setTargetCruiseSpeed(0.10f, 1000), "too-slow cruise speed is rejected");
    expect(enableController(invalid_speed), "default cruise speed remains valid after rejection");
    expect(!invalid_speed.setTargetCruiseSpeed(0.21f, 1010), "too-fast cruise speed is rejected while active");
    output = invalid_speed.update(nominalInput(), kRlInputAll, 1010, 1010, 0.01f);
    expect(!output.active && output.safe_stop_latched, "invalid speed command while active safe-stops");
    expect(output.stop_reason == RlStopReason::InvalidCruiseSpeed, "invalid speed reason");
}

void test_nan_estop_manual_fallback_and_reenable() {
    RlPolicyController nan_controller;
    expect(enableController(nan_controller), "NaN controller enabled");
    RlObservationInput input = nominalInput();
    input.shell_vel_world_x_m_s = std::numeric_limits<float>::quiet_NaN();
    RlPolicyOutput output = nan_controller.update(input, kRlInputAll, 1000, 1001, 0.01f);
    expect(!output.active && output.safe_stop_latched, "NaN observation safe-stops");
    expect(output.stop_reason == RlStopReason::NonfiniteObservation, "NaN observation reason");
    expect_near(output.wheel_left_target_rad_s, 0.0f, 1e-7f, "NaN safe stop zeroes left wheel");
    expect_near(output.wheel_right_target_rad_s, 0.0f, 1e-7f, "NaN safe stop zeroes right wheel");

    RlPolicyController manual;
    expect(enableController(manual), "manual fallback controller enabled");
    manual.notifyManualCommand();
    expect(manual.mode() == RlControlMode::Manual, "manual command returns controller to manual");
    output = manual.update(nominalInput(), kRlInputAll, 1000, 1001, 0.01f);
    expect(!output.override_outputs, "manual fallback releases output override");

    RlPolicyController estop;
    expect(enableController(estop), "estop controller enabled");
    estop.emergencyStop();
    expect(estop.mode() == RlControlMode::Manual, "estop returns controller to manual");
    expect(estop.stopReason() == RlStopReason::EmergencyStop, "estop reason is retained");

    RlPolicyController reenable;
    expect(enableController(reenable), "re-enable controller initially enabled");
    output = reenable.update(nominalInput(), kRlInputAll, 3000, 3000, 0.01f);
    expect(output.safe_stop_latched, "timeout latches before re-enable test");
    expect(reenable.requestEnable(4000, kRlInputAll, 0.0f), "explicit rl on clears latch");
    output = reenable.update(nominalInput(), kRlInputAll, 4000, 4001, 0.01f);
    expect(output.active, "explicit re-enable restores active output");
}

void test_placeholder_policy_is_exactly_zero() {
    float obs[kObsDim] = {};
    float action[kActionDim] = {1.0f, 1.0f, 1.0f};
    buildRlObservation(nominalInput(), obs);
    aida_policy_infer(obs, action);
    for (float value : action) {
        expect_near(value, 0.0f, 0.0f, "placeholder policy action exactly zero");
    }
}

}  // namespace

int main() {
    try {
        test_observation_slot_order_hand_computed();
        test_wrapped_heading_angles();
        test_observation_sanitizes_and_reports_nonfinite();
        test_action_decoder_rate_limits_clamps_and_lags();
        test_action_decoder_rejects_nonfinite_without_state_mutation();
        test_default_manual_and_explicit_opt_in();
        test_cross4_refusal_and_missing_inputs();
        test_watchdogs_and_invalid_cruise_speed_safe_stop();
        test_nan_estop_manual_fallback_and_reenable();
        test_placeholder_policy_is_exactly_zero();
    } catch (const std::exception& error) {
        std::cerr << "rl policy bridge test failed: " << error.what() << '\n';
        return 1;
    }
    std::cout << "rl policy bridge tests passed\n";
    return 0;
}
