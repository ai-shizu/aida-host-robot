# F1 progress — camera x ToF fusion library

## Goal
Implement pure C++17 camera-ToF fusion math, wire summary, body goal conversion, and host tests in the `aida/20261231-head-fusion` worktree only. Sensor drivers and CAD are not modified.

## Frame/sign evidence
- CAD head forward is `-Y`; camera and ToF are on negative-Y/front positions.
- `cad/generate_head_parts.py` computes positive `tof_yaw_left_deg` with optical X component `-sin(yaw)`. Therefore negative CAD X is the model's robot-left direction and positive CAD X is robot-right. The camera at `x=+8 mm` is robot-right; the ToF at `x=-10 mm` is robot-left.
- Fusion bearing azimuth is positive robot-left. Body goal axes are the existing body/RL convention `+X forward`, `+Y left`, positive yaw left/CCW.
- `cad/v6_verification/verify_v6_head.py` builds zone rays from the receiver optical centre plus exact corner angles, with rolled horizontal/vertical zone axes. The fusion implementation uses the same equations.
- Latest verified CAD commit `f63af0c` on `aida/20261231-v6-head-sensors` has Pololu carrier centre `(-10.0, -35.0, 15.0) mm`, receiver optical centre `(-10.417946, -36.446151, 14.595917) mm`, tilt down `13.0121 deg`, yaw left `0.0 deg`, roll `-60.0 deg`.
- Zone horizontal is receiver-to-emitter across the Pololu carrier short dimension. Zone vertical is device-up along the long dimension; in the CAD carrier basis it is negative long. Scene row 0 is negative vertical angle. With the verified pose, positive vertical points upward in the head frame, so scene row 0 is the physical table-side row.
- `TofFrame` is raw VL53L5CX ZoneID order. ST DS13754 says the receiver lens flips the image horizontally and vertically, so scene row/col `(r,c)` reads raw row `7-r`, column `7-c`.
- No measured camera intrinsics exist. `tof_pose.h` marks QVGA 320x240 and nominal full FoV 125x122 deg as calibration-required constants derived from audit half-angles.

## Implemented
- `firmware/head/lib/aida_core/include/aida/tof_pose.h`: all ToF/camera/table/control constants.
- `camera_tof_fusion.h/.cpp`: pixel bearing, camera/receiver-aperture parallax, corrected rolled zone mapping, raw ZoneID lens-flip lookup, status-filtered median range, obstacle sectors excluding table returns, bottom-row table-edge flags, body-frame goal generation/suppression.
- `fusion_wire.h`: conversion to the compact ESP-NOW `fusion target` payload.
- Protocol type `0x0B`, 22-byte payload, validation, and wire documentation.
- Body `HeadLinkReceiver` fusion decode/storage/counting.
- Body `fusion_goal_bridge`: conversion to metres/radians and edge-in-goal-direction emergency-stop action.
- ESP32 body loop passes valid fusion goals to `RlPolicyController::setGoal(x_m, y_m, yaw_rad, now_ms)`.
- The missing body-side RL policy bridge was imported from `origin/aida/20261230-mjx-rl-run21` because the base fusion branch did not contain `RlPolicyController`.
- `docs/head-camera-tof-fusion.md` documents conventions, pipeline, scope limits, and calibration requirements.

## Test results
Exact command outputs are stored in the session result log. Summary of real runs on 2027-01-01:

- `make -C firmware/head test`: PASS, head audio `17/17`, 158 checks.
- `make -C firmware/head test-fusion`: PASS, fusion `12/12`, 99 checks.
- `/tmp/pioenv/bin/pio test -e native` in `firmware/head`: PASS, `60 test cases: 60 succeeded`.
- `make -C firmware/body test`: PASS; fusion goal bridge `5/5` / 11 checks, RL policy bridge pass, head link `17/17` / 173 checks, and existing body/TTS/camera/Wi-Fi suites pass.
- `make -C firmware/body test-sanitized`: PASS, including fusion goal bridge under ASan/UBSan.
- `/tmp/pioenv/bin/pio run -e xiao_camera` in `firmware/head` with compile-only dummy ESP-NOW keys: SUCCESS.
- `/tmp/pioenv/bin/pio run -e esp32-s3-devkitc-1-diff-notof` in `firmware/body`: SUCCESS.
- `/tmp/pioenv/bin/pio run -e esp32-s3-head-link` in `firmware/body` with compile-only dummy ESP-NOW keys: SUCCESS.

## Open issues
- esp-dl face detection and a VL53L5CX driver are still not vendored. The implemented production path therefore stops at pure fusion math plus wire/body integration; live sensor acquisition is future work.
- Camera intrinsics are nominal and need measurement on the installed lens/module.
- Table-edge detection is intentionally conservative: one invalid or too-far bottom-row zone can suppress a goal in that direction. Runtime tuning/debounce needs hardware data.
- Roll `-60 deg` makes bottom-row expected flat-table ranges strongly column-dependent (about 258 to 500 mm centre-ray range); fusion uses the rolled geometric expectation rather than a single 158 mm value.
