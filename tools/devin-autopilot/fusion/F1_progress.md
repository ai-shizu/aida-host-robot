# F1 progress — camera x ToF fusion library

## Goal
Implement pure C++17 camera-ToF fusion math and host tests in `/workspace/aida-fw-fusion` only, without vendoring sensor drivers or modifying CAD.

## Plan
1. Inspect existing head firmware, audit documentation, CAD generation, and CAD verification code for frame and zone-order evidence.
2. Record conventions and evidence here before implementing.
3. Add `tof_pose.h` with all pose, field-of-view, zone-order, table-height, and nominal camera constants in one place.
4. Add a small pure C++17 fusion library for pixel-to-bearing, bearing-to-zone mapping, range fusion, obstacle summary, and table-edge flags.
5. Add host unit tests in the existing test style and a `test-fusion` Makefile target without changing existing targets.
6. Run `make -C firmware/head test`, `make -C firmware/head test-fusion`, existing test targets, and `pio test -e native` if available. Save exact commands and outputs in `F1_results.txt`.

## Evidence collected
Pending.

## Implementation notes
Pending.

## Open issues
Pending.
