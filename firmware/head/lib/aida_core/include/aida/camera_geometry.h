#pragma once

namespace aida::camera {

// v6.1 production head camera placement.  +X is the same side used by the v5
// off-center camera.  The optical axis remains parallel to the head forward
// axis (-Y); this is a lateral translation, not a rotated camera mount.
inline constexpr float kCameraLateralOffsetXmm = 8.0F;

// Angle subtended at the head centerline by the lens-plane camera position,
// atan2(8 mm, 33 mm).  The camera pipeline does not compute object bearings
// yet.  When it does, use this constant only as the documented nominal mounting
// offset; range-dependent parallax must be handled from the lateral offset.
inline constexpr float kCameraNominalAzimuthOffsetDeg = 13.627F;

}  // namespace aida::camera
