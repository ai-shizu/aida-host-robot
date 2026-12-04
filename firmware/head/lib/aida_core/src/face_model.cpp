#include "aida/face_model.h"

#include <algorithm>
#include <cmath>

namespace aida::face {
namespace {

constexpr std::uint32_t kBlinkIntervalMs = 4200;
constexpr std::uint32_t kBlinkDurationMs = 140;
constexpr std::uint32_t kBlinkOffsetMs = 2200;
constexpr float kBlinkMinimumOpenness = 0.05F;
constexpr std::uint16_t kExpiryTransitionMs = 250;

struct ExpressionSpec {
    float eye_openness;
    float eye_curve;
    float mouth_smile;
    float mouth_open;
    float pupil_scale;
    float brightness_scale;
};

constexpr ExpressionSpec kNeutral{1.0F, 0.0F, 0.0F, 0.0F, 1.0F, 1.0F};
constexpr ExpressionSpec kExpressionSpecs[] = {
    kNeutral,
    {0.85F, 1.0F, 0.9F, 0.25F, 1.0F, 1.0F},
    {1.0F, -0.15F, 0.15F, 0.05F, 1.15F, 1.0F},
    {0.78F, -0.65F, -0.7F, 0.08F, 0.9F, 0.9F},
    {0.38F, 0.0F, -0.1F, 0.0F, 0.85F, 0.55F},
};

float lerp(float from, float to, float progress) {
    return from + (to - from) * progress;
}

float clamp01(float value) {
    return std::max(0.0F, std::min(1.0F, value));
}

float blink_closure(std::uint32_t now_ms) {
    const std::uint32_t phase = (now_ms + kBlinkOffsetMs) % kBlinkIntervalMs;
    if (phase >= kBlinkDurationMs) {
        return 0.0F;
    }
    const float half_duration = static_cast<float>(kBlinkDurationMs) * 0.5F;
    if (phase < kBlinkDurationMs / 2) {
        return static_cast<float>(phase) / half_duration;
    }
    return static_cast<float>(kBlinkDurationMs - phase) / half_duration;
}

}  // namespace

FaceModel::FaceModel()
    : start_pose_(pose_for(protocol::FaceState::kNeutral, 100)),
      target_pose_(pose_for(protocol::FaceState::kNeutral, 100)) {}

FaceModel::Pose FaceModel::pose_for(protocol::FaceState state, std::uint8_t intensity_percent) {
    const std::size_t index = static_cast<std::size_t>(state);
    const ExpressionSpec& spec = kExpressionSpecs[index];
    const float intensity = static_cast<float>(intensity_percent) / 100.0F;
    Pose pose;
    pose.eye_openness = lerp(kNeutral.eye_openness, spec.eye_openness, intensity);
    pose.eye_curve = lerp(kNeutral.eye_curve, spec.eye_curve, intensity);
    pose.mouth_smile = lerp(kNeutral.mouth_smile, spec.mouth_smile, intensity);
    pose.mouth_open = lerp(kNeutral.mouth_open, spec.mouth_open, intensity);
    pose.pupil_scale = lerp(kNeutral.pupil_scale, spec.pupil_scale, intensity);
    pose.brightness_scale = lerp(kNeutral.brightness_scale, spec.brightness_scale, intensity);
    return pose;
}

FaceModel::Pose FaceModel::interpolate(const Pose& from, const Pose& to, float progress) {
    const float clamped = clamp01(progress);
    Pose pose;
    pose.eye_openness = lerp(from.eye_openness, to.eye_openness, clamped);
    pose.eye_curve = lerp(from.eye_curve, to.eye_curve, clamped);
    pose.mouth_smile = lerp(from.mouth_smile, to.mouth_smile, clamped);
    pose.mouth_open = lerp(from.mouth_open, to.mouth_open, clamped);
    pose.pupil_scale = lerp(from.pupil_scale, to.pupil_scale, clamped);
    pose.brightness_scale = lerp(from.brightness_scale, to.brightness_scale, clamped);
    return pose;
}

FaceModel::Pose FaceModel::current_pose(std::uint32_t now_ms) const {
    if (transition_ms_ == 0) {
        return target_pose_;
    }
    const std::uint32_t elapsed = now_ms - command_started_ms_;
    const float progress = static_cast<float>(elapsed) / static_cast<float>(transition_ms_);
    return interpolate(start_pose_, target_pose_, progress);
}

void FaceModel::expire_temporary_command(std::uint32_t now_ms) {
    if (duration_ms_ == 0 || static_cast<std::uint32_t>(now_ms - command_started_ms_) < duration_ms_ ||
        target_state_ == protocol::FaceState::kNeutral) {
        return;
    }

    start_pose_ = current_pose(now_ms);
    target_pose_ = pose_for(protocol::FaceState::kNeutral, 100);
    target_state_ = protocol::FaceState::kNeutral;
    command_started_ms_ = now_ms;
    transition_ms_ = kExpiryTransitionMs;
    duration_ms_ = 0;
}

void FaceModel::apply_command(const protocol::FaceCommandPayload& command, std::uint32_t now_ms) {
    start_pose_ = current_pose(now_ms);
    target_pose_ = pose_for(command.state, command.intensity_percent);
    target_state_ = command.state;
    command_started_ms_ = now_ms;
    transition_ms_ = command.transition_ms;
    duration_ms_ = command.duration_ms;
    base_brightness_ = command.brightness;
    blink_enabled_ = command.blink_enabled;
}

FaceVisual FaceModel::update(std::uint32_t now_ms) {
    expire_temporary_command(now_ms);

    const Pose pose = current_pose(now_ms);
    float progress = 1.0F;
    if (transition_ms_ != 0) {
        progress = clamp01(static_cast<float>(now_ms - command_started_ms_) /
                           static_cast<float>(transition_ms_));
    }

    float openness = pose.eye_openness;
    bool blinking = false;
    if (blink_enabled_) {
        const float closure = blink_closure(now_ms);
        blinking = closure > 0.05F;
        openness *= 1.0F - (1.0F - kBlinkMinimumOpenness) * closure;
    }

    const float scaled_brightness = static_cast<float>(base_brightness_) * pose.brightness_scale;
    FaceVisual visual;
    visual.state = target_state_;
    visual.eye_openness = clamp01(openness);
    visual.eye_curve = std::max(-1.0F, std::min(1.0F, pose.eye_curve));
    visual.mouth_smile = std::max(-1.0F, std::min(1.0F, pose.mouth_smile));
    visual.mouth_open = clamp01(pose.mouth_open);
    visual.pupil_scale = std::max(0.5F, std::min(1.5F, pose.pupil_scale));
    visual.brightness = static_cast<std::uint8_t>(std::lround(std::max(0.0F, std::min(255.0F, scaled_brightness))));
    visual.blinking = blinking;
    visual.transition_progress = progress;
    return visual;
}

protocol::FaceState FaceModel::target_state() const {
    return target_state_;
}

protocol::FaceCommandPayload face_command_for_motion_cue(const protocol::MotionCuePayload& cue) {
    protocol::FaceCommandPayload command;
    command.command_id = cue.command_id;
    command.intensity_percent = cue.intensity_percent;
    command.duration_ms = cue.duration_ms;
    command.transition_ms = 160;
    command.brightness = 200;
    command.blink_enabled = true;

    switch (cue.cue) {
        case protocol::MotionCue::kNod:
        case protocol::MotionCue::kJoy:
            command.state = protocol::FaceState::kHappy;
            break;
        case protocol::MotionCue::kPrompt:
            command.state = protocol::FaceState::kAttentive;
            break;
        case protocol::MotionCue::kDeny:
        case protocol::MotionCue::kRetreat:
            command.state = protocol::FaceState::kConcerned;
            break;
    }
    return command;
}

}  // namespace aida::face
