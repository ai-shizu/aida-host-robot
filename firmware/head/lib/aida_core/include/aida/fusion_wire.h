#pragma once

// Conversion from camera/ToF fusion results to the compact ESP-NOW wire
// summary.  This header is pure C++17 and does not know about the ESP-NOW
// transport; camera_node or a host test passes the payload to encode_packet.

#include <algorithm>
#include <cmath>
#include <cstdint>

#include "aida/camera_tof_fusion.h"
#include "aida/protocol.h"

namespace aida::fusion {

inline std::int16_t centidegrees(float degrees) {
    const float scaled = std::round(degrees * 100.0F);
    return static_cast<std::int16_t>(std::max(-32768.0F, std::min(32767.0F, scaled)));
}

inline std::int16_t millimetres_i16(float mm) {
    const float scaled = std::round(mm);
    return static_cast<std::int16_t>(std::max(-32768.0F, std::min(32767.0F, scaled)));
}

inline std::uint16_t millimetres_u16(float mm) {
    const float scaled = std::round(std::max(0.0F, mm));
    return static_cast<std::uint16_t>(std::min(65535.0F, scaled));
}

inline protocol::FusionTargetPayload fusion_target_payload(
    std::uint16_t frame_id,
    const FaceFusionResult& face,
    const ObstacleSummary& obstacles,
    const EdgeSummary& edges) {
    protocol::FusionTargetPayload payload;
    payload.frame_id = frame_id;
    if (face.range.status == RangeStatus::kOk) {
        payload.flags |= protocol::kFusionFlagRangeValid;
    } else if (face.range.status == RangeStatus::kOutOfTofFov) {
        payload.flags |= protocol::kFusionFlagOutOfTofFov;
    }
    if (obstacles.any) {
        payload.flags |= protocol::kFusionFlagObstaclePresent;
    }
    if (edges.any) {
        payload.flags |= protocol::kFusionFlagTableEdgePresent;
    }
    if (face.goal.edge_in_goal_direction) {
        payload.flags |= protocol::kFusionFlagEdgeInGoalDirection;
    }
    if (face.goal.valid) {
        payload.flags |= protocol::kFusionFlagGoalValid;
    }
    payload.range_status = static_cast<std::uint8_t>(face.range.status);
    payload.bearing_cdeg = centidegrees(face.bearing.azimuth_deg);
    payload.elevation_cdeg = centidegrees(face.bearing.elevation_deg);
    payload.range_mm = millimetres_u16(face.range.median_distance_mm);
    payload.nearest_obstacle_mm = millimetres_u16(obstacles.nearest_distance_mm);
    payload.obstacle_sector_mask = obstacles.sector_mask;
    payload.table_edge_sector_mask = edges.sector_mask;
    payload.goal_forward_mm = millimetres_i16(face.goal.forward_mm);
    payload.goal_left_mm = millimetres_i16(face.goal.left_mm);
    payload.goal_yaw_cdeg = centidegrees(face.goal.yaw_deg);
    payload.valid_zone_count = face.range.valid_zone_count;
    payload.reserved = 0;
    return payload;
}

}  // namespace aida::fusion
