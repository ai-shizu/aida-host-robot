// Host unit tests for camera x ToF fusion math. Plain C++ (no Unity), in the
// same style as test_head_audio, so `make -C firmware/head test-fusion` works
// without PlatformIO.

#include <cmath>
#include <cstdio>

#include "aida/camera_tof_fusion.h"
#include "aida/fusion_wire.h"
#include "aida/protocol.h"

using namespace aida::fusion;
using namespace aida::protocol;

namespace {

int g_failures = 0;
int g_checks = 0;
const char* g_current = "";

#define CHECK(condition)                                                                      \
    do {                                                                                      \
        ++g_checks;                                                                           \
        if (!(condition)) {                                                                   \
            ++g_failures;                                                                     \
            std::printf("  FAIL %s:%d [%s] %s\n", __FILE__, __LINE__, g_current, #condition); \
        }                                                                                     \
    } while (0)

#define CHECK_NEAR(actual, expected, tolerance)                                                  \
    do {                                                                                         \
        ++g_checks;                                                                                \
        const float a_ = static_cast<float>(actual);                                               \
        const float e_ = static_cast<float>(expected);                                             \
        if (std::fabs(a_ - e_) > static_cast<float>(tolerance)) {                                  \
            ++g_failures;                                                                          \
            std::printf("  FAIL %s:%d [%s] %s=%f expected %f±%f\n", __FILE__, __LINE__, g_current, \
                        #actual, a_, e_, static_cast<float>(tolerance));                           \
        }                                                                                          \
    } while (0)

// Write a scene-zone row/col into raw VL53L5CX ZoneID storage.  The receiver
// lens flips both axes, so scene indices are reversed in the sensor frame.
constexpr std::size_t zi(int row, int col) {
    return static_cast<std::size_t>(kTofZoneRows - 1 - row) * kTofZoneCols +
           static_cast<std::size_t>(kTofZoneCols - 1 - col);
}

TofFrame flat_table_frame() {
    TofFrame frame{};
    for (int row = 0; row < kTofZoneRows; ++row) {
        for (int col = 0; col < kTofZoneCols; ++col) {
            const float expected = expected_table_distance_mm(row, col);
            if (expected > 0.0F) {
                frame[zi(row, col)] = {static_cast<std::uint16_t>(expected + 0.5F), kTofValidStatusA};
            }
        }
    }
    return frame;
}

void test_bearing_center_and_signs() {
    const float cx = 0.5F * (kCameraNominalWidthPx - 1);
    const float cy = 0.5F * (kCameraNominalHeightPx - 1);
    const Bearing center = bearing_from_face_pixel(cx, cy, kCameraNominalWidthPx, kCameraNominalHeightPx);
    CHECK_NEAR(center.azimuth_deg, 0.0F, 1e-3F);
    CHECK_NEAR(center.elevation_deg, 0.0F, 1e-3F);

    const Bearing image_right = bearing_from_face_pixel(
        static_cast<float>(kCameraNominalWidthPx - 1), cy, kCameraNominalWidthPx, kCameraNominalHeightPx);
    const Bearing image_left = bearing_from_face_pixel(
        0.0F, cy, kCameraNominalWidthPx, kCameraNominalHeightPx);
    CHECK_NEAR(image_right.azimuth_deg, -62.5F, 0.05F);
    CHECK_NEAR(image_left.azimuth_deg, 62.5F, 0.05F);

    const Bearing image_up = bearing_from_face_pixel(
        cx, 0.0F, kCameraNominalWidthPx, kCameraNominalHeightPx);
    const Bearing image_down = bearing_from_face_pixel(
        cx, static_cast<float>(kCameraNominalHeightPx - 1), kCameraNominalWidthPx, kCameraNominalHeightPx);
    CHECK(image_up.elevation_deg > 55.0F);
    CHECK(image_down.elevation_deg < -55.0F);
}

void test_camera_parallax_is_range_dependent() {
    const float cx = 0.5F * (kCameraNominalWidthPx - 1);
    const float cy = 0.5F * (kCameraNominalHeightPx - 1);
    const Bearing no_range = bearing_from_face_pixel(cx, cy, kCameraNominalWidthPx, kCameraNominalHeightPx);
    const Bearing corrected = bearing_from_face_pixel(cx, cy, kCameraNominalWidthPx, kCameraNominalHeightPx, 500.0F);
    CHECK_NEAR(no_range.azimuth_deg, 0.0F, 1e-3F);
    // The camera is 8 mm to robot right.  A point on its centre ray at 500 mm
    // is therefore slightly right of the head centreline (negative azimuth).
    // The camera lens is also 41.2 mm ahead of the head origin, so the angle is
    // atan2(-8, 541.2), not atan2(-8, 500).
    CHECK_NEAR(corrected.azimuth_deg, -0.8469F, 0.03F);
    CHECK(corrected.elevation_deg > 0.0F);
}

void test_zone_mapping_pose_and_out_of_fov() {
    const ZoneMatch straight = zone_from_bearing({0.0F, 0.0F});
    CHECK(straight.inside_fov);
    CHECK(straight.zone.row == 5);
    CHECK(straight.zone.col == 5);
    CHECK_NEAR(straight.horizontal_angle_deg, 6.591F, 0.02F);
    CHECK_NEAR(straight.vertical_angle_deg, 11.244F, 0.02F);

    const ZoneMatch left = zone_from_bearing({10.0F, 0.0F});
    CHECK(left.inside_fov);
    CHECK(left.zone.col == 3);
    const ZoneMatch right = zone_from_bearing({-10.0F, 0.0F});
    CHECK(right.inside_fov);
    CHECK(right.zone.col == 6);

    CHECK(!zone_from_bearing({30.0F, 0.0F}).inside_fov);
    CHECK(!zone_from_bearing({-30.0F, 0.0F}).inside_fov);
}



void test_raw_zone_id_lens_flip() {
    const ZoneMatch match = zone_from_bearing({0.0F, 0.0F});
    const std::size_t raw_flipped = static_cast<std::size_t>(kTofZoneRows - 1 - match.zone.row) * kTofZoneCols +
                                    static_cast<std::size_t>(kTofZoneCols - 1 - match.zone.col);
    const std::size_t raw_unflipped = static_cast<std::size_t>(match.zone.row) * kTofZoneCols +
                                      static_cast<std::size_t>(match.zone.col);
    CHECK(raw_flipped != raw_unflipped);

    TofFrame flipped{};
    flipped[raw_flipped] = {800, kTofValidStatusA};
    const TargetRange flipped_range = target_range(match, flipped, false);
    CHECK(flipped_range.status == RangeStatus::kOk);
    CHECK_NEAR(flipped_range.median_distance_mm, 800.0F, 0.01F);

    TofFrame unflipped{};
    unflipped[raw_unflipped] = {800, kTofValidStatusA};
    CHECK(target_range(match, unflipped, false).status == RangeStatus::kNoValidRange);
}

void test_bottom_row_matches_cad_verification() {
    // Exact centre-ray ranges from cad/v6_verification/v6_head_checks.json for
    // the verified 2027-01-01 Pololu optical-centre pose.  With the corrected
    // zone axes and roll=-60 deg, the physically lowest scene row is row 0.
    const float expected[] = {
        257.8288121619212F,
        273.7076965809251F,
        293.25774673192103F,
        317.4402607301207F,
        347.617800347753F,
        385.77654266871036F,
        434.9161044615633F,
        499.7744203186033F,
    };
    for (int col = 0; col < kTofZoneCols; ++col) {
        CHECK_NEAR(expected_table_distance_mm(0, col), expected[col], 0.002F);
    }
}

void test_target_range_median_and_status_filtering() {
    TofFrame frame{};
    const ZoneMatch match = zone_from_bearing({0.0F, 0.0F});
    frame[zi(match.zone.row, match.zone.col)] = {800, kTofValidStatusA};
    frame[zi(match.zone.row, match.zone.col + 1)] = {900, kTofValidStatusB};
    frame[zi(match.zone.row - 1, match.zone.col)] = {10, 4};  // invalid status must not enter the median

    const TargetRange single = target_range(match, frame, false);
    CHECK(single.status == RangeStatus::kOk);
    CHECK(single.valid_zone_count == 1);
    CHECK_NEAR(single.median_distance_mm, 800.0F, 0.01F);

    const TargetRange neighbourhood = target_range(match, frame, true);
    CHECK(neighbourhood.status == RangeStatus::kOk);
    CHECK(neighbourhood.valid_zone_count == 2);
    CHECK_NEAR(neighbourhood.median_distance_mm, 850.0F, 0.01F);

    TofFrame invalid{};
    invalid[zi(match.zone.row, match.zone.col)] = {800, 4};
    CHECK(target_range(match, invalid, false).status == RangeStatus::kNoValidRange);
    CHECK(target_range(zone_from_bearing({30.0F, 0.0F}), frame, false).status == RangeStatus::kOutOfTofFov);
}

void test_obstacle_summary_excludes_table() {
    TofFrame frame = flat_table_frame();
    ObstacleSummary clear = obstacle_summary(frame);
    CHECK(!clear.any);
    CHECK(clear.sector_mask == 0);

    frame[zi(0, 2)] = {200, kTofValidStatusA};
    ObstacleSummary obstacle = obstacle_summary(frame);
    CHECK(obstacle.any);
    CHECK((obstacle.sector_mask & (1U << 2)) != 0);
    CHECK(obstacle.columns[2].present);
    CHECK_NEAR(obstacle.columns[2].nearest_distance_mm, 200.0F, 0.01F);
    CHECK_NEAR(obstacle.nearest_distance_mm, 200.0F, 0.01F);
}

void test_table_edge_summary() {
    TofFrame frame = flat_table_frame();
    EdgeSummary clear = table_edge_summary(frame);
    CHECK(!clear.any);
    CHECK(clear.sector_mask == 0);

    frame[zi(0, 3)] = {0, 0};
    frame[zi(0, 4)] = {static_cast<std::uint16_t>(expected_table_distance_mm(0, 4) + 100.0F), kTofValidStatusA};
    EdgeSummary edge = table_edge_summary(frame);
    CHECK(edge.any);
    CHECK(edge.count == 2);
    CHECK((edge.sector_mask & (1U << 3)) != 0);
    CHECK((edge.sector_mask & (1U << 4)) != 0);
}

void test_goal_generation_and_edge_suppression() {
    EdgeSummary no_edges;
    TargetRange range;
    range.status = RangeStatus::kOk;
    range.median_distance_mm = 800.0F;

    const FusionGoal straight = goal_from_face({0.0F, 0.0F}, range, no_edges, 250.0F);
    CHECK(straight.valid);
    CHECK_NEAR(straight.forward_mm, 550.0F, 0.01F);
    CHECK_NEAR(straight.left_mm, 0.0F, 0.01F);
    CHECK_NEAR(straight.yaw_deg, 0.0F, 0.01F);

    const FusionGoal left = goal_from_face({30.0F, 0.0F}, range, no_edges, 250.0F);
    CHECK(left.valid);
    CHECK_NEAR(left.forward_mm, 476.314F, 0.02F);
    CHECK_NEAR(left.left_mm, 275.0F, 0.02F);
    CHECK_NEAR(left.yaw_deg, 30.0F, 0.01F);

    TargetRange out;
    out.status = RangeStatus::kOutOfTofFov;
    const FusionGoal turn_only = goal_from_face({40.0F, 0.0F}, out, no_edges, 250.0F);
    CHECK(turn_only.valid);
    CHECK_NEAR(turn_only.forward_mm, 0.0F, 0.01F);
    CHECK_NEAR(turn_only.yaw_deg, 40.0F, 0.01F);

    EdgeSummary edge;
    edge.any = true;
    edge.sector_mask = static_cast<std::uint8_t>(1U << 2);
    const FusionGoal stopped = goal_from_face({0.0F, 0.0F}, range, edge, 250.0F);
    CHECK(!stopped.valid);
    CHECK(stopped.edge_in_goal_direction);
}

void test_end_to_end_face_pixel_fusion() {
    TofFrame frame = flat_table_frame();
    for (int row = 4; row <= 6; ++row) {
        for (int col = 4; col <= 6; ++col) {
            frame[zi(row, col)] = {800, kTofValidStatusA};
        }
    }
    const float cx = 0.5F * (kCameraNominalWidthPx - 1);
    const float cy = 0.5F * (kCameraNominalHeightPx - 1);
    const FaceFusionResult result = fuse_face_pixel(cx, cy, kCameraNominalWidthPx, kCameraNominalHeightPx, frame, false);
    CHECK(result.range.status == RangeStatus::kOk);
    CHECK_NEAR(result.range.median_distance_mm, 800.0F, 0.01F);
    CHECK_NEAR(result.bearing.azimuth_deg, -0.545F, 0.03F);
    CHECK(result.goal.valid);
    CHECK_NEAR(result.goal.forward_mm, 550.0F, 0.05F);
}


void test_fusion_wire_payload_builder() {
    TofFrame frame = flat_table_frame();
    for (int row = 4; row <= 6; ++row) {
        for (int col = 4; col <= 6; ++col) {
            frame[zi(row, col)] = {800, kTofValidStatusA};
        }
    }
    const float cx = 0.5F * (kCameraNominalWidthPx - 1);
    const float cy = 0.5F * (kCameraNominalHeightPx - 1);
    const FaceFusionResult face = fuse_face_pixel(cx, cy, kCameraNominalWidthPx, kCameraNominalHeightPx, frame, false);
    const FusionTargetPayload payload = fusion_target_payload(
        44, face, obstacle_summary(frame), table_edge_summary(frame));
    CHECK(payload.frame_id == 44);
    CHECK((payload.flags & kFusionFlagRangeValid) != 0);
    CHECK((payload.flags & kFusionFlagGoalValid) != 0);
    CHECK((payload.flags & kFusionFlagTableEdgePresent) == 0);
    CHECK(payload.range_mm == 800);
    CHECK(payload.valid_zone_count == 1);
    CHECK(payload.goal_forward_mm == 550);
    CHECK(payload.goal_left_mm == -5);
    CHECK(payload.goal_yaw_cdeg >= -55 && payload.goal_yaw_cdeg <= -54);

    std::uint8_t encoded[kFusionTargetPayloadSize]{};
    CHECK(encode_fusion_target_payload(payload, encoded, sizeof(encoded)));
    FusionTargetPayload decoded;
    CHECK(decode_fusion_target_payload(encoded, sizeof(encoded), &decoded));
    CHECK(decoded.frame_id == 44);
    CHECK(decoded.goal_forward_mm == payload.goal_forward_mm);
}

void test_fusion_payload_wire_roundtrip() {
    FusionTargetPayload value;
    value.frame_id = 123;
    value.flags = kFusionFlagRangeValid | kFusionFlagObstaclePresent | kFusionFlagGoalValid;
    value.range_status = 0;
    value.bearing_cdeg = 1234;
    value.elevation_cdeg = -567;
    value.range_mm = 812;
    value.nearest_obstacle_mm = 301;
    value.obstacle_sector_mask = 0x12;
    value.table_edge_sector_mask = 0x04;
    value.goal_forward_mm = 501;
    value.goal_left_mm = -123;
    value.goal_yaw_cdeg = 1201;
    value.valid_zone_count = 3;

    std::uint8_t encoded[kFusionTargetPayloadSize]{};
    CHECK(encode_fusion_target_payload(value, encoded, sizeof(encoded)));
    FusionTargetPayload decoded;
    CHECK(decode_fusion_target_payload(encoded, sizeof(encoded), &decoded));
    CHECK(decoded.frame_id == value.frame_id);
    CHECK(decoded.flags == value.flags);
    CHECK(decoded.bearing_cdeg == value.bearing_cdeg);
    CHECK(decoded.elevation_cdeg == value.elevation_cdeg);
    CHECK(decoded.range_mm == value.range_mm);
    CHECK(decoded.nearest_obstacle_mm == value.nearest_obstacle_mm);
    CHECK(decoded.obstacle_sector_mask == value.obstacle_sector_mask);
    CHECK(decoded.table_edge_sector_mask == value.table_edge_sector_mask);
    CHECK(decoded.goal_forward_mm == value.goal_forward_mm);
    CHECK(decoded.goal_left_mm == value.goal_left_mm);
    CHECK(decoded.goal_yaw_cdeg == value.goal_yaw_cdeg);
    CHECK(decoded.valid_zone_count == value.valid_zone_count);

    encoded[2] |= 0x40;
    CHECK(!decode_fusion_target_payload(encoded, sizeof(encoded), &decoded));
}

}  // namespace

int main() {
    struct TestCase {
        const char* name;
        void (*fn)();
    };
    const TestCase tests[] = {
        {"bearing_center_and_signs", test_bearing_center_and_signs},
        {"camera_parallax_is_range_dependent", test_camera_parallax_is_range_dependent},
        {"zone_mapping_pose_and_out_of_fov", test_zone_mapping_pose_and_out_of_fov},
        {"raw_zone_id_lens_flip", test_raw_zone_id_lens_flip},
        {"bottom_row_matches_cad_verification", test_bottom_row_matches_cad_verification},
        {"target_range_median_and_status_filtering", test_target_range_median_and_status_filtering},
        {"obstacle_summary_excludes_table", test_obstacle_summary_excludes_table},
        {"table_edge_summary", test_table_edge_summary},
        {"goal_generation_and_edge_suppression", test_goal_generation_and_edge_suppression},
        {"end_to_end_face_pixel_fusion", test_end_to_end_face_pixel_fusion},
        {"fusion_wire_payload_builder", test_fusion_wire_payload_builder},
        {"fusion_payload_wire_roundtrip", test_fusion_payload_wire_roundtrip},
    };
    int failed_tests = 0;
    for (const TestCase& test : tests) {
        g_current = test.name;
        const int before = g_failures;
        test.fn();
        const bool ok = g_failures == before;
        failed_tests += ok ? 0 : 1;
        // Unity line format so `pio test` counts each case.
        std::printf("%s:1:%s:%s\n", __FILE__, test.name, ok ? "PASS" : "FAIL");
    }
    const int total = static_cast<int>(sizeof(tests) / sizeof(tests[0]));
    std::printf("fusion tests: %d checks, %d failures\n", g_checks, g_failures);
    // Unity-style summary so `pio test` reports PASSED/FAILED instead of SKIPPED.
    std::printf("%d Tests %d Failures 0 Ignored\n", total, failed_tests);
    std::printf("%s\n", g_failures == 0 ? "OK" : "FAIL");
    return g_failures == 0 ? 0 : 1;
}
