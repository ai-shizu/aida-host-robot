#pragma once

// v6.1 camera and VL53L5CX mounting constants.  All positions use the CAD head
// frame: +X is robot right, -Y is forward, +Z is up, millimetres.
//
// Bearing convention in the fusion library: azimuth is positive toward robot
// left and elevation is positive upward.  This matches the positive-left body
// yaw convention while keeping the CAD positions unchanged.

#include <cstdint>

namespace aida::fusion {

// Verified in cad/v6_verification/v6_head_checks.json on 2027-01-01 after the
// Pololu #3417 optical-centre correction.  The carrier centre is retained for
// mechanical documentation; range rays use the receiver optical centre because
// the VL53L5CX Rx and Tx apertures are 4 mm apart.
inline constexpr float kTofCenterXmm = -10.0F;
inline constexpr float kTofCenterYmm = -35.0F;
inline constexpr float kTofCenterZmm = 15.0F;
inline constexpr float kTofReceiverCenterXmm = -10.417946F;
inline constexpr float kTofReceiverCenterYmm = -36.446151F;
inline constexpr float kTofReceiverCenterZmm = 14.595917F;
inline constexpr float kTofTiltDownDeg = 13.0121F;
inline constexpr float kTofYawLeftDeg = 0.0F;
inline constexpr float kTofRollDeg = -60.0F;
inline constexpr float kTofFovDeg = 45.0F;
inline constexpr float kTofFovHalfDeg = kTofFovDeg * 0.5F;
inline constexpr std::uint8_t kTofZoneRows = 8;
inline constexpr std::uint8_t kTofZoneCols = 8;
inline constexpr float kTofZoneStepDeg = kTofFovDeg / 8.0F;

// Scene-zone rows/columns in the fusion math are angular indices.  Positive
// horizontal is the receiver-to-emitter direction.  Positive vertical is the
// VL53L5CX device-view upward direction when Rx is left and Tx is right; this
// is the direction in which raw datasheet ZoneID rows increase.  Column 0 is
// the most negative horizontal angle and row 0 the most negative vertical
// angle.  The receiver lens flips the image horizontally and vertically, so a
// scene row/col is read from raw ZoneID row (7-row), column (7-col).
inline constexpr float kTablePlaneZmm = -150.0F;
inline constexpr float kTofHeightAboveTableMm = kTofReceiverCenterZmm - kTablePlaneZmm;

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
