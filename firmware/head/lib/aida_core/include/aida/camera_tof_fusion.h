#pragma once

#include <array>
#include <cstdint>

#include "aida/tof_pose.h"

namespace aida::fusion {

struct Vec3 {
    float x = 0.0F;
    float y = 0.0F;
    float z = 0.0F;
};

struct Bearing {
    // Degrees.  Azimuth positive = robot left; elevation positive = up.
    float azimuth_deg = 0.0F;
    float elevation_deg = 0.0F;
};

struct ZoneIndex {
    int row = -1;
    int col = -1;
};

struct ZoneMatch {
    ZoneIndex zone;
    bool inside_fov = false;
    float horizontal_angle_deg = 0.0F;
    float vertical_angle_deg = 0.0F;
};

struct TofZoneSample {
    std::uint16_t distance_mm = 0;
    std::uint8_t target_status = 0;
};

// Raw sensor frame in VL53L5CX ZoneID order: zone ID increments along a row
// first, exactly as returned by the sensor driver.  The fusion functions apply
// the datasheet's horizontal/vertical receiver-lens flip when converting the
// internal scene-zone row/column to this storage order.
using TofFrame = std::array<TofZoneSample, kTofZoneRows * kTofZoneCols>;

enum class RangeStatus : std::uint8_t {
    kOk = 0,
    kOutOfTofFov = 1,
    kNoValidRange = 2,
};

struct TargetRange {
    RangeStatus status = RangeStatus::kNoValidRange;
    float median_distance_mm = 0.0F;
    std::uint8_t valid_zone_count = 0;
};

struct ObstacleColumn {
    bool present = false;
    float nearest_distance_mm = 0.0F;
    ZoneIndex zone;
};

struct ObstacleSummary {
    std::array<ObstacleColumn, kTofZoneCols> columns{};
    std::uint8_t sector_mask = 0;
    float nearest_distance_mm = 0.0F;
    bool any = false;
};

struct EdgeSummary {
    std::uint8_t sector_mask = 0;
    bool any = false;
    std::uint8_t count = 0;
};

struct FusionGoal {
    bool valid = false;
    bool edge_in_goal_direction = false;
    float forward_mm = 0.0F;
    float left_mm = 0.0F;
    float yaw_deg = 0.0F;
};

struct FaceFusionResult {
    Bearing bearing;
    ZoneMatch match;
    TargetRange range;
    FusionGoal goal;
};

float deg_to_rad(float deg);
float rad_to_deg(float rad);
Vec3 normalized(Vec3 value);
float dot(Vec3 a, Vec3 b);

// Converts a face bounding-box centre in image pixels to a head-frame bearing.
// Pixel coordinates are continuous centres in the usual image frame (u right,
// v down).  The camera image-right direction is robot right (+X CAD).  When
// range_mm is positive, camera lateral parallax is corrected using the camera
// lens-front position; otherwise the camera is approximated as head-centred.
Bearing bearing_from_face_pixel(float u_px,
                                float v_px,
                                std::uint16_t image_width_px,
                                std::uint16_t image_height_px,
                                float range_mm = -1.0F);

Bearing bearing_from_point(Vec3 point_head_mm);
Vec3 direction_from_bearing(Bearing bearing);

// Maps a head-frame bearing to the rolled VL53L5CX zone grid.  If range_mm is
// positive, the bearing is interpreted as a head-centred object direction and
// ToF-origin parallax is corrected.  Otherwise angular pose only is used.
ZoneMatch zone_from_bearing(Bearing bearing, float range_mm = -1.0F);

FaceFusionResult fuse_face_pixel(float u_px,
                                 float v_px,
                                 std::uint16_t image_width_px,
                                 std::uint16_t image_height_px,
                                 const TofFrame& frame,
                                 bool include_neighbour_zones = false);

TargetRange target_range(ZoneMatch match, const TofFrame& frame, bool include_neighbour_zones = false);
bool valid_target_status(std::uint8_t status);

// Expected table distance along a zone centre.  Returns <=0 when that zone
// does not intersect the horizontal table plane in front of the sensor.
float expected_table_distance_mm(int row, int col);

ObstacleSummary obstacle_summary(const TofFrame& frame);
EdgeSummary table_edge_summary(const TofFrame& frame);

// Builds a body-relative goal.  Body axes are +X forward, +Y left.  Positive
// yaw is left/CCW, matching the fusion bearing sign.  If range is valid, the
// goal stops standoff_mm before the measured face.  If the face bearing is
// outside the ToF FoV, the goal is a yaw-only alignment target.
FusionGoal goal_from_face(Bearing bearing,
                          TargetRange range,
                          const EdgeSummary& edges,
                          float standoff_mm = kDefaultPersonStandoffMm);

// Centre azimuth in the head frame for a zone column after applying the
// sensor pose.  Used to determine whether an edge sector lies in the goal
// direction.
float zone_center_head_azimuth_deg(int row, int col);

}  // namespace aida::fusion
