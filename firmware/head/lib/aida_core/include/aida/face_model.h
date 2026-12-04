#pragma once

#include <cstdint>

#include "aida/protocol.h"

namespace aida::face {

struct FaceVisual {
    protocol::FaceState state = protocol::FaceState::kNeutral;
    float eye_openness = 1.0F;
    float eye_curve = 0.0F;
    float mouth_smile = 0.0F;
    float mouth_open = 0.0F;
    float pupil_scale = 1.0F;
    std::uint8_t brightness = 200;
    bool blinking = false;
    float transition_progress = 1.0F;
};

class FaceModel {
public:
    FaceModel();

    void apply_command(const protocol::FaceCommandPayload& command, std::uint32_t now_ms);
    FaceVisual update(std::uint32_t now_ms);
    protocol::FaceState target_state() const;

private:
    struct Pose {
        float eye_openness = 1.0F;
        float eye_curve = 0.0F;
        float mouth_smile = 0.0F;
        float mouth_open = 0.0F;
        float pupil_scale = 1.0F;
        float brightness_scale = 1.0F;
    };

    static Pose pose_for(protocol::FaceState state, std::uint8_t intensity_percent);
    static Pose interpolate(const Pose& from, const Pose& to, float progress);
    Pose current_pose(std::uint32_t now_ms) const;
    void expire_temporary_command(std::uint32_t now_ms);

    Pose start_pose_;
    Pose target_pose_;
    protocol::FaceState target_state_ = protocol::FaceState::kNeutral;
    std::uint32_t command_started_ms_ = 0;
    std::uint16_t transition_ms_ = 0;
    std::uint16_t duration_ms_ = 0;
    std::uint8_t base_brightness_ = 200;
    bool blink_enabled_ = true;
};

protocol::FaceCommandPayload face_command_for_motion_cue(const protocol::MotionCuePayload& cue);

}  // namespace aida::face
