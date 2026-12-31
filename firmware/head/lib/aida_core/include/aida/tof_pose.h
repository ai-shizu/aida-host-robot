#pragma once

// v6.1 camera and VL53L5CX mounting constants.  All positions use the CAD head
// frame: +X is robot right, -Y is forward, +Z is up, millimetres.
//
// Bearing convention in the fusion library: azimuth is positive toward robot
// left and elevation is positive upward.  This matches the positive-left body
// yaw convention while keeping the CAD positions unchanged.

#include <cstdint>

namespace aida::fusion {

// Verified in cad/v6_verification/v6_head_checks.json on 2027-01-01.
inline constexpr float kTofCenterXmm = -10.0F;
inline constexpr float kTofCenterYmm = -34.9762F;
inline constexpr float kTofCenterZmm = 16.709F;
inline constexpr float kTofTiltDownDeg = 14.4761F;
inline constexpr float kTofYawLeftDeg = 0.0F;
inline constexpr float kTofRollDeg = 20.0F;
inline constexpr float kTofFovDeg = 45.0F;
inline constexpr float kTofFovHalfDeg = kTofFovDeg * 0.5F;
inline constexpr std::uint8_t kTofZoneRows = 8;
inline constexpr std::uint8_t kTofZoneCols = 8;
inline constexpr float kTofZoneStepDeg = kTofFovDeg / 8.0F;

// Zone ordering follows cad/v6_verification/verify_v6_head.py: row 0 is the
// lowest row (negative sensor-vertical angle), row 7 the highest; column 0 is
// negative sensor-horizontal angle and column 7 positive.  The row/column
// angles are evaluated in the rolled sensor frame, not in the head horizontal
// plane.
inline constexpr float kTablePlaneZmm = -150.0F;
inline constexpr float kTofHeightAboveTableMm = kTofCenterZmm - kTablePlaneZmm;

// Camera lens-front approximation used for range-dependent parallax.  The
// lateral X value is the fixed purchased-camera location; Y/Z are the v6.1
// lens-front/pod values used by the verification script.
inline constexpr float kCameraCenterXmm = 8.0F;
inline constexpr float kCameraLensFrontYmm = -41.2F;
inline constexpr float kCameraCenterZmm = 22.0F;

// Nominal pinhole constants only.  The repository does not contain measured
// intrinsics for the interchangeable OV2640/OV3660/OV5640 camera module.  They
// are nominal full-angle values derived from the audit baseline half-angles
// (62.5 deg horizontal and 61.0 deg vertical), not lens calibration, and must
// be replaced by measured intrinsics before precision use.
inline constexpr std::uint16_t kCameraNominalWidthPx = 320;
inline constexpr std::uint16_t kCameraNominalHeightPx = 240;
inline constexpr float kCameraNominalHorizontalFovDeg = 125.0F;
inline constexpr float kCameraNominalVerticalFovDeg = 122.0F;

// VL53L5CX target statuses treated as usable range measurements.  Statuses 5
// and 9 are the valid ranging statuses called out in the ST datasheet summary
// used for this project; all others are filtered before median fusion.
inline constexpr std::uint8_t kTofValidStatusA = 5;
inline constexpr std::uint8_t kTofValidStatusB = 9;

// Fusion behaviour constants.  They are nominal control choices, not measured
// sensor properties.
inline constexpr float kTableConsistencyToleranceMm = 35.0F;
inline constexpr float kDefaultPersonStandoffMm = 250.0F;
inline constexpr float kGoalDirectionMatchDeg = 30.0F;

}  // namespace aida::fusion
