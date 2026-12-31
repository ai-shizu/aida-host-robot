# AIDA v6.1 camera × ToF fusion

Date: 2027-01-01.  This document describes the host-testable fusion core added on branch `aida/20261231-head-fusion`.

## Frames and sign conventions

CAD head frame:

- `-Y` is head forward, `+Z` is up.
- `+X` is robot right.  Evidence: in `generate_head_parts.py` a positive `tof_yaw_left_deg` rotates the optical axis toward negative X (`-sin(yaw)`), so negative X is the CAD/model convention for robot-left and positive X is robot-right.  The camera is therefore robot-right at `x=+8 mm`; the ToF is robot-left at `x=-10 mm`.
- Fusion bearing azimuth is positive toward robot left.  Elevation is positive upward.
- Body goal frame is the existing body/RL frame: `+X` forward, `+Y` left, positive yaw CCW/left.

Because camera image-right corresponds to robot-right, image-right bearings have negative fusion azimuth.

## Sensor pose constants

All pose values are in `firmware/head/lib/aida_core/include/aida/tof_pose.h` and synchronized to the verified 2027-01-01 CAD output:

- ToF centre `(-10.0, -34.9762, 16.709) mm`
- tilt down `14.4761 deg`
- yaw left `0.0 deg`
- roll about the optical axis `20.0 deg`
- nominal FoV `45 x 45 deg`, 8×8 zones
- table plane `z=-150 mm`, so the sensor is `166.709 mm` above the table

The roll is not optional.  The zone mapping uses the same rolled horizontal/vertical axes as `cad/v6_verification/verify_v6_head.py`.  Zone row 0 is the lowest row (negative sensor-vertical angle), row 7 the highest.  Column 0 is negative sensor-horizontal angle.  This matches the verification script's center/corner ray construction.

The camera pinhole constants are nominal and explicitly need calibration.  The repository does not contain measured intrinsics for the interchangeable OV2640/OV3660/OV5640 modules.  The current constants are QVGA `320x240`, horizontal full FoV `125 deg`, vertical full FoV `122 deg`, derived from the audit baseline half-angles rather than lens calibration.

## Processing pipeline

1. Face bbox centre `(u,v)` -> pinhole bearing.
2. If a range is available, camera parallax is corrected using the camera lens-front position `(8.0, -41.2, 22.0) mm`.  Without range, the camera is treated as head-centred.
3. Bearing -> rolled ToF zone indices.  Bearing outside the 45×45 degree zone grid returns `out_of_tof_fov`.
4. Target distance is the median of valid samples in the selected zone (optionally its 8 neighbours).  Only VL53L5CX target statuses 5 and 9 are accepted.
5. Obstacle summary: each zone return is compared with the geometrically expected table distance.  Returns consistent with the table within 35 mm are floor, not obstacles.  Closer valid returns are nearest obstacles per zone column.
6. Table-edge summary: a bottom-row zone is flagged when it is invalid or much farther than the expected flat-table return.
7. Goal generation: valid range produces a body-relative goal 250 mm short of the face.  Out-of-FoV produces a yaw-only alignment goal.  If a flagged edge sector is within 30 deg of the goal direction, the goal is suppressed and the packet requests a safety stop.

## ESP-NOW message

Message type `0x0B` (`fusion target`) is documented in `firmware/head/docs/wire-protocol.md`.  The 22-byte payload carries bearing, fused range, obstacle/edge sector masks, and the body-frame goal in millimetres/centidegrees.

Body-side decode is in `HeadLinkReceiver`.  `firmware/body/core/fusion_goal_bridge.cpp` converts valid goal fields to metres/radians and the ESP32 body loop passes them to `RlPolicyController::setGoal(x_m, y_m, yaw_rad, now_ms)`.  A table edge in the goal direction overrides the goal and triggers emergency stop.

## Scope limits

This stage deliberately does not vendor esp-dl or a VL53L5CX driver.  Face detection and sensor acquisition are still integration work.  The implemented and tested portion is the pure C++17 math, wire format, body decode, goal conversion, obstacle summary, and table-edge detection.

The camera intrinsics must be measured on the actual camera module before precision bearing use.  The 35 mm table tolerance, 250 mm person standoff, and 30 deg edge-direction match are control constants in `tof_pose.h`, not measured sensor properties.
