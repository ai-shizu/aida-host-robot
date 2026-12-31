#include <algorithm>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>

#include "body_controller.h"
#include "body_firmware.h"
#include "control_constants.h"
#include "drive_kinematics.h"
#include "encoder_odometry.h"
#include "lqr_stabilizer.h"
#include "motion_primitives.h"
#include "slip_monitor.h"
#include "tof_safety.h"
#include "wheel_velocity_controller.h"
#include "../../common/bringup_report.h"

namespace {

using namespace aida::body;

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

SensorFrame makeFrame(
    std::uint32_t time_us,
    WheelArray<float> wheel_speeds = {},
    const ImuSample& imu = {{0.0f, 0.0f, 9.81f}, {0.0f, 0.0f, 0.0f}, true},
    std::uint16_t tof_mm = 55
) {
    SensorFrame frame;
    frame.timestamp_us = time_us;
    frame.imu = imu;
    frame.tof.fill({tof_mm, true});
    frame.wheel_speed_rad_s = wheel_speeds;
    frame.encoders_valid = true;
    return frame;
}

float wheelNorm(const WheelArray<float>& values) {
    float sum = 0.0f;
    for (float value : values) {
        sum += value * value;
    }
    return std::sqrt(sum);
}

BodyControllerConfig withoutHeadRetentionStartup() {
    BodyControllerConfig config;
    config.head_retention_startup_time_s = 0.0f;
    config.head_retention_torque_ramp_s = 0.0f;
    config.head_retention_torque_limit_nm = 0.0f;
    config.head_retention_acceleration_limit_m_s2 = 0.0f;
    config.head_retention_speed_limit_m_s = 0.0f;
    config.head_retention_position_gain_scale = 1.0f;
    config.head_retention_velocity_gain_scale = 1.0f;
    config.head_retention_tilt_gain_scale = 1.0f;
    config.head_retention_tilt_rate_gain_scale = 1.0f;
    config.head_retention_centering_x_gain_m_s_per_rad = 0.0f;
    config.head_retention_centering_y_gain_m_s_per_rad = 0.0f;
    return config;
}

void test_generated_constants_match_ballasted_production_drive() {
    expect_near(constants::kSphereRadiusM, 0.075f, 1e-7f, "production sphere radius");
    expect_near(constants::kWheelRadiusM, 0.01905f, 1e-7f, "production omni wheel radius");
    expect_near(constants::kLqrVelocityGain, 2.37486647f, 1e-6f, "ballasted production LQR velocity gain");
    expect_near(constants::kLqrTiltGain, 1.60605841f, 1e-6f, "ballasted production LQR tilt gain");
    expect_near(constants::kLqrTiltRateGain, 0.149755328f, 1e-6f, "ballasted production LQR tilt-rate gain");
    expect_near(constants::kTranslationalInputCoefficient, 2.57722203f, 1e-6f, "ballasted production translational coefficient");
}

void test_lqr_uses_simulation_gains_and_saturation() {
    LqrStabilizer stabilizer;
    expect_near(stabilizer.axisTorqueNm({}, {}), 0.0f, 1e-7f, "zero error torque");

    const float torque_from_velocity = stabilizer.axisTorqueNm({0.0f, 0.001f, 0.0f, 0.0f}, {});
    expect_near(
        torque_from_velocity,
        -constants::kLqrVelocityGain * 0.001f,
        1e-6f,
        "velocity error uses simulation gain"
    );

    const float torque_from_tilt = stabilizer.axisTorqueNm({0.0f, 0.0f, 0.001f, 0.0f}, {});
    expect_near(
        torque_from_tilt,
        -constants::kLqrTiltGain * 0.001f,
        1e-6f,
        "tilt error uses simulation gain"
    );

    expect_near(
        stabilizer.axisTorqueNm({1.0f, 1.0f, 1.0f, 1.0f}, {}),
        -constants::kTorqueLimitNm,
        1e-7f,
        "large positive error saturates negative"
    );
}

void test_cross_drive_maps_axes_to_wheel_pairs() {
    DriveKinematics kinematics;
    const WheelArray<float> speeds = kinematics.bodyToWheelSpeeds({0.038f, 0.0f}, 0.0f);
    const float expected_x_wheel_speed = 0.038f / constants::kWheelRadiusM;
    expect_near(speeds[0], expected_x_wheel_speed, 1e-5f, "positive x wheel speed");
    expect_near(speeds[1], expected_x_wheel_speed, 1e-5f, "negative x wheel speed");
    expect_near(speeds[2], 0.0f, 1e-7f, "positive y wheel idle");
    expect_near(speeds[3], 0.0f, 1e-7f, "negative y wheel idle");

    const Vec2 body = kinematics.wheelToBodyVelocity(speeds);
    expect_near(body.x, 0.038f, 1e-5f, "x odometry round trip");
    expect_near(body.y, 0.0f, 1e-7f, "y odometry round trip");
}

void test_differential_drive_allocates_forward_and_yaw_to_two_wheels() {
    DriveConfig config;
    config.layout = DriveLayout::Differential2;
    DriveKinematics kinematics(config);

    const WheelArray<float> forward_speeds = kinematics.bodyToWheelSpeeds({0.032f, 0.02f}, 0.0f);
    const float expected_forward = 0.032f / 0.016f;
    expect_near(forward_speeds[0], expected_forward, 1e-5f, "left differential wheel forward speed");
    expect_near(forward_speeds[1], expected_forward, 1e-5f, "right differential wheel forward speed");
    expect_near(forward_speeds[2], 0.0f, 1e-7f, "differential layout has no third wheel");
    expect_near(forward_speeds[3], 0.0f, 1e-7f, "differential layout has no fourth wheel");

    const Vec2 body = kinematics.wheelToBodyVelocity(forward_speeds);
    expect_near(body.x, 0.032f, 1e-5f, "differential odometry forward round trip");
    expect_near(body.y, 0.0f, 1e-7f, "fixed differential wheels cannot measure lateral drive");

    const WheelArray<float> yaw_speeds = kinematics.bodyToWheelSpeeds({0.032f, 0.0f}, 0.5f);
    const float yaw_delta = 0.5f * 0.025f / 0.016f;
    expect_near(yaw_speeds[0], expected_forward - yaw_delta, 1e-5f, "positive yaw slows the left wheel");
    expect_near(yaw_speeds[1], expected_forward + yaw_delta, 1e-5f, "positive yaw speeds the right wheel");
}

void test_attitude_removes_gravity_for_static_tilt() {
    AttitudeEstimator estimator;
    constexpr float tilt = 0.1f;
    const ImuSample sample{
        {-9.81f * std::sin(tilt), 0.0f, 9.81f * std::cos(tilt)},
        {0.0f, 0.0f, 0.0f},
        true,
    };
    estimator.update(sample, 0.005f);
    const Vec3 linear = estimator.linearAcceleration(sample);
    expect_near(estimator.pitchRad(), tilt, 1e-4f, "pitch estimate from gravity");
    expect_near(linear.x, 0.0f, 1e-3f, "static x acceleration removed");
    expect_near(linear.y, 0.0f, 1e-3f, "static y acceleration removed");
    expect_near(linear.z, 0.0f, 1e-3f, "static z acceleration removed");
}


void test_forward_internal_mass_tilt_gets_restoring_torque() {
    BodyController controller(withoutHeadRetentionStartup());
    constexpr float tilt = 0.1f;
    const ImuSample forward_mass_tilt{
        {9.81f * std::sin(tilt), 0.0f, 9.81f * std::cos(tilt)},
        {0.0f, 0.0f, 0.0f},
        true,
    };

    ControlOutput output;
    for (int step = 1; step <= 10; ++step) {
        output = controller.update(makeFrame(step * 5000, {}, forward_mass_tilt), 0.005f);
    }
    expect(output.torque_nm.x < 0.0f, "forward internal mass tilt receives restoring torque");
}

void test_tof_edge_braking_has_hysteresis() {
    TofSafety safety;
    TofArray<TofSample> table{};
    table.fill({55, true});
    expect(!safety.update(table, 0.02f).override_active, "solid table starts clear");

    TofArray<TofSample> edge = table;
    edge[1] = {300, true};
    const TofSafetyStatus braking = safety.update(edge, 0.02f);
    expect(braking.edge_detected, "long range is treated as edge");
    expect(braking.state == TofSafetyState::Braking, "edge enters braking");
    expect(braking.override_active, "edge overrides commands");

    TofSafetyStatus status = braking;
    for (int index = 0; index < 15; ++index) {
        status = safety.update(table, 0.02f);
    }
    expect(status.state == TofSafetyState::Hold, "safety hold continues after edge clears");
    expect(status.override_active, "hold still suppresses motion");

    for (int index = 0; index < 25; ++index) {
        status = safety.update(table, 0.02f);
    }
    expect(status.state == TofSafetyState::Clear, "stable table clears safety hold");
    expect(!status.override_active, "clear restores command authority");
}

void test_invalid_tof_is_fail_safe() {
    TofSafety safety;
    TofArray<TofSample> samples{};
    samples.fill({55, true});
    samples[2].valid = false;
    expect(safety.update(samples, 0.02f).override_active, "invalid ToF triggers edge braking");
}

void test_slip_monitor_limits_traction_on_accel_mismatch() {
    SlipMonitor monitor;
    SlipStatus status;
    float velocity = 0.0f;
    for (int step = 0; step < 80; ++step) {
        velocity += 1.8f * 0.005f;
        status = monitor.update({velocity, 0.0f}, {0.0f, 0.0f}, 0.005f);
    }
    expect(status.traction_limited, "encoder acceleration without IMU acceleration is slip");
    expect(status.torque_scale < 1.0f, "slip reduces torque authority");
    expect(status.severity > 0.4f, "slip severity is reported");

    SlipMonitor initialized_while_moving;
    const SlipStatus first = initialized_while_moving.update({0.2f, 0.0f}, {0.0f, 0.0f}, 0.005f);
    expect(!first.traction_limited, "first sample while already moving is not treated as slip");
}

void test_motion_primitives_have_expected_net_motion() {
    constexpr float dt_ms = 5.0f;

    auto integrate = [&](RobotAction action, float duration_ms, Vec2 linear = {}) {
        MotionPrimitiveSequencer sequencer;
        MotionCommand command;
        command.action = action;
        command.duration_ms = static_cast<std::uint32_t>(duration_ms);
        command.intensity = 0.8f;
        command.linear = linear;
        expect(sequencer.start(command, 0), "primitive starts");
        Vec2 displacement;
        for (float now = 0.0f; now < duration_ms; now += dt_ms) {
            const PrimitiveOutput output = sequencer.sample(static_cast<std::uint32_t>(now * 1000.0f));
            displacement = displacement + output.normalized_velocity * (dt_ms / 1000.0f);
        }
        return displacement;
    };

    const Vec2 nod = integrate(RobotAction::Nod, 1000.0f);
    expect_near(nod.x, 0.0f, 0.002f, "nod returns to origin");
    expect_near(nod.y, 0.0f, 0.002f, "nod has no lateral drift");

    const Vec2 deny = integrate(RobotAction::Deny, 1000.0f);
    expect_near(deny.x, 0.0f, 0.002f, "deny has no forward drift");
    expect_near(deny.y, 0.0f, 0.002f, "deny returns to origin");

    const Vec2 joy = integrate(RobotAction::Joy, 1000.0f);
    expect_near(joy.x, 0.0f, 0.002f, "joy returns to origin");

    const Vec2 prompt = integrate(RobotAction::Prompt, 700.0f);
    expect(prompt.x > 0.03f, "prompt moves forward");
    expect_near(prompt.y, 0.0f, 0.002f, "prompt stays laterally centered");

    const Vec2 retreat = integrate(RobotAction::Retreat, 1400.0f, {-0.24f, 0.0f});
    expect(retreat.x < -0.08f, "retreat moves backward");
    expect_near(retreat.y, 0.0f, 0.002f, "retreat stays laterally centered");
}

void test_wheel_velocity_controller_tracks_and_limits_output() {
    WheelVelocityController controller;
    const float duty = controller.update(4.0f, 0.0f, 0.005f);
    expect(duty > 0.0f, "positive speed error produces positive duty");
    expect(controller.slewedTargetRadS() < 4.0f, "target speed is slew limited");

    controller.reset();
    float saturated = 0.0f;
    for (int step = 0; step < 200; ++step) {
        saturated = controller.update(100.0f, 0.0f, 0.005f);
    }
    expect_near(saturated, 0.75f, 1e-6f, "duty saturates at quiet 6V limit");

    controller.reset();
    float reverse = 0.0f;
    for (int step = 0; step < 200; ++step) {
        reverse = controller.update(-100.0f, 0.0f, 0.005f);
    }
    expect_near(reverse, -0.75f, 1e-6f, "reverse duty saturates symmetrically");
}

void test_encoder_odometry_converts_counts_to_output_shaft_speed() {
    EncoderOdometry odometry;
    WheelArray<std::int64_t> counts{};
    WheelArray<float> speeds{};
    expect(!odometry.update(counts, 0.1f, speeds), "first encoder sample initializes only");
    counts[0] = 1400;
    expect(odometry.update(counts, 0.1f, speeds), "second encoder sample is valid");
    expect_near(speeds[0], 2.0f * kPi * 10.0f, 1e-3f, "1400 quadrature counts is one output revolution");

    EncoderOdometry filtered;
    WheelArray<std::int64_t> low_speed_counts{};
    filtered.update(low_speed_counts, 0.005f, speeds);
    for (int step = 0; step < 240; ++step) {
        low_speed_counts[0] += (step % 2 == 0) ? 1 : 0;
        filtered.update(low_speed_counts, 0.005f, speeds);
    }
    expect(speeds[0] > 0.30f && speeds[0] < 0.60f, "odometry filter smooths encoder count quantization");
}

void test_body_controller_velocity_command_produces_wheel_output() {
    BodyController controller(withoutHeadRetentionStartup());
    controller.setVelocityCommand({1.0f, 0.0f});

    ControlOutput output;
    WheelArray<float> measured{};
    for (int step = 1; step <= 200; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = output.target_wheel_speed_rad_s[index] * 0.8f;
        }
    }

    expect(output.drive_state == DriveState::ManualVelocity, "manual command is active");
    expect(output.command.active, "manual command status is active");
    expect_near(output.command.normalized_velocity.x, 1.0f, 1e-6f, "manual command x is exposed for run logging");
    expect_near(output.command.normalized_velocity.y, 0.0f, 1e-6f, "manual command y is exposed for run logging");
    expect(!output.head_retention.startup_active, "head retention startup state is exposed");
    expect(output.head_retention.speed_limit_m_s > 0.1f, "effective speed limit is exposed");
    expect(output.reference_velocity_m_s.x > 0.08f, "reference ramps toward commanded speed");
    expect_near(output.reference_velocity_m_s.y, 0.0f, 1e-5f, "no lateral command");
    expect(output.target_wheel_speed_rad_s[0] > 1.0f, "x-positive wheel receives forward target");
    expect(output.target_wheel_speed_rad_s[1] > 1.0f, "x-negative wheel receives forward target");
    expect(output.motor_duty[0] > 0.0f, "x-positive motor receives positive duty");
    expect(output.motor_duty[1] > 0.0f, "x-negative motor receives positive duty");
}

void test_differential_controller_drives_only_two_wheel_slots() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.drive.layout = DriveLayout::Differential2;
    BodyController controller(config);
    controller.setVelocityCommand({1.0f, 0.0f});

    ControlOutput output;
    WheelArray<float> measured{};
    for (int step = 1; step <= 200; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
        measured[0] = output.target_wheel_speed_rad_s[0] * 0.8f;
        measured[1] = output.target_wheel_speed_rad_s[1] * 0.8f;
    }

    expect(output.target_wheel_speed_rad_s[0] > 1.0f, "differential left wheel receives forward target");
    expect(output.target_wheel_speed_rad_s[1] > 1.0f, "differential right wheel receives forward target");
    expect_near(output.target_wheel_speed_rad_s[2], 0.0f, 1e-7f, "unpopulated wheel slot stays stopped");
    expect_near(output.target_wheel_speed_rad_s[3], 0.0f, 1e-7f, "unpopulated wheel slot stays stopped");
    expect_near(output.motor_duty[2], 0.0f, 1e-7f, "unpopulated motor slot receives no duty");
    expect_near(output.motor_duty[3], 0.0f, 1e-7f, "unpopulated motor slot receives no duty");
    expect(!controller.startWheelBench(2, 1.0f, 100), "differential layout rejects a wheel bench for an unpopulated slot");
}

void test_differential_diagonal_command_keeps_full_forward_authority() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.drive.layout = DriveLayout::Differential2;
    BodyController diagonal(config);
    diagonal.setVelocityCommand({1.0f, 1.0f});
    BodyController forward(config);
    forward.setVelocityCommand({1.0f, 0.0f});

    ControlOutput diagonal_output;
    ControlOutput forward_output;
    WheelArray<float> diagonal_measured{};
    WheelArray<float> forward_measured{};
    for (int step = 1; step <= 400; ++step) {
        diagonal_output = diagonal.update(makeFrame(step * 5000, diagonal_measured), 0.005f);
        forward_output = forward.update(makeFrame(step * 5000, forward_measured), 0.005f);
        diagonal_measured[0] = diagonal_output.target_wheel_speed_rad_s[0] * 0.8f;
        diagonal_measured[1] = diagonal_output.target_wheel_speed_rad_s[1] * 0.8f;
        forward_measured[0] = forward_output.target_wheel_speed_rad_s[0] * 0.8f;
        forward_measured[1] = forward_output.target_wheel_speed_rad_s[1] * 0.8f;
    }

    expect_near(
        diagonal_output.reference_velocity_m_s.x,
        forward_output.reference_velocity_m_s.x,
        1e-5f,
        "unactuable lateral command must not eat the forward speed budget"
    );
    expect(forward_output.reference_velocity_m_s.x > 0.01f, "forward reference ramped up");
    expect_near(diagonal_output.reference_velocity_m_s.y, 0.0f, 1e-7f, "lateral reference velocity stays zero in differential layout");
}

void test_head_retention_startup_ramps_torque_and_speed() {
    BodyController controller;
    controller.setVelocityCommand({1.0f, 0.0f});
    const ImuSample tilted{{9.81f * std::sin(0.1f), 0.0f, 9.81f * std::cos(0.1f)}, {}, true};

    ControlOutput first = controller.update(makeFrame(5000, {}, tilted), 0.005f);
    expect(std::fabs(first.torque_nm.x) < 0.001f, "startup torque authority starts near zero");
    expect(first.reference_velocity_m_s.x == 0.0f, "startup input is inhibited");

    ControlOutput output;
    WheelArray<float> measured{};
    for (int step = 2; step <= 400; ++step) {
        output = controller.update(makeFrame(step * 5000, measured, tilted), 0.005f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = output.target_wheel_speed_rad_s[index];
        }
    }
    expect(std::fabs(output.torque_nm.x) > std::fabs(first.torque_nm.x), "startup torque authority ramps upward");
    expect(output.target_wheel_speed_rad_s[0] < 0.53f, "startup speed cap limits wheel target");
}


void test_head_retention_release_restores_operation_envelope() {
    BodyControllerConfig config;
    config.head_retention_startup_time_s = 0.5f;
    config.head_retention_torque_ramp_s = 0.5f;
    config.head_retention_release_time_s = 1.0f;
    BodyController controller(config);
    controller.setVelocityCommand({1.0f, 0.0f});
    constexpr float tilt = 0.1f;
    const ImuSample tilted{
        {9.81f * std::sin(tilt), 0.0f, 9.81f * std::cos(tilt)},
        {0.0f, 0.0f, 0.0f},
        true,
    };

    ControlOutput startup_output;
    WheelArray<float> measured{};
    for (int step = 1; step <= 100; ++step) {
        startup_output = controller.update(makeFrame(step * 5000, measured, tilted), 0.005f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = startup_output.target_wheel_speed_rad_s[index];
        }
    }
    expect(std::fabs(startup_output.torque_nm.x) <= 0.000501f, "startup torque remains inside strict cap");

    ControlOutput released_output;
    for (int step = 101; step <= 250; ++step) {
        released_output = controller.update(makeFrame(step * 5000, measured, tilted), 0.005f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = released_output.target_wheel_speed_rad_s[index];
        }
    }
    expect(std::fabs(released_output.torque_nm.x) > 0.000501f, "released controller uses more than startup torque");
    expect(std::fabs(released_output.torque_nm.x) <= 0.005001f, "released torque remains inside operation cap");
    expect(norm(released_output.reference_velocity_m_s) > 0.015f, "released reference speed exceeds the startup cap");
    expect(norm(released_output.reference_velocity_m_s) <= 0.055001f, "released reference speed remains inside operation cap");
}


void test_head_retention_torque_ramp_limits_startup_authority() {
    BodyController controller;
    constexpr float tilt = 0.1f;
    const ImuSample tilted{
        {9.81f * std::sin(tilt), 0.0f, 9.81f * std::cos(tilt)},
        {0.0f, 0.0f, 0.0f},
        true,
    };

    ControlOutput output;
    WheelArray<float> measured{};
    for (int step = 1; step <= 140; ++step) {
        output = controller.update(makeFrame(step * 5000, measured, tilted), 0.005f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = output.target_wheel_speed_rad_s[index];
        }
    }
    expect(std::fabs(output.torque_nm.x) <= 0.00004f, "torque authority still ramping at 0.7 s");
}


void test_head_retention_envelope_limits_motion_after_startup() {
    BodyControllerConfig config;
    config.head_retention_startup_time_s = 0.0f;
    config.head_retention_torque_ramp_s = 0.0f;
    config.head_retention_release_time_s = 0.0f;
    BodyController controller(config);
    controller.setVelocityCommand({1.0f, 1.0f});
    const ImuSample tilted{{9.81f * std::sin(0.1f), 0.0f, 9.81f * std::cos(0.1f)}, {}, true};

    ControlOutput output;
    for (int step = 1; step <= 400; ++step) {
        output = controller.update(makeFrame(step * 5000, {}, tilted), 0.005f);
    }
    expect(norm(output.reference_velocity_m_s) <= 0.055001f, "post-startup reference speed is planar-capped");
    expect(std::fabs(output.torque_nm.x) <= 0.005001f, "x torque stays inside post-startup head-retention cap");
    expect(std::fabs(output.torque_nm.y) <= 0.005001f, "y torque stays inside post-startup head-retention cap");
    const float planar_wheel_speed = constants::kWheelRadiusM * std::sqrt(
        output.target_wheel_speed_rad_s[0] * output.target_wheel_speed_rad_s[0]
        + output.target_wheel_speed_rad_s[2] * output.target_wheel_speed_rad_s[2]
    );
    expect(planar_wheel_speed <= 0.0551f, "post-startup head-retention speed limit is planar");
}


void test_head_retention_reference_speed_cap_allows_prompt_reverse() {
    BodyControllerConfig config;
    config.head_retention_startup_time_s = 0.0f;
    config.head_retention_torque_ramp_s = 0.0f;
    config.head_retention_release_time_s = 0.0f;
    BodyController controller(config);
    controller.setVelocityCommand({1.0f, 0.0f});

    ControlOutput output;
    WheelArray<float> measured{};
    for (int step = 1; step <= 3000; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = output.target_wheel_speed_rad_s[index];
        }
    }
    expect(norm(output.reference_velocity_m_s) <= 0.055001f, "post-startup head-retention reference speed is planar-capped");

    controller.setVelocityCommand({-1.0f, 0.0f});
    for (int step = 3001; step <= 4100; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = output.target_wheel_speed_rad_s[index];
        }
    }
    expect(output.reference_velocity_m_s.x < 0.0f, "reverse command does not unwind excess forward reference speed");
}


void test_head_retention_speed_limit_preserves_direction() {
    BodyControllerConfig config;
    config.head_retention_startup_time_s = 0.0f;
    config.head_retention_torque_ramp_s = 0.0f;
    BodyController controller(config);
    controller.setVelocityCommand({1.0f, 0.5f});
    constexpr float tilt = 0.1f;
    const ImuSample forward_tilt{
        {9.81f * std::sin(tilt), 0.0f, 9.81f * std::cos(tilt)},
        {0.0f, 0.0f, 0.0f},
        true,
    };

    ControlOutput output;
    WheelArray<float> measured{};
    for (int step = 1; step <= 1200; ++step) {
        output = controller.update(makeFrame(step * 5000, measured, forward_tilt), 0.005f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = output.target_wheel_speed_rad_s[index];
        }
    }

    const WheelArray<float> wheels = output.target_wheel_speed_rad_s;
    const float x_speed = constants::kWheelRadiusM * (wheels[0] + wheels[1]) / 2.0f;
    const float y_speed = constants::kWheelRadiusM * (wheels[2] + wheels[3]) / 2.0f;
    expect(x_speed / y_speed > 1.8f, "planar speed limit preserves the commanded direction");
}


void test_emergency_stop_zeroes_motors_until_reset() {
    BodyControllerConfig config;
    config.head_retention_startup_time_s = 0.0f;
    config.head_retention_torque_ramp_s = 0.0f;
    config.head_retention_release_time_s = 0.0f;
    BodyController controller(config);
    constexpr float tilt = 0.1f;
    const ImuSample tilted{
        {9.81f * std::sin(tilt), 0.0f, 9.81f * std::cos(tilt)},
        {0.0f, 0.0f, 0.0f},
        true,
    };

    const ControlOutput before = controller.update(makeFrame(5000, {}, tilted), 0.005f);
    expect(wheelNorm(before.target_wheel_speed_rad_s) > 0.1f, "released controller initially corrects tilt");
    controller.emergencyStop();
    expect(controller.emergencyStopActive(), "emergency stop active state is visible");
    ControlOutput output = controller.update(makeFrame(10000, {}, tilted), 0.005f);
    expect(output.drive_state == DriveState::EmergencyStop, "emergency stop state is visible");
    expect(wheelNorm(output.target_wheel_speed_rad_s) == 0.0f, "emergency stop zeroes wheel targets");
    expect(wheelNorm(output.motor_duty) == 0.0f, "emergency stop zeroes motor duty");
    expect(norm(output.torque_nm) == 0.0f, "emergency stop zeroes torque");

    controller.setVelocityCommand({1.0f, 0.0f});
    output = controller.update(makeFrame(15000, {}, tilted), 0.005f);
    expect(wheelNorm(output.target_wheel_speed_rad_s) == 0.0f, "emergency stop ignores new motion commands");
    controller.clearLatchedFaults();
    expect(!controller.emergencyStopActive(), "reset clears emergency stop active state");
    controller.setVelocityCommand({1.0f, 0.0f});
    output = controller.update(makeFrame(20000, {}, tilted), 0.005f);
    expect(output.drive_state != DriveState::EmergencyStop, "reset releases emergency stop");
}


void test_velocity_refresh_preserves_reference_acceleration() {
    BodyController controller(withoutHeadRetentionStartup());
    controller.setVelocityCommand({1.0f, 0.0f});

    ControlOutput output;
    WheelArray<float> measured{};
    for (int step = 1; step <= 50; ++step) {
        output = controller.update(makeFrame(step * 10000, measured), 0.01f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = output.target_wheel_speed_rad_s[index];
        }
    }
    const float accelerated_reference_speed = norm(output.reference_velocity_m_s);
    expect(accelerated_reference_speed > 0.01f, "velocity command accelerates before refresh");

    controller.stopMotion();
    controller.setVelocityCommand({1.0f, 0.0f});
    output = controller.update(makeFrame(510000, measured), 0.01f);
    expect(norm(output.reference_velocity_m_s) >= accelerated_reference_speed, "velocity refresh does not restart acceleration");
}


void test_operation_limit_zero_disables_post_startup_caps() {
    BodyControllerConfig config;
    config.head_retention_startup_time_s = 0.0f;
    config.head_retention_torque_ramp_s = 0.0f;
    config.head_retention_release_time_s = 0.0f;
    config.head_retention_operation_acceleration_limit_m_s2 = 0.0f;
    config.head_retention_operation_speed_limit_m_s = 0.0f;
    config.head_retention_operation_torque_limit_nm = 0.0f;
    BodyController controller(config);
    controller.setVelocityCommand({1.0f, 0.0f});

    ControlOutput output;
    WheelArray<float> measured{};
    for (int step = 1; step <= 400; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = output.target_wheel_speed_rad_s[index];
        }
    }
    expect(norm(output.reference_velocity_m_s) > 0.055f, "zero operation speed limit does not clamp speed to zero");
    expect(wheelNorm(output.target_wheel_speed_rad_s) > 0.1f, "zero operation limits leave normal motion enabled");
}


void test_head_retention_centering_is_axis_gated() {
    BodyControllerConfig config;
    config.head_retention_startup_time_s = 0.0f;
    config.head_retention_torque_ramp_s = 0.0f;
    config.head_retention_tilt_gain_scale = 0.0f;
    config.head_retention_tilt_rate_gain_scale = 0.0f;
    config.head_retention_release_time_s = 1.0e9f;
    const ImuSample tilted{{9.81f * std::sin(0.1f), 0.0f, 9.81f * std::cos(0.1f)}, {}, true};

    BodyController stationary(config);
    const ControlOutput stationary_output = stationary.update(makeFrame(5000, {}, tilted), 0.005f);
    expect(std::fabs(stationary_output.target_wheel_speed_rad_s[0]) > 0.1f, "stationary tilt centers x axis");

    BodyController pure_y(config);
    pure_y.setVelocityCommand({0.0f, 1.0f});
    const ControlOutput pure_y_output = pure_y.update(makeFrame(5000, {}, tilted), 0.005f);
    expect(std::fabs(pure_y_output.target_wheel_speed_rad_s[0]) < 1e-9f, "pure y motion does not center x axis");
    expect(std::fabs(pure_y_output.target_wheel_speed_rad_s[1]) < 1e-9f, "pure y motion does not drive x wheels");

    BodyController stopped(config);
    stopped.setHeadRetentionCenteringEnabled(false);
    const ControlOutput stopped_output = stopped.update(makeFrame(5000, {}, tilted), 0.005f);
    expect(std::fabs(stopped_output.target_wheel_speed_rad_s[0]) < 1e-9f, "disabled centering does not drive x wheels");
    expect(std::fabs(stopped_output.target_wheel_speed_rad_s[2]) < 1e-9f, "disabled centering does not drive y wheels");
}

void test_body_controller_uses_configured_wheel_limits() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.wheel_pid.max_duty = 0.20f;
    BodyController controller(config);
    controller.setVelocityCommand({1.0f, 0.0f});

    ControlOutput output;
    WheelArray<float> measured{};
    for (int step = 1; step <= 300; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = output.target_wheel_speed_rad_s[index] * 0.8f;
        }
    }
    for (float duty : output.motor_duty) {
        expect(duty <= 0.200001f && duty >= -0.200001f, "configured wheel duty limit is applied");
    }
    expect(output.motor_duty[0] > 0.199f, "large command reaches configured duty cap");
}

void test_body_controller_edge_overrides_manual_motion() {
    BodyController controller(withoutHeadRetentionStartup());
    controller.setVelocityCommand({1.0f, 0.0f});

    ControlOutput output;
    WheelArray<float> measured{5.0f, 5.0f, 0.0f, 0.0f};
    for (int step = 1; step <= 100; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
    }
    const float before_edge = output.reference_velocity_m_s.x;
    expect(before_edge > 0.03f, "motion is underway before edge");

    measured.fill(0.0f);
    SensorFrame edge_frame = makeFrame(101 * 5000, measured);
    edge_frame.tof[0] = {500, true};
    output = controller.update(edge_frame, 0.005f);
    expect(output.drive_state == DriveState::EdgeBraking, "edge enters braking state");
    expect(output.tof.override_active, "edge safety override is active");

    for (int step = 102; step <= 250; ++step) {
        SensorFrame frame = makeFrame(step * 5000, measured);
        frame.tof[0] = {500, true};
        output = controller.update(frame, 0.005f);
    }
    expect_near(output.reference_velocity_m_s.x, 0.0f, 0.01f, "edge braking removes velocity reference");
    expect(output.target_wheel_speed_rad_s[0] <= 0.001f, "edge braking does not command forward x-positive wheel speed");
    expect(output.target_wheel_speed_rad_s[1] <= 0.001f, "edge braking does not command forward x-negative wheel speed");
    expect(output.brake_requested, "brake is requested once stopped at edge");

    for (int step = 251; step <= 430; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
    }
    expect(output.drive_state == DriveState::EdgeHold, "edge stop stays latched while forward command remains");
    expect_near(output.reference_velocity_m_s.x, 0.0f, 0.01f, "latched edge stop does not resume motion");

    controller.setVelocityCommand({0.0f, 0.0f});
    for (int step = 431; step <= 520; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
    }
    expect(output.drive_state == DriveState::Ready, "zero command releases edge latch after clear hold");

    controller.setVelocityCommand({-0.6f, 0.0f});
    for (int step = 521; step <= 590; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = output.target_wheel_speed_rad_s[index] * 0.8f;
        }
    }
    expect(output.reference_velocity_m_s.x < 0.0f, "reverse command moves away after release");
}


void test_external_wheel_override_drives_differential_slots() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.drive.layout = DriveLayout::Differential2;
    BodyController controller(config);
    controller.setExternalWheelSpeedTargets(4.0f, -2.0f);

    ControlOutput output = controller.update(makeFrame(5000), 0.005f);
    expect_near(output.target_wheel_speed_rad_s[0], 4.0f, 1e-7f, "external override drives left differential target");
    expect_near(output.target_wheel_speed_rad_s[1], -2.0f, 1e-7f, "external override drives right differential target");
    expect_near(output.target_wheel_speed_rad_s[2], 0.0f, 1e-7f, "external override never populates third wheel");
    expect_near(output.target_wheel_speed_rad_s[3], 0.0f, 1e-7f, "external override never populates fourth wheel");
    expect(output.drive_state == DriveState::RlPolicy, "external override state is visible as RL policy");

    controller.clearExternalWheelSpeedTargets();
    output = controller.update(makeFrame(10000), 0.005f);
    expect(wheelNorm(output.target_wheel_speed_rad_s) < 1e-6f, "clearing external override releases wheel targets");
    expect(output.drive_state != DriveState::RlPolicy, "clearing external override leaves RL policy state");
}

void test_external_wheel_override_never_bypasses_safety_gates() {
    BodyControllerConfig startup_config;
    startup_config.drive.layout = DriveLayout::Differential2;
    BodyController startup_controller(startup_config);
    startup_controller.setExternalWheelSpeedTargets(4.0f, 4.0f);
    ControlOutput output = startup_controller.update(makeFrame(5000), 0.005f);
    expect(wheelNorm(output.target_wheel_speed_rad_s) < 1e-6f, "head retention startup suppresses external wheel override");
    expect(output.drive_state != DriveState::RlPolicy, "head retention startup does not report RL policy drive");

    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.drive.layout = DriveLayout::Differential2;

    BodyController edge_controller(config);
    edge_controller.setExternalWheelSpeedTargets(4.0f, 4.0f);
    SensorFrame edge_frame = makeFrame(5000);
    edge_frame.tof[0] = {500, true};
    output = edge_controller.update(edge_frame, 0.005f);
    expect(output.drive_state == DriveState::EdgeBraking, "edge safety wins over external wheel override");
    expect(wheelNorm(output.target_wheel_speed_rad_s) < 1e-6f, "edge safety suppresses external wheel targets");

    BodyController estop_controller(config);
    estop_controller.setExternalWheelSpeedTargets(4.0f, 4.0f);
    estop_controller.emergencyStop();
    output = estop_controller.update(makeFrame(5000), 0.005f);
    expect(output.drive_state == DriveState::EmergencyStop, "emergency stop wins over external wheel override");
    expect(wheelNorm(output.target_wheel_speed_rad_s) < 1e-6f, "emergency stop zeroes external wheel targets");
    expect(wheelNorm(output.motor_duty) < 1e-6f, "emergency stop zeroes motor duty during external override");

    BodyController fault_controller(config);
    fault_controller.setExternalWheelSpeedTargets(4.0f, 4.0f);
    for (int step = 1; step <= 60; ++step) {
        SensorFrame frame = makeFrame(step * 5000);
        frame.imu.valid = false;
        output = fault_controller.update(frame, 0.005f);
    }
    expect(output.drive_state == DriveState::FaultStopped, "sensor fault wins over external wheel override");
    expect(wheelNorm(output.target_wheel_speed_rad_s) < 1e-6f, "sensor fault zeroes external wheel targets");
    expect(wheelNorm(output.motor_duty) < 1e-6f, "sensor fault zeroes motor duty during external override");
}

void test_body_controller_fault_stops_when_imu_is_lost() {
    BodyController controller(withoutHeadRetentionStartup());
    controller.setVelocityCommand({1.0f, 0.0f});
    ControlOutput output = controller.update(makeFrame(5000), 0.005f);
    expect(output.drive_state != DriveState::FaultStopped, "valid IMU starts outside fault");

    const ImuSample invalid_imu{{}, {}, false};
    for (int step = 1; step <= 60; ++step) {
        output = controller.update(makeFrame((step + 1) * 5000, {}, invalid_imu), 0.005f);
    }
    expect(output.drive_state == DriveState::FaultStopped, "persistent IMU loss fault-stops body");
    expect(output.brake_requested, "fault requests brake");
    for (float duty : output.motor_duty) {
        expect_near(duty, 0.0f, 1e-7f, "fault output duty is zero");
    }

    for (int step = 61; step <= 110; ++step) {
        output = controller.update(makeFrame((step + 1) * 5000), 0.005f);
    }
    expect(output.drive_state == DriveState::Ready, "fault recovery stays stopped until a new command");
    expect_near(output.reference_velocity_m_s.x, 0.0f, 1e-7f, "fault recovery does not restore manual velocity");
}


void test_zero_velocity_cancels_position_memory() {
    BodyController controller(withoutHeadRetentionStartup());
    controller.setVelocityCommand({1.0f, 0.0f});

    ControlOutput output;
    const WheelArray<float> measured{};
    for (int step = 1; step <= 60; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
    }
    expect(output.reference_position_m.x > output.estimated_position_m.x + 0.002f, "test setup leaves an unmet position reference");

    controller.setVelocityCommand({0.0f, 0.0f});
    output = controller.update(makeFrame(61 * 5000, measured), 0.005f);
    expect_near(output.reference_position_m.x, output.estimated_position_m.x, 1e-5f, "zero velocity cancels unmet position reference");
    expect_near(output.reference_velocity_m_s.x, 0.0f, 1e-5f, "zero velocity clears reference velocity");
}

void test_encoder_stall_fault_stops_drive() {
    BodyController controller(withoutHeadRetentionStartup());
    controller.setVelocityCommand({1.0f, 0.0f});

    ControlOutput output;
    bool fault_seen = false;
    bool brake_seen = false;
    for (int step = 1; step <= 140; ++step) {
        output = controller.update(makeFrame(step * 5000), 0.005f);
        fault_seen = fault_seen || output.drive_state == DriveState::FaultStopped;
        brake_seen = brake_seen || output.brake_requested;
    }
    expect(fault_seen, "driven wheel with no encoder motion fault-stops");
    expect(brake_seen, "encoder stall requests brake");
    expect(output.drive_state != DriveState::ManualVelocity, "stall recovery does not resume the stalled command");
    expect_near(output.reference_velocity_m_s.x, 0.0f, 1e-7f, "stall recovery leaves velocity reference stopped");

    for (int step = 141; step <= 200; ++step) {
        output = controller.update(makeFrame(step * 5000), 0.005f);
    }
    expect(output.drive_state == DriveState::FaultStopped, "encoder stall stays latched while the wheel cannot move");

    controller.clearLatchedFaults();
    controller.setVelocityCommand({0.0f, 0.0f});
    for (int step = 201; step <= 250; ++step) {
        output = controller.update(makeFrame(step * 5000), 0.005f);
    }
    expect(output.drive_state == DriveState::Ready, "explicit fault reset releases the latched stall");
}

void test_motion_primitive_time_survives_micros_wrap() {
    MotionPrimitiveSequencer sequencer;
    MotionCommand command;
    command.action = RobotAction::Nod;
    command.duration_ms = 1000;
    const std::uint32_t start_us = 0xffffff00U;
    expect(sequencer.start(command, start_us), "primitive starts near micros wrap");
    expect(sequencer.sample(0xffffff80U).active, "primitive is active before wrap");
    expect(sequencer.sample(0x00001000U).active, "primitive remains active after micros wrap");
}

void test_oscillating_primitive_returns_reference_to_start() {
    BodyController controller(withoutHeadRetentionStartup());
    MotionCommand command;
    command.action = RobotAction::Nod;
    command.duration_ms = 1000;
    command.intensity = 0.8f;
    expect(controller.startMotion(command, 0), "nod starts");

    ControlOutput output;
    WheelArray<float> measured{};
    float peak_estimated_x = 0.0f;
    for (int step = 0; step <= 300; ++step) {
        output = controller.update(makeFrame(step * 5000, measured), 0.005f);
        peak_estimated_x = std::max(peak_estimated_x, std::fabs(output.estimated_position_m.x));
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] += (output.target_wheel_speed_rad_s[index] - measured[index]) * 0.2f;
        }
    }
    expect_near(output.reference_position_m.x, 0.0f, 0.0005f, "nod reference returns to start");
    expect_near(output.reference_position_m.y, 0.0f, 0.0005f, "nod reference has no lateral drift");
    expect(std::fabs(output.estimated_position_m.x) < peak_estimated_x * 0.6f, "nod actively drives estimate back toward start");
}

class FakeHal final : public BoardHal {
  public:
    bool begin() override { return true; }
    std::uint32_t micros() override {
        now_us += 5000;
        return now_us;
    }
    bool readEncoderCounts(WheelArray<std::int64_t>& counts) override {
        counts = this->counts;
        this->counts[0] += 7;
        this->counts[1] += 7;
        return true;
    }
    bool readImu(ImuSample& sample) override {
        sample = {{0.0f, 0.0f, 9.81f}, {0.0f, 0.0f, 0.0f}, true};
        return true;
    }
    bool readTof(TofArray<TofSample>& samples) override {
        samples.fill({55, true});
        return true;
    }
    void writeMotorDuty(const WheelArray<float>& duty) override {
        last_duty = duty;
        writes += 1;
    }
    void writeMotorBrake() override {
        brake_writes += 1;
    }

    WheelArray<std::int64_t> counts{};
    WheelArray<float> last_duty{};
    std::uint32_t now_us = 0;
    int writes = 0;
    int brake_writes = 0;
};

void test_body_firmware_wires_hal_to_controller() {
    FakeHal hal;
    BodyController controller(withoutHeadRetentionStartup());
    controller.setVelocityCommand({0.4f, 0.0f});
    BodyFirmware firmware(hal, controller);
    expect(firmware.begin(), "firmware HAL begins");

    firmware.update();
    const ControlOutput output = firmware.update();
    expect(hal.writes == 2, "firmware writes motor duty every cycle");
    expect(output.target_wheel_speed_rad_s[0] != 0.0f, "firmware produces wheel targets");
    expect(output.drive_state != DriveState::FaultStopped, "valid fake sensors avoid fault");
    expect(firmware.lastSensorFrame().imu.valid, "firmware retains the IMU sample for run logging");
    expect(firmware.lastSensorFrame().tof[0].range_mm == 55, "firmware retains raw ToF ranges for run logging");
    expect(firmware.lastSensorFrame().encoders_valid, "firmware retains encoder validity for run logging");
}

void test_yaw_bench_commands_differential_wheel_targets() {
    BodyController controller(withoutHeadRetentionStartup());
    expect(controller.startYawBench(0.8f, 500), "yaw bench starts after startup");
    SensorFrame frame = makeFrame(0, {0.1f, -0.1f, 0.2f, -0.2f}, {{0.0f, 0.0f, 9.81f}, {0.0f, 0.0f, 0.4f}, true});
    ControlOutput output = controller.update(frame, 0.01f);

    expect_near(output.target_wheel_speed_rad_s[0], 0.8f, 1e-6f, "x-positive yaw bench wheel target");
    expect_near(output.target_wheel_speed_rad_s[1], -0.8f, 1e-6f, "x-negative yaw bench wheel target");
    expect_near(output.target_wheel_speed_rad_s[2], 0.8f, 1e-6f, "y-positive yaw bench wheel target");
    expect_near(output.target_wheel_speed_rad_s[3], -0.8f, 1e-6f, "y-negative yaw bench wheel target");
    expect_near(output.measured_wheel_speed_rad_s[0], 0.1f, 1e-6f, "measured wheel speed is exposed");
    expect(output.drive_state == DriveState::YawBench, "yaw bench state is visible");
    expect_near(output.yaw_rate_rad_s, 0.4f, 1e-6f, "measured yaw rate is exposed");

    for (int step = 0; step < 50; ++step) {
        output = controller.update(frame, 0.01f);
    }
    expect_near(output.target_wheel_speed_rad_s[0], 0.0f, 1e-6f, "yaw bench expires");
}


void test_turn_to_uses_configured_yaw_coupling() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.drive.yaw_rate_to_wheel_delta = 1.5f;
    BodyController controller(config);
    MotionCommand command;
    command.action = RobotAction::TurnTo;
    command.duration_ms = 1000;
    command.intensity = 0.5f;
    expect(controller.startMotion(command, 0), "turn_to starts");

    SensorFrame frame = makeFrame(0);
    const ControlOutput output = controller.update(frame, 0.01f);
    const float expected_delta = degreesToRadians(30.0f) * 1.5f;
    expect_near(output.target_wheel_speed_rad_s[0], expected_delta, 1e-5f, "turn_to x-positive wheel delta");
    expect_near(output.target_wheel_speed_rad_s[1], -expected_delta, 1e-5f, "turn_to x-negative wheel delta");
    expect_near(output.target_wheel_speed_rad_s[2], expected_delta, 1e-5f, "turn_to y-positive wheel delta");
    expect_near(output.target_wheel_speed_rad_s[3], -expected_delta, 1e-5f, "turn_to y-negative wheel delta");
}

void test_neck_servo_turn_to_replaces_wheel_yaw_when_enabled() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    MotionCommand command;
    command.action = RobotAction::TurnTo;
    command.duration_ms = 1000;
    command.intensity = 1.0f;
    command.head_yaw_rate_dps = 60.0f;
    expect(controller.startMotion(command, 0), "servo turn_to starts");

    ControlOutput output = controller.update(makeFrame(10000), 0.01f);
    expect_near(output.command.yaw_rate_dps, 60.0f, 1e-6f, "turn_to head yaw command remains visible");
    expect_near(output.neck_servo.target_angle_deg, 0.6f, 1e-3f, "turn_to integrates servo target angle");
    expect_near(output.neck_servo.commanded_angle_deg, 0.6f, 1e-3f, "servo command follows within rate limit");
    for (float wheel_speed : output.target_wheel_speed_rad_s) {
        expect_near(wheel_speed, 0.0f, 1e-6f, "servo turn_to does not yaw the wheelbase");
    }

    for (int step = 2; step <= 100; ++step) {
        output = controller.update(makeFrame(step * 10000), 0.01f);
    }
    expect_near(output.neck_servo.target_angle_deg, 60.0f, 1e-3f, "turn_to leaves the head at its final yaw");
    expect_near(output.neck_servo.commanded_angle_deg, 60.0f, 1e-3f, "servo reaches final turn_to yaw");
    expect(!output.neck_servo.motion_active, "servo turn_to motion finishes");
}

void test_neck_servo_deny_shakes_head_and_returns_to_center() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    MotionCommand command;
    command.action = RobotAction::Deny;
    command.duration_ms = 800;
    command.intensity = 1.0f;
    expect(controller.startMotion(command, 0), "servo deny starts");

    ControlOutput output;
    for (int step = 1; step <= 20; ++step) {
        output = controller.update(makeFrame(step * 5000), 0.005f);
    }
    expect_near(output.neck_servo.target_angle_deg, 20.0f, 1e-3f, "deny first swing uses positive servo angle");

    for (int step = 21; step <= 60; ++step) {
        output = controller.update(makeFrame(step * 5000), 0.005f);
    }
    expect_near(output.neck_servo.target_angle_deg, -20.0f, 1e-3f, "deny second swing uses negative servo angle");

    for (int step = 61; step <= 200; ++step) {
        output = controller.update(makeFrame(step * 5000), 0.005f);
    }
    expect_near(output.neck_servo.target_angle_deg, 0.0f, 1e-6f, "deny target returns to center");
    expect_near(output.neck_servo.commanded_angle_deg, 0.0f, 0.2f, "deny command settles near center");
    expect(!output.neck_servo.motion_active, "servo deny motion finishes");
}

void test_neck_servo_counterrotates_measured_chassis_yaw() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    const ImuSample yawing_imu{
        {0.0f, 0.0f, 9.81f},
        {0.0f, 0.0f, degreesToRadians(90.0f)},
        true,
    };

    ControlOutput output;
    for (int step = 1; step <= 100; ++step) {
        output = controller.update(makeFrame(step * 5000, {}, yawing_imu), 0.005f);
    }
    expect_near(output.neck_servo.chassis_yaw_deg, 45.0f, 1e-3f, "chassis yaw estimate integrates gyro z");
    expect_near(output.neck_servo.target_angle_deg, -45.0f, 1e-3f, "servo counterrotates chassis yaw");
    expect_near(output.neck_servo.commanded_angle_deg, -45.0f, 1e-3f, "servo command tracks yaw compensation");

    controller.setNeckServoAngle(10.0f);
    output = controller.update(makeFrame(505000), 0.005f);
    expect_near(output.neck_servo.target_angle_deg, 10.0f, 1e-3f, "manual servo angle is relative to the chassis");
}

void test_neck_servo_turn_to_clamps_head_yaw_to_servo_range() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    MotionCommand command;
    command.action = RobotAction::TurnTo;
    command.duration_ms = 1000;
    command.intensity = 1.0f;
    command.head_yaw_rate_dps = 240.0f;
    expect(controller.startMotion(command, 0), "clamped servo turn starts");

    ControlOutput output;
    for (int step = 1; step <= 100; ++step) {
        output = controller.update(makeFrame(step * 10000), 0.01f);
    }
    expect_near(output.neck_servo.head_goal_yaw_deg, 60.0f, 1e-3f, "head yaw command stops at the available servo travel");
    expect_near(output.neck_servo.target_angle_deg, 60.0f, 1e-6f, "servo target clamps to positive angle limit");
}

void test_neck_servo_long_turn_to_holds_positive_travel_limit() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    MotionCommand command;
    command.action = RobotAction::TurnTo;
    command.duration_ms = 2000;
    command.intensity = 1.0f;
    command.head_yaw_rate_dps = 180.0f;
    expect(controller.startMotion(command, 0), "long servo turn starts");

    ControlOutput output;
    for (int step = 1; step <= 110; ++step) {
        output = controller.update(makeFrame(step * 10000), 0.01f);
    }
    expect_near(output.neck_servo.head_goal_yaw_deg, 60.0f, 1e-3f, "long turn goal stops at the servo limit");
    expect_near(output.neck_servo.target_angle_deg, 60.0f, 1e-3f, "long turn does not reverse at the servo limit");

    for (int step = 111; step <= 200; ++step) {
        output = controller.update(makeFrame(step * 10000), 0.01f);
    }
    expect_near(output.neck_servo.target_angle_deg, 60.0f, 1e-3f, "long turn ends at the servo limit");
}

void test_neck_servo_turn_to_uses_room_opened_by_chassis_rotation() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    MotionCommand command;
    command.action = RobotAction::TurnTo;
    command.duration_ms = 1000;
    command.intensity = 1.0f;
    command.head_yaw_rate_dps = 180.0f;
    expect(controller.startMotion(command, 0), "servo turn starts with same-direction chassis rotation");

    const ImuSample yawing_imu{
        {0.0f, 0.0f, 9.81f},
        {0.0f, 0.0f, degreesToRadians(120.0f)},
        true,
    };
    ControlOutput output;
    for (int step = 1; step <= 100; ++step) {
        output = controller.update(makeFrame(step * 10000, {}, yawing_imu), 0.01f);
    }
    expect_near(output.neck_servo.chassis_yaw_deg, 120.0f, 1e-3f, "chassis rotates in the turn direction");
    expect_near(output.neck_servo.head_goal_yaw_deg, 180.0f, 0.2f, "turn integration uses servo room opened by chassis rotation");
    expect_near(output.neck_servo.target_angle_deg, 60.0f, 1e-3f, "same-direction chassis rotation leaves the servo at its positive limit");
}

void test_neck_servo_deny_at_compensated_limit_still_shakes_inward() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    const ImuSample yawing_imu{
        {0.0f, 0.0f, 9.81f},
        {0.0f, 0.0f, degreesToRadians(90.0f)},
        true,
    };
    ControlOutput output;
    for (int step = 1; step <= 200; ++step) {
        output = controller.update(makeFrame(step * 5000, {}, yawing_imu), 0.005f);
    }
    expect_near(output.neck_servo.target_angle_deg, -60.0f, 1e-3f, "chassis rotation saturates yaw compensation");

    MotionCommand command;
    command.action = RobotAction::Deny;
    command.duration_ms = 800;
    command.intensity = 1.0f;
    expect(controller.startMotion(command, 1000000), "deny starts at compensated servo limit");
    for (int step = 1; step <= 20; ++step) {
        output = controller.update(makeFrame(1000000 + step * 5000), 0.005f);
    }
    expect_near(output.neck_servo.target_angle_deg, -40.0f, 1e-3f, "deny at the servo limit still swings inward");
}

void test_neck_servo_safety_override_holds_current_angle() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    MotionCommand command;
    command.action = RobotAction::Deny;
    command.duration_ms = 800;
    command.intensity = 1.0f;
    expect(controller.startMotion(command, 0), "deny starts before edge detection");

    ControlOutput output;
    for (int step = 1; step <= 20; ++step) {
        output = controller.update(makeFrame(step * 5000), 0.005f);
    }
    expect_near(output.neck_servo.commanded_angle_deg, 20.0f, 1e-3f, "deny reaches its first swing before edge detection");

    SensorFrame edge = makeFrame(105000, {}, {{0.0f, 0.0f, 9.81f}, {0.0f, 0.0f, 0.0f}, true}, 300);
    output = controller.update(edge, 0.005f);
    expect_near(output.neck_servo.target_angle_deg, 20.0f, 1e-3f, "edge detection freezes the servo target");
    expect_near(output.neck_servo.commanded_angle_deg, 20.0f, 1e-3f, "edge detection freezes the servo command");
    expect(!output.neck_servo.motion_active, "edge detection cancels the neck gesture");

    const ImuSample yawing_imu{
        {0.0f, 0.0f, 9.81f},
        {0.0f, 0.0f, degreesToRadians(90.0f)},
        true,
    };
    for (int step = 22; step <= 60; ++step) {
        output = controller.update(makeFrame(step * 5000, {}, yawing_imu, 300), 0.005f);
    }
    expect_near(output.neck_servo.target_angle_deg, 20.0f, 1e-3f, "safety override keeps the servo fixed while the chassis yaw estimate changes");
    expect_near(output.neck_servo.commanded_angle_deg, 20.0f, 1e-3f, "safety override keeps the servo output fixed");
}

void test_neck_servo_motion_start_is_rejected_during_safety_override() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    ControlOutput output = controller.update(makeFrame(10000, {}, {{0.0f, 0.0f, 9.81f}, {0.0f, 0.0f, 0.0f}, true}, 300), 0.01f);
    expect(output.tof.override_active, "edge override is active before motion start");

    MotionCommand command;
    command.action = RobotAction::Deny;
    command.duration_ms = 800;
    command.intensity = 1.0f;
    expect(!controller.startMotion(command, 20000), "deny is rejected during edge override");
    command.action = RobotAction::TurnTo;
    command.head_yaw_rate_dps = 60.0f;
    expect(!controller.startMotion(command, 20000), "turn_to is rejected during edge override");

    output = controller.update(makeFrame(30000), 0.01f);
    expect(!output.neck_servo.motion_active, "rejected neck motion does not start");
}

void test_hold_motion_is_accepted_during_edge_latch_and_releases_it() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    MotionCommand approach;
    approach.action = RobotAction::Approach;
    approach.duration_ms = 1000;
    approach.intensity = 1.0f;
    expect(controller.startMotion(approach, 0), "approach starts before edge detection");

    ControlOutput output;
    for (int step = 1; step <= 20; ++step) {
        output = controller.update(makeFrame(step * 10000), 0.01f);
    }
    expect(output.command.active, "approach is active before edge detection");

    output = controller.update(makeFrame(210000, {}, {{0.0f, 0.0f, 9.81f}, {0.0f, 0.0f, 0.0f}, true}, 300), 0.01f);
    expect(output.tof.override_active, "edge override is active");

    MotionCommand hold;
    hold.action = RobotAction::Hold;
    hold.duration_ms = 500;
    hold.intensity = 0.2f;
    expect(controller.startMotion(hold, 220000), "hold is accepted during edge override");

    for (int step = 23; step <= 130; ++step) {
        output = controller.update(makeFrame(step * 10000), 0.01f);
    }
    expect(output.drive_state == DriveState::Ready, "accepted hold releases the edge latch after the surface clears");
}

void test_neck_servo_emergency_stop_holds_current_angle() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    MotionCommand command;
    command.action = RobotAction::Deny;
    command.duration_ms = 800;
    command.intensity = 1.0f;
    expect(controller.startMotion(command, 0), "deny starts before emergency stop");

    ControlOutput output;
    for (int step = 1; step <= 20; ++step) {
        output = controller.update(makeFrame(step * 5000), 0.005f);
    }
    controller.emergencyStop();
    output = controller.update(makeFrame(105000), 0.005f);
    expect_near(output.neck_servo.target_angle_deg, 20.0f, 1e-3f, "emergency stop freezes the servo target");
    expect_near(output.neck_servo.commanded_angle_deg, 20.0f, 1e-3f, "emergency stop freezes the servo command");
    expect(!output.neck_servo.motion_active, "emergency stop cancels the neck gesture");
}

void test_non_neck_primitive_does_not_mark_servo_motion_active() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    MotionCommand command;
    command.action = RobotAction::Nod;
    command.duration_ms = 500;
    expect(controller.startMotion(command, 0), "nod starts");

    const ControlOutput output = controller.update(makeFrame(10000), 0.01f);
    expect(!output.neck_servo.motion_active, "nod does not start a neck servo gesture");
    expect_near(output.neck_servo.target_angle_deg, 0.0f, 1e-6f, "nod leaves the neck servo centered");
}

void test_neck_servo_manual_angle_command_clamps_to_travel_limits() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);

    controller.setNeckServoAngle(120.0f);
    ControlOutput output;
    for (int step = 1; step <= 100; ++step) {
        output = controller.update(makeFrame(step * 10000), 0.01f);
    }
    expect_near(output.neck_servo.target_angle_deg, 60.0f, 1e-6f, "positive manual angle target clamps to servo travel");
    expect_near(output.neck_servo.commanded_angle_deg, 60.0f, 1e-3f, "positive manual angle command clamps to servo travel");

    controller.setNeckServoAngle(-120.0f);
    for (int step = 101; step <= 200; ++step) {
        output = controller.update(makeFrame(step * 10000), 0.01f);
    }
    expect_near(output.neck_servo.target_angle_deg, -60.0f, 1e-6f, "negative manual angle target clamps to servo travel");
    expect_near(output.neck_servo.commanded_angle_deg, -60.0f, 1e-3f, "negative manual angle command clamps to servo travel");
}

void test_neck_servo_reset_returns_output_to_neutral() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    controller.setNeckServoAngle(45.0f);

    ControlOutput output;
    for (int step = 1; step <= 100; ++step) {
        output = controller.update(makeFrame(step * 10000), 0.01f);
    }
    expect_near(output.neck_servo.commanded_angle_deg, 45.0f, 1e-3f, "servo starts away from neutral before reset");

    controller.reset();
    output = controller.update(makeFrame(1010000), 0.01f);
    expect(output.neck_servo.enabled, "reset preserves the configured neck servo enablement");
    expect_near(output.neck_servo.target_angle_deg, 0.0f, 1e-7f, "reset returns servo target to neutral");
    expect_near(output.neck_servo.commanded_angle_deg, 0.0f, 1e-7f, "reset returns servo command to neutral");
    expect_near(output.neck_servo.head_goal_yaw_deg, 0.0f, 1e-7f, "reset clears the head yaw goal");
    expect_near(output.neck_servo.chassis_yaw_deg, 0.0f, 1e-7f, "reset clears the neck chassis yaw estimate");
    expect(!output.neck_servo.motion_active, "reset leaves no neck servo motion active");
}

void test_neck_servo_time_survives_micros_wrap() {
    BodyControllerConfig config = withoutHeadRetentionStartup();
    config.neck_servo.enabled = true;
    BodyController controller(config);
    MotionCommand command;
    command.action = RobotAction::TurnTo;
    command.duration_ms = 1000;
    command.intensity = 1.0f;
    command.head_yaw_rate_dps = 60.0f;
    const std::uint32_t start_us = 0xfffff000U;
    expect(controller.startMotion(command, start_us), "servo turn starts near micros wrap");

    const ControlOutput output = controller.update(makeFrame(0x00001000U), 0.008192f);
    expect_near(output.neck_servo.target_angle_deg, 0.49152f, 1e-3f, "servo primitive elapsed time survives micros wrap");
}

void test_wheel_bench_targets_single_wheel() {
    BodyController controller(withoutHeadRetentionStartup());
    expect(!controller.startWheelBench(4, 1.2f, 500), "wheel bench rejects invalid wheel");
    expect(controller.startWheelBench(2, 1.2f, 500), "wheel bench starts after startup");
    SensorFrame frame = makeFrame(0);
    ControlOutput output = controller.update(frame, 0.01f);

    expect_near(output.target_wheel_speed_rad_s[0], 0.0f, 1e-6f, "wheel bench leaves x-positive stopped");
    expect_near(output.target_wheel_speed_rad_s[1], 0.0f, 1e-6f, "wheel bench leaves x-negative stopped");
    expect_near(output.target_wheel_speed_rad_s[2], 1.2f, 1e-6f, "wheel bench drives selected wheel");
    expect_near(output.target_wheel_speed_rad_s[3], 0.0f, 1e-6f, "wheel bench leaves y-negative stopped");
    expect(output.drive_state == DriveState::WheelBench, "wheel bench state is visible");

    for (int step = 0; step < 50; ++step) {
        output = controller.update(frame, 0.01f);
    }
    expect_near(output.target_wheel_speed_rad_s[2], 0.0f, 1e-6f, "wheel bench expires");

    expect(controller.startWheelBench(2, 99.0f, 100), "wheel bench restarts");
    output = controller.update(frame, 0.01f);
    expect_near(output.target_wheel_speed_rad_s[2], 5.0f, 1e-6f, "wheel bench clamps to speed limit");
}

void test_wheel_bench_timeout_does_not_backdrive_wheel_pair() {
    BodyController controller(withoutHeadRetentionStartup());
    expect(controller.startWheelBench(0, 5.0f, 90), "wheel bench starts for timeout test");

    ControlOutput output;
    WheelArray<float> measured{5.0f, 0.0f, 0.0f, 0.0f};
    for (int step = 1; step <= 9; ++step) {
        output = controller.update(makeFrame(step * 10000, measured), 0.01f);
    }
    measured.fill(0.0f);
    output = controller.update(makeFrame(100000, measured), 0.01f);
    expect(std::fabs(output.target_wheel_speed_rad_s[0]) < 1e-6f, "expired wheel bench does not reverse x-positive wheel");
    expect(std::fabs(output.target_wheel_speed_rad_s[1]) < 1e-6f, "expired wheel bench does not reverse x-negative wheel");
}


void test_wheel_bench_does_not_resume_after_imu_fault() {
    BodyController controller(withoutHeadRetentionStartup());
    expect(controller.startWheelBench(0, 1.2f, 1000), "wheel bench starts before fault");
    SensorFrame valid = makeFrame(0);
    ControlOutput output = controller.update(valid, 0.01f);
    expect_near(output.target_wheel_speed_rad_s[0], 1.2f, 1e-6f, "wheel bench target starts");

    SensorFrame invalid = makeFrame(0);
    invalid.imu.valid = false;
    for (int step = 0; step < 30; ++step) {
        output = controller.update(invalid, 0.01f);
    }
    expect(output.drive_state == DriveState::FaultStopped, "invalid imu stops wheel bench");

    for (int step = 0; step < 30; ++step) {
        output = controller.update(valid, 0.01f);
    }
    expect_near(output.target_wheel_speed_rad_s[0], 0.0f, 1e-6f, "wheel bench does not resume after fault recovery");
}

void test_bringup_report_makes_calibration_result_machine_readable() {
    aida::bringup::BringupResult result;
    result.node = "body";
    result.test = "motor";
    result.index = 0;
    result.wiring = aida::bringup::WiringStatus::kOk;
    result.measured_sign = -1;
    result.configured_sign = 1;
    result.direction = aida::bringup::DirectionStatus::kMismatch;
    result.calibration_key = "kEncoderDirectionSign[0]";
    result.calibration_value = "-1";
    result.detail = "encoder_delta=-214,duty=+0.20";

    char line[256];
    expect(aida::bringup::format_bringup_result(result, line, sizeof(line)), "bringup result formats");
    expect(
        std::string(line) == "BRINGUP_RESULT node=body test=motor index=0 wiring=ok measured_sign=- configured_sign=+ direction=mismatch calibration_key=kEncoderDirectionSign[0] calibration_value=-1 detail=encoder_delta=-214,duty=+0.20",
        "bringup result keeps wiring direction sign and calibration fields"
    );
}

void test_bringup_report_classifies_encoder_sign_and_axis() {
    expect(aida::bringup::sign_from_delta(25, 20) == 1, "positive encoder delta is positive");
    expect(aida::bringup::sign_from_delta(-25, 20) == -1, "negative encoder delta is negative");
    expect(aida::bringup::sign_from_delta(19, 20) == 0, "small encoder delta is inconclusive");
    expect(aida::bringup::wiring_from_delta(20, 20) == aida::bringup::WiringStatus::kOk, "encoder motion proves wiring");
    expect(aida::bringup::direction_from_signs(-1, -1) == aida::bringup::DirectionStatus::kMatch, "matching signs are detected");

    const aida::bringup::AxisSelection selection = aida::bringup::dominant_axis({0.02f, -0.03f, -0.98f}, 0.65f);
    expect(selection.valid, "gravity dominant axis is valid");
    expect(selection.axis == 2, "gravity selects z axis");
    expect(selection.sign == -1, "gravity sign is preserved");
}

void test_bringup_servo_pulse_uses_direction_zero_offset_and_limits() {
    const int positive = aida::bringup::servo_pulse_us_for_angle(30.0f, -60.0f, 60.0f, 1500, 10.0f, 1, 12);
    expect(positive == 1812, "positive servo angle uses positive sign and zero offset");
    const int negative = aida::bringup::servo_pulse_us_for_angle(30.0f, -60.0f, 60.0f, 1500, 10.0f, -1, 12);
    expect(negative == 1212, "negative servo sign reverses positive angle");
    const int clamped = aida::bringup::servo_pulse_us_for_angle(90.0f, -60.0f, 60.0f, 1500, 10.0f, 1, 0);
    expect(clamped == 2100, "servo angle is clamped before conversion");
}

constexpr float kDt = 0.005f;

BodyControllerConfig demoConfig(bool tof_enabled) {
    BodyControllerConfig config;
    config.head_retention_startup_time_s = 0.0f;
    config.head_retention_torque_ramp_s = 0.0f;
    config.head_retention_torque_limit_nm = 0.0f;
    config.head_retention_acceleration_limit_m_s2 = 0.0f;
    config.head_retention_speed_limit_m_s = 0.0f;
    config.head_retention_position_gain_scale = 1.0f;
    config.head_retention_velocity_gain_scale = 1.0f;
    config.head_retention_tilt_gain_scale = 1.0f;
    config.head_retention_tilt_rate_gain_scale = 1.0f;
    config.head_retention_centering_x_gain_m_s_per_rad = 0.0f;
    config.head_retention_centering_y_gain_m_s_per_rad = 0.0f;
    config.tof.enabled = tof_enabled;
    return config;
}

SensorFrame frame(std::uint32_t step, const WheelArray<float>& measured, bool tof_valid) {
    SensorFrame f;
    f.timestamp_us = step * 5000U;
    f.imu = {{0.0f, 0.0f, 9.81f}, {0.0f, 0.0f, 0.0f}, true};
    if (tof_valid) {
        f.tof.fill({55, true});
    } else {
        f.tof.fill({0, false});
    }
    f.wheel_speed_rad_s = measured;
    f.encoders_valid = true;
    return f;
}

// Runs the controller, feeding measured wheel speeds that follow the targets.
ControlOutput runSteps(
    BodyController& controller,
    std::uint32_t& step,
    int count,
    WheelArray<float>& measured,
    bool tof_valid,
    float follow = 1.0f
) {
    ControlOutput output;
    for (int i = 0; i < count; ++i) {
        ++step;
        output = controller.update(frame(step, measured, tof_valid), kDt);
        for (std::size_t index = 0; index < kWheelCount; ++index) {
            measured[index] = output.target_wheel_speed_rad_s[index] * follow;
        }
    }
    return output;
}

void test_default_tof_config_keeps_tof_enabled() {
    TofSafetyConfig config;
    expect(config.enabled, "ToF safety is enabled by default");
    expect(config.invalid_triggers_edge, "invalid ToF stays fail-safe by default");
}

void test_default_tof_enabled_invalid_samples_still_brake() {
    BodyController controller(demoConfig(true));
    std::uint32_t step = 0;
    WheelArray<float> measured{};
    controller.setVelocityCommand({0.5f, 0.0f});
    runSteps(controller, step, 100, measured, true);
    ControlOutput output = runSteps(controller, step, 20, measured, false);
    expect(output.tof.override_active, "default build treats invalid ToF as an edge");
    expect(
        output.drive_state == DriveState::EdgeBraking || output.drive_state == DriveState::EdgeHold,
        "default build brakes on invalid ToF"
    );
    expect(!output.no_tof_bound_latched, "no-ToF guard is inactive in the default build");
}

void test_tof_disabled_invalid_samples_do_not_brake() {
    TofSafety safety(TofSafetyConfig{140, 100, 0.25f, 0.40f, true, false});
    TofArray<TofSample> invalid{};
    invalid.fill({0, false});
    const TofSafetyStatus status = safety.update(invalid, kDt);
    expect(status.state == TofSafetyState::Clear, "disabled ToF safety reports clear");
    expect(!status.edge_detected && !status.override_active, "disabled ToF safety never overrides");

    BodyController controller(demoConfig(false));
    std::uint32_t step = 0;
    WheelArray<float> measured{};
    controller.setVelocityCommand({0.5f, 0.0f});
    const ControlOutput output = runSteps(controller, step, 150, measured, false);
    expect(!output.tof.override_active, "ToF-less mode ignores missing ToF");
    expect(output.drive_state == DriveState::ManualVelocity, "ToF-less mode keeps manual motion");
    expect(output.reference_velocity_m_s.x > 0.02f, "ToF-less mode moves with missing ToF");
    expect(output.target_wheel_speed_rad_s[0] > 0.5f, "ToF-less mode drives wheels with missing ToF");
}

void test_tof_disabled_velocity_is_clamped() {
    BodyController with_tof(demoConfig(true));
    BodyController without_tof(demoConfig(false));
    std::uint32_t step_a = 0;
    std::uint32_t step_b = 0;
    WheelArray<float> measured_a{};
    WheelArray<float> measured_b{};
    with_tof.setVelocityCommand({0.8f, 0.0f});
    without_tof.setVelocityCommand({0.8f, 0.0f});
    const ControlOutput a = runSteps(with_tof, step_a, 400, measured_a, true);
    const ControlOutput b = runSteps(without_tof, step_b, 400, measured_b, false);
    expect(a.reference_velocity_m_s.x > 0.1f, "default build reaches commanded speed");
    expect(
        b.reference_velocity_m_s.x < a.reference_velocity_m_s.x * 0.6f,
        "ToF-less mode clamps commanded speed"
    );
    expect(b.reference_velocity_m_s.x > a.reference_velocity_m_s.x * 0.4f, "ToF-less clamp keeps about half speed");
}

void test_tof_disabled_travel_bound_latches_until_reset() {
    BodyController controller(demoConfig(false));
    std::uint32_t step = 0;
    WheelArray<float> measured{};
    controller.setVelocityCommand({1.0f, 0.0f});
    ControlOutput output;
    bool latched = false;
    for (int i = 0; i < 1200 && !latched; ++i) {
        output = runSteps(controller, step, 1, measured, false);
        latched = output.no_tof_bound_latched;
    }
    expect(latched, "travel bound latches after leaving the allowed radius");
    expect(std::fabs(output.estimated_position_m.x) < 0.25f, "travel bound stops near the configured radius");
    expect(output.drive_state == DriveState::EdgeHold, "latched travel bound reports a hold state");

    output = runSteps(controller, step, 300, measured, false);
    expect(output.no_tof_bound_latched, "travel bound stays latched while command remains");
    expect_near(output.reference_velocity_m_s.x, 0.0f, 0.01f, "latched travel bound holds zero reference");
    expect(output.brake_requested, "latched travel bound requests brake once stopped");

    MotionCommand motion;
    motion.action = RobotAction::Approach;
    motion.duration_ms = 1000;
    expect(!controller.startMotion(motion, step * 5000U), "new motion is rejected while travel bound is latched");

    controller.setVelocityCommand({});
    controller.clearLatchedFaults();
    output = runSteps(controller, step, 5, measured, false);
    expect(!output.no_tof_bound_latched, "RESET releases the travel bound");
    expect(controller.startMotion(motion, step * 5000U), "motion is accepted again after RESET");
}

void test_tof_enabled_travel_bound_is_inactive() {
    BodyController controller(demoConfig(true));
    std::uint32_t step = 0;
    WheelArray<float> measured{};
    controller.setVelocityCommand({1.0f, 0.0f});
    const ControlOutput output = runSteps(controller, step, 1200, measured, true);
    expect(!output.no_tof_bound_latched, "default build has no software travel bound");
    expect(output.estimated_position_m.x > 0.2f, "default build is not limited by the no-ToF radius");
}

void test_tof_disabled_action_duration_is_capped() {
    BodyController controller(demoConfig(false));
    std::uint32_t step = 0;
    WheelArray<float> measured{};
    MotionCommand motion;
    motion.action = RobotAction::Approach;
    motion.duration_ms = 5000;
    expect(controller.startMotion(motion, 0), "long action is accepted");
    ControlOutput output = runSteps(controller, step, 560, measured, false);
    expect(output.motion_active, "action is still active before the cap");
    output = runSteps(controller, step, 60, measured, false);
    expect(!output.motion_active, "action ends at the 3000 ms ToF-less cap");
}

void test_tof_enabled_action_duration_is_not_capped() {
    BodyController controller(demoConfig(true));
    std::uint32_t step = 0;
    WheelArray<float> measured{};
    MotionCommand motion;
    motion.action = RobotAction::Approach;
    motion.duration_ms = 5000;
    expect(controller.startMotion(motion, 0), "long action is accepted");
    const ControlOutput output = runSteps(controller, step, 700, measured, true);
    expect(output.motion_active, "default build keeps the requested 5000 ms duration");
}

using TestFn = void (*)();

void run(const std::string& name, TestFn fn) {
    fn();
    std::cout << "PASS " << name << '\n';
}

}  // namespace

int main() {
    try {
        run("generated constants match ballasted production drive", test_generated_constants_match_ballasted_production_drive);
        run("lqr uses simulation gains and saturation", test_lqr_uses_simulation_gains_and_saturation);
        run("cross drive maps axes to wheel pairs", test_cross_drive_maps_axes_to_wheel_pairs);
        run("differential drive allocates forward and yaw", test_differential_drive_allocates_forward_and_yaw_to_two_wheels);
        run("attitude removes gravity for static tilt", test_attitude_removes_gravity_for_static_tilt);
        run("forward internal mass tilt gets restoring torque", test_forward_internal_mass_tilt_gets_restoring_torque);
        run("tof edge braking has hysteresis", test_tof_edge_braking_has_hysteresis);
        run("invalid tof is fail safe", test_invalid_tof_is_fail_safe);
        run("slip monitor limits traction on accel mismatch", test_slip_monitor_limits_traction_on_accel_mismatch);
        run("motion primitives have expected net motion", test_motion_primitives_have_expected_net_motion);
        run("wheel velocity controller tracks and limits output", test_wheel_velocity_controller_tracks_and_limits_output);
        run("encoder odometry converts counts", test_encoder_odometry_converts_counts_to_output_shaft_speed);
        run("body controller velocity command produces wheel output", test_body_controller_velocity_command_produces_wheel_output);
        run("differential controller drives only two wheel slots", test_differential_controller_drives_only_two_wheel_slots);
        run("differential diagonal command keeps full forward authority", test_differential_diagonal_command_keeps_full_forward_authority);
        run("head retention startup ramps torque and speed", test_head_retention_startup_ramps_torque_and_speed);
        run("head retention release restores operation envelope", test_head_retention_release_restores_operation_envelope);
        run("head retention torque ramp limits startup authority", test_head_retention_torque_ramp_limits_startup_authority);
        run("head retention envelope limits motion after startup", test_head_retention_envelope_limits_motion_after_startup);
        run("head retention reference speed cap allows prompt reverse", test_head_retention_reference_speed_cap_allows_prompt_reverse);
        run("head retention speed limit preserves direction", test_head_retention_speed_limit_preserves_direction);
        run("head retention centering is axis gated", test_head_retention_centering_is_axis_gated);
        run("emergency stop zeroes motors until reset", test_emergency_stop_zeroes_motors_until_reset);
        run("velocity refresh preserves reference acceleration", test_velocity_refresh_preserves_reference_acceleration);
        run("operation limit zero disables post-startup caps", test_operation_limit_zero_disables_post_startup_caps);
        run("body controller uses configured wheel limits", test_body_controller_uses_configured_wheel_limits);
        run("body controller edge overrides manual motion", test_body_controller_edge_overrides_manual_motion);
        run("external wheel override drives differential slots", test_external_wheel_override_drives_differential_slots);
        run("external wheel override never bypasses safety gates", test_external_wheel_override_never_bypasses_safety_gates);
        run("body controller fault stops when imu is lost", test_body_controller_fault_stops_when_imu_is_lost);
        run("zero velocity cancels position memory", test_zero_velocity_cancels_position_memory);
        run("encoder stall fault stops drive", test_encoder_stall_fault_stops_drive);
        run("motion primitive time survives micros wrap", test_motion_primitive_time_survives_micros_wrap);
        run("oscillating primitive returns reference to start", test_oscillating_primitive_returns_reference_to_start);
        run("body firmware wires hal to controller", test_body_firmware_wires_hal_to_controller);
        run("yaw bench commands differential wheel targets", test_yaw_bench_commands_differential_wheel_targets);
        run("turn_to uses configured yaw coupling", test_turn_to_uses_configured_yaw_coupling);
        run("neck servo turn_to replaces wheel yaw when enabled", test_neck_servo_turn_to_replaces_wheel_yaw_when_enabled);
        run("neck servo deny shakes head and returns to center", test_neck_servo_deny_shakes_head_and_returns_to_center);
        run("neck servo counterrotates measured chassis yaw", test_neck_servo_counterrotates_measured_chassis_yaw);
        run("neck servo turn_to clamps head yaw to servo range", test_neck_servo_turn_to_clamps_head_yaw_to_servo_range);
        run("neck servo long turn_to holds positive travel limit", test_neck_servo_long_turn_to_holds_positive_travel_limit);
        run("neck servo turn_to uses room opened by chassis rotation", test_neck_servo_turn_to_uses_room_opened_by_chassis_rotation);
        run("neck servo deny at compensated limit still shakes inward", test_neck_servo_deny_at_compensated_limit_still_shakes_inward);
        run("neck servo safety override holds current angle", test_neck_servo_safety_override_holds_current_angle);
        run("neck servo motion start is rejected during safety override", test_neck_servo_motion_start_is_rejected_during_safety_override);
        run("hold motion is accepted during edge latch and releases it", test_hold_motion_is_accepted_during_edge_latch_and_releases_it);
        run("neck servo emergency stop holds current angle", test_neck_servo_emergency_stop_holds_current_angle);
        run("non-neck primitive does not mark servo motion active", test_non_neck_primitive_does_not_mark_servo_motion_active);
        run("neck servo manual angle command clamps to travel limits", test_neck_servo_manual_angle_command_clamps_to_travel_limits);
        run("neck servo reset returns output to neutral", test_neck_servo_reset_returns_output_to_neutral);
        run("neck servo time survives micros wrap", test_neck_servo_time_survives_micros_wrap);
        run("wheel bench targets single wheel", test_wheel_bench_targets_single_wheel);
        run("wheel bench timeout does not backdrive wheel pair", test_wheel_bench_timeout_does_not_backdrive_wheel_pair);
        run("wheel bench does not resume after imu fault", test_wheel_bench_does_not_resume_after_imu_fault);
        run("bringup report makes calibration result machine readable", test_bringup_report_makes_calibration_result_machine_readable);
        run("bringup report classifies encoder sign and axis", test_bringup_report_classifies_encoder_sign_and_axis);
        run("bringup servo pulse uses direction zero offset and limits", test_bringup_servo_pulse_uses_direction_zero_offset_and_limits);
        run("default tof config keeps tof enabled", test_default_tof_config_keeps_tof_enabled);
        run("default tof enabled invalid samples still brake", test_default_tof_enabled_invalid_samples_still_brake);
        run("tof disabled invalid samples do not brake", test_tof_disabled_invalid_samples_do_not_brake);
        run("tof disabled velocity is clamped", test_tof_disabled_velocity_is_clamped);
        run("tof disabled travel bound latches until reset", test_tof_disabled_travel_bound_latches_until_reset);
        run("tof enabled travel bound is inactive", test_tof_enabled_travel_bound_is_inactive);
        run("tof disabled action duration is capped", test_tof_disabled_action_duration_is_capped);
        run("tof enabled action duration is not capped", test_tof_enabled_action_duration_is_not_capped);
    } catch (const std::exception& error) {
        std::cerr << "FAIL: " << error.what() << '\n';
        return 1;
    }
    return 0;
}
