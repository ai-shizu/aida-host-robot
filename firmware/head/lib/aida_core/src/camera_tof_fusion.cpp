#include "aida/camera_tof_fusion.h"

#include <algorithm>
#include <cmath>

namespace aida::fusion {
namespace {

struct SensorAxes {
    Vec3 horizontal;
    Vec3 vertical;
    Vec3 optical;
};

Vec3 cross(Vec3 a, Vec3 b) {
    return {
        a.y * b.z - a.z * b.y,
        a.z * b.x - a.x * b.z,
        a.x * b.y - a.y * b.x,
    };
}

Vec3 add(Vec3 a, Vec3 b) {
    return {a.x + b.x, a.y + b.y, a.z + b.z};
}

Vec3 scale(Vec3 value, float factor) {
    return {value.x * factor, value.y * factor, value.z * factor};
}

SensorAxes sensor_axes() {
    const float tilt = deg_to_rad(kTofTiltDownDeg);
    const float yaw = deg_to_rad(kTofYawLeftDeg);
    const float roll = deg_to_rad(kTofRollDeg);

    SensorAxes axes;
    axes.optical = normalized(Vec3{
        -std::sin(yaw) * std::cos(tilt),
        -std::cos(yaw) * std::cos(tilt),
        -std::sin(tilt),
    });
    Vec3 horizontal0 = normalized(Vec3{std::cos(yaw), -std::sin(yaw), 0.0F});
    Vec3 vertical0 = normalized(cross(axes.optical, horizontal0));
    if (vertical0.z < 0.0F) {
        vertical0 = scale(vertical0, -1.0F);
    }
    // The Pololu carrier's long board axis is the VL53L5CX zone-vertical
    // axis.  Its short board axis is the receiver-to-emitter horizontal axis.
    // In the device top view, horizontal x vertical points along the outward
    // optical axis.  The CAD carrier basis has long x short = optical, so
    // with +short as receiver-to-emitter the device-up vertical axis is -long.
    const Vec3 long_axis = normalized(add(scale(horizontal0, std::cos(roll)), scale(vertical0, std::sin(roll))));
    const Vec3 short_axis = normalized(add(scale(horizontal0, -std::sin(roll)), scale(vertical0, std::cos(roll))));
    axes.horizontal = short_axis;
    axes.vertical = scale(long_axis, -1.0F);
    return axes;
}

std::size_t raw_zone_index(int scene_row, int scene_col) {
    // ST DS13754 zone IDs increment along a row first in the physical device
    // view.  The receiver lens flips the captured image horizontally and
    // vertically, so the scene angular indices used by the fusion math map to
    // the opposite raw row and column.
    const int raw_row = static_cast<int>(kTofZoneRows - 1) - scene_row;
    const int raw_col = static_cast<int>(kTofZoneCols - 1) - scene_col;
    return static_cast<std::size_t>(raw_row) * kTofZoneCols + static_cast<std::size_t>(raw_col);
}

const TofZoneSample& scene_zone_sample(const TofFrame& frame, int scene_row, int scene_col) {
    return frame[raw_zone_index(scene_row, scene_col)];
}

int scene_bottom_row() {
    // Row 0 is negative sensor-vertical angle and row 7 positive.  With the
    // verified -60 deg carrier roll the corrected positive vertical axis
    // points upward in the head frame, so the physically lowest scene row is
    // row 0.  Keep the sign test instead of hard-coding so the formula stays
    // meaningful if the mounting roll is revisited.
    return sensor_axes().vertical.z >= 0.0F ? 0 : static_cast<int>(kTofZoneRows - 1);
}

Vec3 camera_center() {
    return {kCameraCenterXmm, kCameraLensFrontYmm, kCameraCenterZmm};
}

Vec3 zone_direction(float horizontal_angle_deg, float vertical_angle_deg) {
    const SensorAxes axes = sensor_axes();
    const float ah = deg_to_rad(horizontal_angle_deg);
    const float av = deg_to_rad(vertical_angle_deg);
    return normalized(add(add(
        scale(axes.optical, std::cos(ah) * std::cos(av)),
        scale(axes.horizontal, std::sin(ah) * std::cos(av))),
        scale(axes.vertical, std::sin(av))));
}

float zone_center_angle(int index) {
    return -kTofFovHalfDeg + (static_cast<float>(index) + 0.5F) * kTofZoneStepDeg;
}

int zone_index_from_angle(float angle_deg) {
    return static_cast<int>(std::floor((angle_deg + kTofFovHalfDeg) / kTofZoneStepDeg));
}

bool finite_positive(float value) {
    return std::isfinite(value) && value > 0.0F;
}

float angular_difference_abs(float a_deg, float b_deg) {
    float diff = std::fmod(a_deg - b_deg + 540.0F, 360.0F) - 180.0F;
    return std::fabs(diff);
}

}  // namespace

float deg_to_rad(float deg) {
    return deg * 0.017453292519943295769F;
}

float rad_to_deg(float rad) {
    return rad * 57.295779513082320876F;
}

float dot(Vec3 a, Vec3 b) {
    return a.x * b.x + a.y * b.y + a.z * b.z;
}

Vec3 normalized(Vec3 value) {
    const float length = std::sqrt(dot(value, value));
    if (!(length > 0.0F) || !std::isfinite(length)) {
        return {};
    }
    return scale(value, 1.0F / length);
}

Bearing bearing_from_point(Vec3 point_head_mm) {
    const float horizontal = std::sqrt(point_head_mm.x * point_head_mm.x + point_head_mm.y * point_head_mm.y);
    Bearing bearing;
    bearing.azimuth_deg = rad_to_deg(std::atan2(-point_head_mm.x, -point_head_mm.y));
    bearing.elevation_deg = rad_to_deg(std::atan2(point_head_mm.z, horizontal));
    return bearing;
}

Vec3 direction_from_bearing(Bearing bearing) {
    const float az = deg_to_rad(bearing.azimuth_deg);
    const float el = deg_to_rad(bearing.elevation_deg);
    return normalized(Vec3{
        -std::cos(el) * std::sin(az),
        -std::cos(el) * std::cos(az),
        std::sin(el),
    });
}

Bearing bearing_from_face_pixel(float u_px,
                                float v_px,
                                std::uint16_t image_width_px,
                                std::uint16_t image_height_px,
                                float range_mm) {
    if (image_width_px == 0 || image_height_px == 0) {
        return {};
    }
    const float cx = 0.5F * static_cast<float>(image_width_px - 1);
    const float cy = 0.5F * static_cast<float>(image_height_px - 1);
    const float tan_h = std::tan(deg_to_rad(kCameraNominalHorizontalFovDeg * 0.5F));
    const float tan_v = std::tan(deg_to_rad(kCameraNominalVerticalFovDeg * 0.5F));
    const float right = ((u_px - cx) / cx) * tan_h;
    const float up = ((cy - v_px) / cy) * tan_v;
    const Vec3 direction = normalized(Vec3{right, -1.0F, up});

    if (!finite_positive(range_mm)) {
        return bearing_from_point(direction);
    }
    const Vec3 point = add(camera_center(), scale(direction, range_mm));
    return bearing_from_point(point);
}

ZoneMatch zone_from_bearing(Bearing bearing, float range_mm) {
    Vec3 direction = direction_from_bearing(bearing);
    if (finite_positive(range_mm)) {
        const Vec3 object_point = scale(direction, range_mm);
        direction = normalized(Vec3{
            object_point.x - kTofReceiverCenterXmm,
            object_point.y - kTofReceiverCenterYmm,
            object_point.z - kTofReceiverCenterZmm,
        });
    }

    const SensorAxes axes = sensor_axes();
    const float optical_component = dot(direction, axes.optical);
    const float horizontal_component = dot(direction, axes.horizontal);
    const float vertical_component = dot(direction, axes.vertical);

    ZoneMatch match;
    match.horizontal_angle_deg = rad_to_deg(std::atan2(horizontal_component, optical_component));
    match.vertical_angle_deg = rad_to_deg(std::asin(std::max(-1.0F, std::min(1.0F, vertical_component))));
    match.zone.col = zone_index_from_angle(match.horizontal_angle_deg);
    match.zone.row = zone_index_from_angle(match.vertical_angle_deg);
    match.inside_fov = match.zone.row >= 0 && match.zone.row < kTofZoneRows &&
                       match.zone.col >= 0 && match.zone.col < kTofZoneCols;
    return match;
}

bool valid_target_status(std::uint8_t status) {
    return status == kTofValidStatusA || status == kTofValidStatusB;
}

TargetRange target_range(ZoneMatch match, const TofFrame& frame, bool include_neighbour_zones) {
    TargetRange result;
    if (!match.inside_fov) {
        result.status = RangeStatus::kOutOfTofFov;
        return result;
    }

    std::array<float, 9> distances{};
    std::size_t count = 0;
    const int radius = include_neighbour_zones ? 1 : 0;
    for (int row = match.zone.row - radius; row <= match.zone.row + radius; ++row) {
        for (int col = match.zone.col - radius; col <= match.zone.col + radius; ++col) {
            if (row < 0 || row >= kTofZoneRows || col < 0 || col >= kTofZoneCols) {
                continue;
            }
            const TofZoneSample& sample = scene_zone_sample(frame, row, col);
            if (sample.distance_mm > 0 && valid_target_status(sample.target_status)) {
                distances[count++] = static_cast<float>(sample.distance_mm);
            }
        }
    }
    if (count == 0) {
        result.status = RangeStatus::kNoValidRange;
        return result;
    }
    std::sort(distances.begin(), distances.begin() + static_cast<std::ptrdiff_t>(count));
    if ((count % 2U) == 0U) {
        result.median_distance_mm = 0.5F * (distances[count / 2U - 1U] + distances[count / 2U]);
    } else {
        result.median_distance_mm = distances[count / 2U];
    }
    result.valid_zone_count = static_cast<std::uint8_t>(count);
    result.status = RangeStatus::kOk;
    return result;
}

FaceFusionResult fuse_face_pixel(float u_px,
                                 float v_px,
                                 std::uint16_t image_width_px,
                                 std::uint16_t image_height_px,
                                 const TofFrame& frame,
                                 bool include_neighbour_zones) {
    FaceFusionResult result;
    result.bearing = bearing_from_face_pixel(u_px, v_px, image_width_px, image_height_px);
    result.match = zone_from_bearing(result.bearing);
    result.range = target_range(result.match, frame, include_neighbour_zones);

    if (result.range.status == RangeStatus::kOk) {
        // Re-run the geometric chain once with the measured range so camera
        // and ToF lateral parallax are both represented.  This one-pass update
        // avoids an iterative solver and is sufficient for the small offsets.
        result.bearing = bearing_from_face_pixel(
            u_px, v_px, image_width_px, image_height_px, result.range.median_distance_mm);
        result.match = zone_from_bearing(result.bearing, result.range.median_distance_mm);
        result.range = target_range(result.match, frame, include_neighbour_zones);
    }

    result.goal = goal_from_face(result.bearing, result.range, table_edge_summary(frame));
    return result;
}

float expected_table_distance_mm(int row, int col) {
    if (row < 0 || row >= kTofZoneRows || col < 0 || col >= kTofZoneCols) {
        return -1.0F;
    }
    const Vec3 direction = zone_direction(zone_center_angle(col), zone_center_angle(row));
    if (direction.z >= -1e-5F) {
        return -1.0F;
    }
    return (kTablePlaneZmm - kTofReceiverCenterZmm) / direction.z;
}

ObstacleSummary obstacle_summary(const TofFrame& frame) {
    ObstacleSummary summary;
    summary.nearest_distance_mm = 0.0F;
    for (int col = 0; col < kTofZoneCols; ++col) {
        ObstacleColumn best;
        for (int row = 0; row < kTofZoneRows; ++row) {
            const TofZoneSample& sample = scene_zone_sample(frame, row, col);
            if (sample.distance_mm == 0 || !valid_target_status(sample.target_status)) {
                continue;
            }
            const float expected_table_mm = expected_table_distance_mm(row, col);
            const bool is_table = expected_table_mm > 0.0F &&
                std::fabs(static_cast<float>(sample.distance_mm) - expected_table_mm) <= kTableConsistencyToleranceMm;
            if (is_table) {
                continue;
            }
            const bool obstacle = expected_table_mm <= 0.0F ||
                static_cast<float>(sample.distance_mm) < expected_table_mm - kTableConsistencyToleranceMm;
            if (!obstacle) {
                continue;
            }
            if (!best.present || static_cast<float>(sample.distance_mm) < best.nearest_distance_mm) {
                best.present = true;
                best.nearest_distance_mm = static_cast<float>(sample.distance_mm);
                best.zone = {row, col};
            }
        }
        summary.columns[static_cast<std::size_t>(col)] = best;
        if (best.present) {
            summary.sector_mask = static_cast<std::uint8_t>(summary.sector_mask | (1U << col));
            if (!summary.any || best.nearest_distance_mm < summary.nearest_distance_mm) {
                summary.nearest_distance_mm = best.nearest_distance_mm;
            }
            summary.any = true;
        }
    }
    return summary;
}

EdgeSummary table_edge_summary(const TofFrame& frame) {
    EdgeSummary summary;
    const int kBottomRow = scene_bottom_row();
    for (int col = 0; col < kTofZoneCols; ++col) {
        const TofZoneSample& sample = scene_zone_sample(frame, kBottomRow, col);
        const float expected_table_mm = expected_table_distance_mm(kBottomRow, col);
        if (expected_table_mm <= 0.0F) {
            continue;
        }
        const bool valid = sample.distance_mm > 0 && valid_target_status(sample.target_status);
        const bool too_far = valid && static_cast<float>(sample.distance_mm) >
            expected_table_mm + kTableConsistencyToleranceMm;
        if (!valid || too_far) {
            summary.sector_mask = static_cast<std::uint8_t>(summary.sector_mask | (1U << col));
            ++summary.count;
        }
    }
    summary.any = summary.count != 0;
    return summary;
}

float zone_center_head_azimuth_deg(int row, int col) {
    const Vec3 direction = zone_direction(zone_center_angle(col), zone_center_angle(row));
    return rad_to_deg(std::atan2(-direction.x, -direction.y));
}

FusionGoal goal_from_face(Bearing bearing,
                          TargetRange range,
                          const EdgeSummary& edges,
                          float standoff_mm) {
    FusionGoal goal;
    goal.yaw_deg = bearing.azimuth_deg;

    float travel_mm = 0.0F;
    if (range.status == RangeStatus::kOk) {
        travel_mm = std::max(0.0F, range.median_distance_mm - standoff_mm);
        goal.valid = true;
    } else if (range.status == RangeStatus::kOutOfTofFov) {
        // Turn in place first; a later frame can range the target once it is
        // inside the ToF FoV.
        travel_mm = 0.0F;
        goal.valid = true;
    } else {
        return goal;
    }

    const float az = deg_to_rad(bearing.azimuth_deg);
    goal.forward_mm = travel_mm * std::cos(az);
    goal.left_mm = travel_mm * std::sin(az);

    if (edges.any && goal.forward_mm > 1.0F) {
        for (int col = 0; col < kTofZoneCols; ++col) {
            if ((edges.sector_mask & (1U << col)) == 0) {
                continue;
            }
            const float sector_azimuth = zone_center_head_azimuth_deg(scene_bottom_row(), col);
            if (angular_difference_abs(sector_azimuth, bearing.azimuth_deg) <= kGoalDirectionMatchDeg) {
                goal.edge_in_goal_direction = true;
                goal.valid = false;
                break;
            }
        }
    }
    return goal;
}

}  // namespace aida::fusion
