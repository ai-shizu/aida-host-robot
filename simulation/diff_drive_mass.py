"""CAD-derived mass properties of the PR #34/#48 two-wheel differential cart.

Every input is a pre-purchase DESIGN ESTIMATE, not a measurement: part masses
come from datasheets or engineering estimates, positions come exactly from the
CAD reference geometry in `cad/generate_diff_drive_unit.py`, and printed-part
masses use STL volumes x PETG density x an infill-effective factor.  The
assembly totals were computed bottom-up in the validation script documented in
`docs/diff-drive-mass-properties-2026-12-12.md`; re-derive them there before
trusting changes, and replace them with scale measurements once parts arrive.

Coordinate frame: sphere-center origin, +x forward, +z up.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DiffDriveMassProperties:
    """Lumped mass properties of the moving internal assembly (chassis + wheels).

    Scenario: both fore/aft ballast cavities filled with lead at 80% packing.
    The cavities hold 2 x 5.27 cm3; lead at 80% adds ~96 g.  Values without
    ballast are kept for sensitivity checks.
    """

    # Total moving internal mass including both wheels (kg).
    total_internal_mass_kg: float = 0.4056
    # COM below the sphere center along z (m).  x/y offsets are ~1 mm and neglected.
    com_below_center_m: float = 0.0312
    # Pitch inertia of the whole internal assembly about its own COM (kg m^2),
    # including per-part extended-body inertia (the battery dominates).
    inertia_com_xy_kgm2: float = 0.000394
    # Yaw inertia of the internal assembly about its own COM z axis (kg m^2).
    inertia_center_yaw_kgm2: float = 0.000232

    # Chassis-only values (the two 5 g wheels are separate bodies in the 3D sim).
    chassis_mass_kg: float = 0.3956
    chassis_com_below_center_m: float = 0.0307
    # Chassis pitch/roll inertia about its own COM.
    chassis_inertia_com_x_kgm2: float = 0.000311
    chassis_inertia_com_y_kgm2: float = 0.000393
    chassis_inertia_com_z_kgm2: float = 0.000228

    wheel_mass_kg: float = 0.005

    # Unballasted sensitivity scenario (cavities empty).
    unballasted_internal_mass_kg: float = 0.3101
    unballasted_com_below_center_m: float = 0.0242


DIFF_DRIVE_MASS = DiffDriveMassProperties()
