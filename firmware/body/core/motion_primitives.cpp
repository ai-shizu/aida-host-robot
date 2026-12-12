#include "motion_primitives.h"

#include <array>
#include <cmath>

namespace aida::body {
namespace {

enum class PrimitiveShape {
    Hold,
    Transport,
    Oscillate,
    Joy,
    Turn,
};

struct PrimitiveSpec {
    PrimitiveShape shape;
    Vec2 direction;
    float amplitude;
    float cycles;
    float harmonic_amplitude;
    float harmonic_cycles;
    float default_yaw_rate_dps;
};

constexpr std::array<PrimitiveSpec, 8> kSpecs{{
    {PrimitiveShape::Hold, {0.0f, 0.0f}, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f},
    {PrimitiveShape::Transport, {1.0f, 0.0f}, 0.15f, 0.0f, 0.0f, 0.0f, 0.0f},
    {PrimitiveShape::Turn, {0.0f, 0.0f}, 0.0f, 0.0f, 0.0f, 0.0f, kDefaultTurnYawRateDps},
    {PrimitiveShape::Transport, {-1.0f, 0.0f}, 0.24f, 0.0f, 0.0f, 0.0f, 0.0f},
    {PrimitiveShape::Oscillate, {1.0f, 0.0f}, 0.18f, 2.0f, 0.0f, 0.0f, 0.0f},
    {PrimitiveShape::Oscillate, {0.0f, 1.0f}, 0.16f, 2.0f, 0.0f, 0.0f, 0.0f},
    {PrimitiveShape::Joy, {1.0f, 0.0f}, 0.12f, 3.0f, 0.05f, 9.0f, 0.0f},
    {PrimitiveShape::Transport, {1.0f, 0.0f}, 0.18f, 0.0f, 0.0f, 0.0f, 0.0f},
}};

const PrimitiveSpec& specFor(RobotAction action) {
    return kSpecs[static_cast<std::size_t>(action)];
}

}  // namespace

bool motionPrimitiveReturnsToOrigin(RobotAction action) {
    const PrimitiveShape shape = specFor(action).shape;
    return shape == PrimitiveShape::Oscillate || shape == PrimitiveShape::Joy;
}

bool MotionPrimitiveSequencer::start(const MotionCommand& command, std::uint32_t now_us) {
    if (command.duration_ms == 0 || command.duration_ms > 5000) {
        return false;
    }
    command_ = command;
    command_.intensity = clamp(command_.intensity, 0.0f, 1.0f);
    start_time_us_ = now_us;
    active_ = true;
    return true;
}

void MotionPrimitiveSequencer::stop() {
    active_ = false;
}

PrimitiveOutput MotionPrimitiveSequencer::sample(std::uint32_t now_us) {
    if (!active_) {
        return {};
    }

    const std::uint32_t elapsed_us = now_us - start_time_us_;
    const std::uint32_t duration_us = command_.duration_ms * 1000U;
    if (elapsed_us >= duration_us) {
        active_ = false;
        PrimitiveOutput output;
        output.finished = true;
        return output;
    }

    const PrimitiveSpec& spec = specFor(command_.action);
    const float u = static_cast<float>(elapsed_us) / static_cast<float>(duration_us);
    const float commanded_amplitude = norm(command_.linear);
    const float default_amplitude = spec.amplitude * clamp(command_.intensity, 0.15f, 1.0f);
    const float amplitude = commanded_amplitude > 0.001f ? commanded_amplitude : default_amplitude;
    const Vec2 direction = commanded_amplitude > 0.001f ? command_.linear / commanded_amplitude : spec.direction;

    Vec2 normalized_velocity{};
    float yaw_rate_dps = 0.0f;
    switch (spec.shape) {
        case PrimitiveShape::Hold:
            break;
        case PrimitiveShape::Transport:
            normalized_velocity = direction * (amplitude * std::sin(kPi * u));
            break;
        case PrimitiveShape::Oscillate:
            normalized_velocity = direction * (amplitude * std::sin(2.0f * kPi * spec.cycles * u));
            break;
        case PrimitiveShape::Joy: {
            const float fundamental = amplitude * std::sin(2.0f * kPi * spec.cycles * u);
            const float harmonic = spec.harmonic_amplitude * clamp(command_.intensity, 0.15f, 1.0f)
                * std::sin(2.0f * kPi * spec.harmonic_cycles * u);
            normalized_velocity = direction * (fundamental + harmonic);
            break;
        }
        case PrimitiveShape::Turn:
            yaw_rate_dps = command_.head_yaw_rate_dps != 0.0f
                ? command_.head_yaw_rate_dps
                : spec.default_yaw_rate_dps * clamp(command_.intensity, 0.15f, 1.0f);
            break;
    }

    return {normalized_velocity, yaw_rate_dps, true, false};
}

}  // namespace aida::body
