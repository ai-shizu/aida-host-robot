"""Reduced-order comparison of two-, car-, and X-type four-wheel layouts.

The model intentionally separates two questions that are easy to conflate:

* whether the wheel directions can produce the planar torque needed for stable
  translation, and
* whether the same wheel geometry leaves an independent yaw degree of freedom.

It uses the PR #39 rolling-sphere plant and disturbance scenario, but replaces
its hard-coded two-wheel forward-only actuation with a per-wheel wrench matrix.
That makes the orientation sweep reproducible instead of a set of one-off
judgments.  This remains a screening model: wheel-side slip, suspension,
contact-patch compliance, and shell deformation are not represented.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from functools import lru_cache

import numpy as np
from scipy.optimize import linprog

from .diff_drive_stability import StabilityParameters, TrapezoidalReference1D, design_controller_gains
from .model import (
    PRODUCTION_DIFF_INTERNAL_MASS_KG,
    PRODUCTION_DIFF_TRACK_WIDTH_M,
    PRODUCTION_DIFF_WHEEL_RADIUS_M,
    PRODUCTION_DIFF_WHEEL_STAGGER_M,
)
from .spherical_contact import omni_spherical_contact, orientation_angle_modulo_pi_rad


@dataclass(frozen=True)
class WheelContact:
    """One driven wheel in the chassis horizontal plane.

    ``drive_angle_rad`` is the shell-force direction for positive motor torque,
    in the chassis frame.  Opposite wheels in an omni pair are wired so the same
    positive command pushes along the same axis, matching the production cross
    layout rather than geometrically outward radial directions.
    """

    x_m: float
    y_m: float
    drive_angle_rad: float
    normal_force_n: float
    wheel_kind: str
    motor_scale: float = 1.0
    radius_scale: float = 1.0


@dataclass(frozen=True)
class DriveLayout:
    key: str
    label: str
    family: str
    wheels: tuple[WheelContact, ...]
    wheel_radius_m: float = 0.01905
    sphere_radius_m: float = 0.075
    motor_rated_torque_nm: float = 0.0343
    traction_friction: float = 0.8
    fixed_side_friction: float = 0.8
    omni_axial_friction: float = 0.03
    shell_inner_radius_m: float = 0.0725
    omni_contact_elevation_deg: float = -10.0

    def motor_torque_limits_nm(self) -> np.ndarray:
        return np.asarray(
            [
                min(
                    self.motor_rated_torque_nm,
                    self.traction_friction
                    * wheel.normal_force_n
                    * self.wheel_radius_m
                    * wheel.radius_scale
                    / wheel.motor_scale,
                )
                for wheel in self.wheels
            ],
            dtype=float,
        )

    def wrench_matrix(self, yaw_rad: float = 0.0) -> np.ndarray:
        """Map motor torque to planar sphere torque and chassis yaw torque.

        Rows are conceptual x/y rolling torque and z yaw torque, all in N m.
        Fixed wheels keep the planar bottom-contact approximation.  Omni side
        contacts use the spherical tangent basis at the CAD contact elevation,
        so their force direction, roll/yaw coupling, and loss of rolling
        authority follow the actual shell geometry instead of a horizontal
        projection.
        """
        rotation = np.array(
            [
                [math.cos(yaw_rad), -math.sin(yaw_rad)],
                [math.sin(yaw_rad), math.cos(yaw_rad)],
            ]
        )
        columns: list[np.ndarray] = []
        contacts = _omni_contacts(self)
        for index, wheel in enumerate(self.wheels):
            if wheel.wheel_kind == "omni":
                contact = contacts[index]
                if contact is None:
                    raise ValueError("missing omni contact geometry")
                body_column = contact.reduced_wrench_column(self.wheel_radius_m * wheel.radius_scale)
            else:
                direction_body = np.array([math.cos(wheel.drive_angle_rad), math.sin(wheel.drive_angle_rad)])
                position = np.array([wheel.x_m, wheel.y_m])
                wheel_radius = self.wheel_radius_m * wheel.radius_scale
                planar_scale = self.sphere_radius_m / wheel_radius
                yaw_scale = (
                    position[0] * direction_body[1] - position[1] * direction_body[0]
                ) / wheel_radius
                body_column = np.array(
                    [
                        planar_scale * direction_body[0],
                        planar_scale * direction_body[1],
                        yaw_scale,
                    ]
                )
            body_column = body_column * wheel.motor_scale
            planar = rotation @ body_column[:2]
            columns.append(np.array([planar[0], planar[1], body_column[2]]))
        return np.column_stack(columns)

    def allocate(self, desired_wrench_nm: np.ndarray, yaw_rad: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        matrix, pinv = _allocation_matrices(self)
        rotation = _planar_yaw_rotation(yaw_rad)
        desired = rotation.T @ np.asarray(desired_wrench_nm, dtype=float)
        raw = pinv @ desired
        limits = self.motor_torque_limits_nm()
        motor = np.clip(raw, -limits, limits)
        achieved = rotation @ (matrix @ motor)
        saturation = np.abs(raw) >= limits - 1e-12
        return achieved, motor, saturation


    def axial_radial_slip_index(self) -> float:
        """Mean freedom of omni rollers along the shell meridian, from 0 to 1.

        A meridional roller direction lets the contact migrate toward a higher or
        lower contact latitude, the same direction in which preload and contact
        geometry change.  For fixed wheels this falls back to the horizontal
        radial axle index used in the planar approximation.
        """
        values = []
        for wheel in self.wheels:
            radius = math.hypot(wheel.x_m, wheel.y_m)
            if radius < 1e-12:
                continue
            if wheel.wheel_kind == "omni":
                contact = omni_spherical_contact(
                    wheel.x_m,
                    wheel.y_m,
                    wheel.drive_angle_rad,
                    contact_elevation_deg=self.omni_contact_elevation_deg,
                    shell_inner_radius_m=self.shell_inner_radius_m,
                )
                values.append(contact.meridional_roller_slip)
                continue
            radial = np.array([wheel.x_m / radius, wheel.y_m / radius])
            axle = np.array([-math.sin(wheel.drive_angle_rad), math.cos(wheel.drive_angle_rad)])
            values.append(abs(float(axle @ radial)))
        return float(np.mean(values)) if values else 0.0

    def passive_side_wrench(
        self,
        velocity_xy_m_s: np.ndarray,
        yaw_rad: float,
        slip_velocity_scale_m_s: float,
        yaw_rate_rad_s: float = 0.0,
    ) -> np.ndarray:
        """Regularized Coulomb resistance along the low-friction contact direction.

        This term is deliberately limited to dissipative side/roller friction.
        The constrained rolling direction is represented through actuation and
        the rolling plant, not as a passive high-friction force.  For a spherical
        omni contact the roller axle can point partly vertical; only its
        horizontal projection contributes horizontal roller freedom, so the
        low-friction force fades as the axle becomes vertical.  The resulting
        loss of helpful damping is conservative; the accompanying scrub and
        preload risk are reported separately as geometric safety measures.
        """
        rotation = np.array(
            [
                [math.cos(yaw_rad), -math.sin(yaw_rad)],
                [math.sin(yaw_rad), math.cos(yaw_rad)],
            ]
        )
        velocity = np.asarray(velocity_xy_m_s, dtype=float)
        force_xy = np.zeros(2)
        yaw_torque = 0.0
        contacts = _omni_contacts(self)
        for index, wheel in enumerate(self.wheels):
            direction_body = np.array([math.cos(wheel.drive_angle_rad), math.sin(wheel.drive_angle_rad)])
            free_direction_body = np.array([-direction_body[1], direction_body[0]])
            friction_coefficient = self.fixed_side_friction
            position_body = np.array([wheel.x_m, wheel.y_m])
            if wheel.wheel_kind == "omni":
                contact = contacts[index]
                if contact is None:
                    raise ValueError("missing omni contact geometry")
                axle_horizontal = contact.axle_direction[:2]
                horizontal_freedom = float(np.linalg.norm(axle_horizontal))
                if horizontal_freedom > 1e-9:
                    free_direction_body = axle_horizontal / horizontal_freedom
                friction_coefficient = self.omni_axial_friction * horizontal_freedom
                position_body = contact.contact_point_m[:2]
            free_direction = rotation @ free_direction_body
            position = rotation @ position_body
            rotational_velocity = np.array([-yaw_rate_rad_s * position[1], yaw_rate_rad_s * position[0]])
            relative_velocity = velocity + rotational_velocity
            slip_speed = float(relative_velocity @ free_direction)
            force = (
                -friction_coefficient
                * wheel.normal_force_n
                * math.tanh(slip_speed / slip_velocity_scale_m_s)
                * free_direction
            )
            force_xy += force
            yaw_torque += float(position[0] * force[1] - position[1] * force[0])
        return np.array(
            [
                self.sphere_radius_m * force_xy[0],
                self.sphere_radius_m * force_xy[1],
                yaw_torque,
            ]
        )


@lru_cache(maxsize=128)
def _omni_contacts(layout: DriveLayout):
    return tuple(
        omni_spherical_contact(
            wheel.x_m,
            wheel.y_m,
            wheel.drive_angle_rad,
            contact_elevation_deg=layout.omni_contact_elevation_deg,
            shell_inner_radius_m=layout.shell_inner_radius_m,
        )
        if wheel.wheel_kind == "omni"
        else None
        for wheel in layout.wheels
    )


@lru_cache(maxsize=64)
def _allocation_matrices(layout: DriveLayout) -> tuple[np.ndarray, np.ndarray]:
    matrix = layout.wrench_matrix(0.0)
    return matrix, np.linalg.pinv(matrix)


def _planar_yaw_rotation(yaw_rad: float) -> np.ndarray:
    cosine = math.cos(yaw_rad)
    sine = math.sin(yaw_rad)
    return np.array([[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]])


def spherical_contact_summary(layout: DriveLayout) -> dict[str, float]:
    """Aggregate spherical-contact safety measures for omni wheels in a layout."""
    rows = []
    for wheel in layout.wheels:
        if wheel.wheel_kind != "omni":
            continue
        contact = omni_spherical_contact(
            wheel.x_m,
            wheel.y_m,
            wheel.drive_angle_rad,
            contact_elevation_deg=layout.omni_contact_elevation_deg,
            shell_inner_radius_m=layout.shell_inner_radius_m,
        )
        phi = math.atan2(wheel.y_m, wheel.x_m)
        effective_relative = orientation_angle_modulo_pi_rad(contact.traction_horizontal_angle_rad - phi)
        rows.append(
            {
                "mount_orientation_deg": math.degrees(contact.mount_orientation_rad),
                "effective_horizontal_drive_angle_deg": abs(math.degrees(effective_relative)),
                "traction_horizontal_projection": contact.traction_horizontal_projection,
                "axle_horizontal_projection": contact.axle_horizontal_projection,
                "required_axle_pitch_deg": math.degrees(contact.required_axle_pitch_rad),
                "meridional_roller_slip": contact.meridional_roller_slip,
                "horizontal_mount_tangency_error_deg": math.degrees(contact.horizontal_mount_tangency_error_rad),
            }
        )
    if not rows:
        return {
            "mount_orientation_deg": 0.0,
            "effective_horizontal_drive_angle_deg": 0.0,
            "traction_horizontal_projection": 0.0,
            "axle_horizontal_projection": 0.0,
            "required_axle_pitch_deg": 0.0,
            "meridional_roller_slip": 0.0,
            "horizontal_mount_tangency_error_deg": 0.0,
        }
    return {
        key: float(np.mean([row[key] for row in rows]))
        for key in rows[0]
    }


def _wheel(x_m: float, y_m: float, angle_deg: float, normal_n: float, kind: str) -> WheelContact:
    return WheelContact(x_m, y_m, math.radians(angle_deg), normal_n, kind)


def _pair_on_axis(
    *,
    radius_m: float,
    axis_deg: float,
    direction_deg: float,
    normal_n: float,
    kind: str,
) -> tuple[WheelContact, WheelContact]:
    axis = math.radians(axis_deg)
    ux = math.cos(axis)
    uy = math.sin(axis)
    return (
        _wheel(radius_m * ux, radius_m * uy, direction_deg, normal_n, kind),
        _wheel(-radius_m * ux, -radius_m * uy, direction_deg, normal_n, kind),
    )


def make_x_layout(
    key: str,
    label: str,
    orientation_deg: float,
    *,
    preload_n: float = 1.0,
    contact_radius_m: float = 0.05264,
) -> DriveLayout:
    """Four omni wheels on the two diagonals of an X.

    ``orientation_deg`` rotates the horizontal projection of both positive drive
    axes from the radial X direction toward the tangential direction.  The
    spherical contact solver converts that projection into the required tangent
    mount rotation and axle pitch.  Opposite wheels share the same positive
    direction, as in the mirrored production wiring.
    """
    wheels: list[WheelContact] = []
    for axis_deg in (45.0, 135.0):
        wheels.extend(
            _pair_on_axis(
                radius_m=contact_radius_m,
                axis_deg=axis_deg,
                direction_deg=axis_deg + orientation_deg,
                normal_n=preload_n,
                kind="omni",
            )
        )
    return DriveLayout(key=key, label=label, family="x4_omni", wheels=tuple(wheels))


def layout_registry(internal_mass_kg: float = PRODUCTION_DIFF_INTERNAL_MASS_KG) -> dict[str, DriveLayout]:
    weight = internal_mass_kg * 9.81
    track_half = PRODUCTION_DIFF_TRACK_WIDTH_M / 2.0
    wheelbase_half = 0.035
    x_radius = 0.05264
    diagonal = math.radians(45.0)
    x_side = x_radius * math.cos(diagonal)

    layouts = [
        DriveLayout(
            key="diff2",
            label="2輪差速（現行最終候補）",
            family="diff2",
            wheel_radius_m=PRODUCTION_DIFF_WHEEL_RADIUS_M,
            wheels=(
                _wheel(PRODUCTION_DIFF_WHEEL_STAGGER_M, track_half, 0.0, weight / 2.0, "fixed"),
                _wheel(-PRODUCTION_DIFF_WHEEL_STAGGER_M, -track_half, 0.0, weight / 2.0, "fixed"),
            ),
        ),
        DriveLayout(
            key="car4",
            label="車型4輪（全輪前向き固定）",
            family="car4",
            wheel_radius_m=0.016,
            wheels=tuple(
                _wheel(x, y, 0.0, weight / 4.0, "fixed")
                for x, y in (
                    (wheelbase_half, track_half),
                    (wheelbase_half, -track_half),
                    (-wheelbase_half, track_half),
                    (-wheelbase_half, -track_half),
                )
            ),
        ),
    ]

    cross_wheels: list[WheelContact] = []
    for axis_deg in (0.0, 90.0):
        cross_wheels.extend(
            _pair_on_axis(
                radius_m=x_radius,
                axis_deg=axis_deg,
                direction_deg=axis_deg,
                normal_n=1.0,
                kind="omni",
            )
        )
    layouts.append(
        DriveLayout(
            key="cross4_reference",
            label="十字4輪オムニ（購入済み相当）",
            family="cross4_omni",
            wheels=tuple(cross_wheels),
        )
    )
    for orientation in (0.0, 30.0, 45.0, 60.0, 90.0):
        layouts.append(
            make_x_layout(
                f"x4_omni_{orientation:.0f}deg",
                f"X型4輪オムニ（水平投影{orientation:.0f}°）",
                orientation,
            )
        )
    layouts.append(
        DriveLayout(
            key="x4_diff_overlay",
            label="X配置4輪へ2輪向きを重ねた固定輪",
            family="x4_fixed_overlay",
            wheel_radius_m=0.016,
            wheels=tuple(
                _wheel(x, y, 0.0, weight / 4.0, "fixed")
                for x, y in (
                    (x_side, x_side),
                    (-x_side, -x_side),
                    (-x_side, x_side),
                    (x_side, -x_side),
                )
            ),
        )
    )
    layouts.append(
        DriveLayout(
            key="x2_diff_overlay",
            label="X配置対角へ重ねた2輪差速",
            family="x2_fixed_overlay",
            wheel_radius_m=0.016,
            wheels=(
                _wheel(x_side, x_side, 0.0, weight / 2.0, "fixed"),
                _wheel(-x_side, -x_side, 0.0, weight / 2.0, "fixed"),
            ),
        )
    )
    return {layout.key: layout for layout in layouts}


def perturb_layout_manufacturing(
    layout: DriveLayout,
    rng: np.random.Generator,
    *,
    motor_torque_tolerance: float = 0.05,
    mount_angle_tolerance_deg: float = 1.5,
    normal_force_tolerance: float = 0.15,
    wheel_radius_tolerance: float = 0.01,
) -> DriveLayout:
    """Return one bounded manufacturing-variation instance of a layout.

    The defaults are screening tolerances, not measured production capability:
    motor gain +/-5%, printed/slotted wheel azimuth +/-1.5 deg, per-wheel
    preload or load imbalance +/-15%, and per-wheel radius +/-1%.  Per-wheel errors
    are independent because differential errors create yaw and lateral drift.
    Contact-height error is excluded here because a fixed machined mount does
    not re-optimize its tangent angle when the shell contact moves.
    """
    angle_tolerance = math.radians(mount_angle_tolerance_deg)
    wheels = tuple(
        replace(
            wheel,
            drive_angle_rad=wheel.drive_angle_rad + rng.uniform(-angle_tolerance, angle_tolerance),
            normal_force_n=max(0.05, wheel.normal_force_n * (1.0 + rng.uniform(-normal_force_tolerance, normal_force_tolerance))),
            motor_scale=max(0.5, wheel.motor_scale * (1.0 + rng.uniform(-motor_torque_tolerance, motor_torque_tolerance))),
            radius_scale=max(0.5, wheel.radius_scale * (1.0 + rng.uniform(-wheel_radius_tolerance, wheel_radius_tolerance))),
        )
        for wheel in layout.wheels
    )
    return replace(layout, wheels=wheels)


def wrench_capabilities(layout: DriveLayout) -> dict[str, float | int]:
    matrix = layout.wrench_matrix(0.0)
    limits = layout.motor_torque_limits_nm()
    bounds = [(-float(limit), float(limit)) for limit in limits]

    def maximum(row: int) -> float:
        equality_rows = [index for index in range(3) if index != row]
        result = linprog(
            -matrix[row],
            A_eq=matrix[equality_rows],
            b_eq=np.zeros(len(equality_rows)),
            bounds=bounds,
            method="highs",
        )
        if not result.success:
            return 0.0
        value = float(-result.fun)
        return 0.0 if abs(value) < 1e-12 else value

    return {
        "planar_x_max_nm": maximum(0),
        "planar_y_max_nm": maximum(1),
        "yaw_max_nm": maximum(2),
        "planar_rank": int(np.linalg.matrix_rank(matrix[:2], tol=1e-10)),
        "wrench_rank": int(np.linalg.matrix_rank(matrix, tol=1e-10)),
        "motor_torque_limit_min_mnm": float(np.min(limits) * 1000.0),
        "motor_torque_limit_max_mnm": float(np.max(limits) * 1000.0),
    }


def x_orientation_sweep(preload_n: float = 1.0) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for orientation in range(0, 91, 5):
        layout = make_x_layout(
            f"sweep_{orientation}",
            f"X sweep {orientation}",
            float(orientation),
            preload_n=preload_n,
        )
        capability = wrench_capabilities(layout)
        rows.append(
            {
                "orientation_deg": float(orientation),
                **capability,
                **spherical_contact_summary(layout),
                "min_planar_max_nm": float(min(capability["planar_x_max_nm"], capability["planar_y_max_nm"])),
                "axial_radial_slip_index": layout.axial_radial_slip_index(),
            }
        )
    return rows


@dataclass(frozen=True)
class LayoutRun:
    time_s: np.ndarray
    state: np.ndarray
    reference_x_m: np.ndarray
    reference_y_m: np.ndarray
    desired_wrench_nm: np.ndarray
    achieved_wrench_nm: np.ndarray
    motor_torque_nm: np.ndarray
    saturation: np.ndarray
    acceleration_xy_m_s2: np.ndarray


def _smooth_noise(rng: np.random.Generator, count: int, dt_s: float, sigma: float, tau_s: float) -> np.ndarray:
    if sigma == 0.0:
        return np.zeros(count)
    alpha = math.exp(-dt_s / tau_s)
    drive = sigma * math.sqrt(max(0.0, 1.0 - alpha * alpha))
    noise = np.zeros(count)
    for index in range(1, count):
        noise[index] = alpha * noise[index - 1] + drive * rng.normal()
    return noise


def _pulse(t: float, start: float, duration: float) -> float:
    if t < start or t > start + duration:
        return 0.0
    u = (t - start) / duration
    return math.sin(math.pi * u) ** 2


def simulate_layout(
    layout: DriveLayout,
    params: StabilityParameters | None = None,
    *,
    seed: int = 0,
    duration_s: float = 4.0,
    distance_m: float = 0.12,
    sample_rate_hz: float = 500.0,
    slip_velocity_scale_m_s: float = 0.05,
    noise_normal_scaling_exponent: float = 1.0,
    controller_layout: DriveLayout | None = None,
    steer_lateral_with_yaw: bool | None = None,
    steer_lateral_gain_rad_per_m: float = 80.0,
    steer_lateral_rate_gain_s: float = 0.5,
) -> LayoutRun:
    """Simulate straight-line stable running with lateral disturbances.

    The target is a 0.12 m x move in 2.2 s.  Wheel traction noise is independent
    per wheel, while bump pulses are common external torques.  The controller is
    the PR #39 baseline position/velocity/tilt feedback in x and y, plus a
    yaw loop.  Layouts without lateral actuation steer small lateral errors
    through a bounded yaw reference, as a real differential driver would;
    omni layouts correct lateral error directly.  Layout differences enter
    through the achievable wheel wrench, motor saturation, noise mapping,
    and regularized axial side friction.
    """
    params = StabilityParameters() if params is None else params
    controller_layout = layout if controller_layout is None else controller_layout
    plant = params.plant()
    gains = design_controller_gains(params)
    reference = TrapezoidalReference1D(distance_m, start_time_s=0.25, duration_s=2.2)
    integration_dt_s = 0.001
    dt_s = 1.0 / sample_rate_hz
    sample_interval = int(round(dt_s / integration_dt_s))
    if not math.isclose(sample_interval * integration_dt_s, dt_s, abs_tol=1e-12):
        raise ValueError("sample_rate_hz must divide the 1 ms integration step")
    sample_count = int(round(duration_s * sample_rate_hz)) + 1
    time_values = np.linspace(0.0, duration_s, sample_count)
    noise_count = int(round(duration_s / integration_dt_s)) + 1
    noise_times = np.linspace(0.0, duration_s, noise_count)
    planar_scale = layout.sphere_radius_m / layout.wheel_radius_m
    # Match the PR #39 x-axis noise variance for a two-wheel baseline after the
    # independent wheel noises sum.  Traction fluctuation is scaled by normal
    # force, so four load-bearing wheels get partial averaging while the
    # lightly preloaded omni wheels get lower absolute noise and lower traction
    # authority.  This is a screening assumption, not a measured contact law.
    motor_noise_sigma = params.traction_noise_nm / planar_scale / math.sqrt(2.0)
    reference_normal_n = params.internal_mass_kg * params.gravity_m_s2 / 2.0
    wheel_noise = np.column_stack(
        [
            _smooth_noise(
                np.random.default_rng(np.random.SeedSequence([seed, 1000 + index])),
                noise_count,
                integration_dt_s,
                motor_noise_sigma * (wheel.normal_force_n / reference_normal_n) ** noise_normal_scaling_exponent,
                params.traction_noise_tau_s,
            )
            for index, wheel in enumerate(layout.wheels)
        ]
    )
    noise_yaw = _smooth_noise(
        np.random.default_rng(np.random.SeedSequence([seed, 2000])),
        noise_count,
        integration_dt_s,
        0.0008,
        0.08,
    )
    base_wrench_matrix = layout.wrench_matrix(0.0)
    if steer_lateral_with_yaw is None:
        steer_lateral_with_yaw = all(wheel.wheel_kind == "fixed" for wheel in controller_layout.wheels)
    _nominal_wrench_matrix, controller_pinv = _allocation_matrices(controller_layout)
    controller_motor_limits = controller_layout.motor_torque_limits_nm()
    actual_motor_limits = layout.motor_torque_limits_nm()

    def allocate_fast(desired_wrench_nm: np.ndarray, yaw_rad: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        rotation = _planar_yaw_rotation(yaw_rad)
        desired = rotation.T @ desired_wrench_nm
        raw = controller_pinv @ desired
        commanded = np.clip(raw, -controller_motor_limits, controller_motor_limits)
        motor = np.clip(commanded, -actual_motor_limits, actual_motor_limits)
        achieved = rotation @ (base_wrench_matrix @ motor)
        saturation = np.abs(commanded) >= actual_motor_limits - 1e-12
        return achieved, motor, saturation

    def wrench_matrix_at(yaw_rad: float) -> np.ndarray:
        rotation = _planar_yaw_rotation(yaw_rad)
        planar = rotation[:2, :2] @ base_wrench_matrix[:2]
        return np.vstack((planar, base_wrench_matrix[2]))

    contacts = _omni_contacts(layout)
    passive_entries = []
    for index, wheel in enumerate(layout.wheels):
        direction_body = np.array([math.cos(wheel.drive_angle_rad), math.sin(wheel.drive_angle_rad)])
        free_direction_body = np.array([-direction_body[1], direction_body[0]])
        friction_coefficient = layout.fixed_side_friction
        position_body = np.array([wheel.x_m, wheel.y_m])
        if wheel.wheel_kind == "omni":
            contact = contacts[index]
            if contact is None:
                raise ValueError("missing omni contact geometry")
            axle_horizontal = contact.axle_direction[:2]
            horizontal_freedom = float(np.linalg.norm(axle_horizontal))
            if horizontal_freedom > 1e-9:
                free_direction_body = axle_horizontal / horizontal_freedom
            friction_coefficient = layout.omni_axial_friction * horizontal_freedom
            position_body = contact.contact_point_m[:2]
        passive_entries.append((free_direction_body, position_body, friction_coefficient, wheel.normal_force_n))
    passive_entries = tuple(passive_entries)

    def passive_fast(
        velocity_xy_m_s: np.ndarray,
        yaw_rad: float,
        yaw_rate_rad_s: float,
    ) -> np.ndarray:
        cosine = math.cos(yaw_rad)
        sine = math.sin(yaw_rad)
        rotation = np.array([[cosine, -sine], [sine, cosine]])
        force_xy = np.zeros(2)
        yaw_torque = 0.0
        for free_direction_body, position_body, friction_coefficient, normal_force in passive_entries:
            free_direction = rotation @ free_direction_body
            position = rotation @ position_body
            rotational_velocity = np.array([-yaw_rate_rad_s * position[1], yaw_rate_rad_s * position[0]])
            slip_speed = float((velocity_xy_m_s + rotational_velocity) @ free_direction)
            force = (
                -friction_coefficient
                * normal_force
                * math.tanh(slip_speed / slip_velocity_scale_m_s)
                * free_direction
            )
            force_xy += force
            yaw_torque += float(position[0] * force[1] - position[1] * force[0])
        return np.array(
            [
                layout.sphere_radius_m * force_xy[0],
                layout.sphere_radius_m * force_xy[1],
                yaw_torque,
            ]
        )

    mass_a = plant.translation_mass
    coupling_b = plant.coupling
    inertia_c = plant.pendulum_inertia
    gravity_stiffness = plant.gravity_stiffness
    rolling_damping = plant.rolling_damping_n_s_per_m
    tilt_damping = params.tilt_damping_nm_s_per_rad
    yaw_inertia = 0.0008
    yaw_damping = 0.0144  # equivalent linear damping at 1 rad/s from shell contact estimate
    yaw_position_gain = 0.025
    yaw_rate_gain = 0.010
    yaw_torque_limit = 0.04

    def reference_at(t: float) -> tuple[float, float]:
        return reference.at(t)

    def noise_at(values: np.ndarray, t: float) -> float:
        return float(np.interp(t, noise_times, values))

    def wheel_noise_at(t: float) -> np.ndarray:
        return np.asarray(
            [np.interp(t, noise_times, wheel_noise[:, index]) for index in range(len(layout.wheels))],
            dtype=float,
        )

    yaw_reference_limit_rad = math.radians(8.0)

    def lateral_yaw_reference(y_m: float, vy_m_s: float) -> float:
        if not steer_lateral_with_yaw:
            return 0.0
        return float(
            np.clip(
                -steer_lateral_gain_rad_per_m * y_m - steer_lateral_rate_gain_s * vy_m_s,
                -yaw_reference_limit_rad,
                yaw_reference_limit_rad,
            )
        )

    def yaw_control_torque(y_m: float, vy_m_s: float, yaw_rad: float, yaw_rate_rad_s: float) -> float:
        yaw_reference = lateral_yaw_reference(y_m, vy_m_s)
        desired = -yaw_position_gain * (yaw_rad - yaw_reference) - yaw_rate_gain * yaw_rate_rad_s
        return float(np.clip(desired, -yaw_torque_limit, yaw_torque_limit))

    def control(state: np.ndarray, t: float) -> tuple[np.ndarray, np.ndarray]:
        x, vx, theta_x, omega_x, y, vy, theta_y, omega_y, yaw, yaw_rate = state
        ref_x, ref_vx = reference_at(t)
        desired_x = -gains.position * (x - ref_x) - gains.velocity * (vx - ref_vx) - gains.tilt * theta_x
        desired_y = -gains.position * y - gains.velocity * vy - gains.tilt * theta_y
        desired_x = float(np.clip(desired_x, -params.torque_limit_nm, params.torque_limit_nm))
        desired_y = float(np.clip(desired_y, -params.torque_limit_nm, params.torque_limit_nm))
        desired_yaw = yaw_control_torque(y, vy, yaw, yaw_rate)
        desired = np.array([desired_x, desired_y, desired_yaw])
        achieved, motor, saturation = allocate_fast(desired, yaw)
        return achieved, np.concatenate((motor, saturation.astype(float)))

    def axis_derivative(
        velocity: float,
        theta: float,
        omega: float,
        torque_nm: float,
        external_force_n: float = 0.0,
        external_pendulum_torque_nm: float = 0.0,
    ) -> tuple[float, float]:
        cosine = math.cos(theta)
        coupling_cos = coupling_b * cosine
        determinant = mass_a * inertia_c - coupling_cos * coupling_cos
        translation_rhs = (
            torque_nm / params.sphere_radius_m
            + external_force_n
            - rolling_damping * velocity
            + coupling_b * math.sin(theta) * omega * omega
        )
        pendulum_rhs = torque_nm + external_pendulum_torque_nm - tilt_damping * omega - gravity_stiffness * math.sin(theta)
        position_ddot = (inertia_c * translation_rhs - coupling_cos * pendulum_rhs) / determinant
        theta_ddot = (mass_a * pendulum_rhs - coupling_cos * translation_rhs) / determinant
        return position_ddot, theta_ddot

    def rhs(t: float, state: np.ndarray) -> np.ndarray:
        x, vx, theta_x, omega_x, y, vy, theta_y, omega_y, yaw, yaw_rate = state
        del x, y
        achieved, _packed = control(state, t)
        bump_x = params.bump_torque_nm * (_pulse(t, 0.95, 0.055) - 0.65 * _pulse(t, 1.65, 0.05))
        bump_y = params.bump_torque_nm * (0.75 * _pulse(t, 1.20, 0.06) - 0.55 * _pulse(t, 2.15, 0.055))
        noise_wrench = wrench_matrix_at(yaw) @ wheel_noise_at(t)
        passive_wrench = passive_fast(np.array([vx, vy]), yaw, yaw_rate)
        torque_x = achieved[0] + noise_wrench[0]
        torque_y = achieved[1] + noise_wrench[1]
        passive_force_x = passive_wrench[0] / layout.sphere_radius_m
        passive_force_y = passive_wrench[1] / layout.sphere_radius_m
        x_ddot, theta_x_ddot = axis_derivative(vx, theta_x, omega_x, torque_x, passive_force_x, bump_x)
        y_ddot, theta_y_ddot = axis_derivative(vy, theta_y, omega_y, torque_y, passive_force_y, bump_y)
        yaw_acceleration = (
            achieved[2]
            + noise_wrench[2]
            + passive_wrench[2]
            + noise_at(noise_yaw, t)
            - yaw_damping * yaw_rate
        ) / yaw_inertia
        return np.array(
            [vx, x_ddot, omega_x, theta_x_ddot, vy, y_ddot, omega_y, theta_y_ddot, yaw_rate, yaw_acceleration]
        )

    steps = int(round(duration_s / integration_dt_s))
    state = np.zeros((sample_count, 10))
    acceleration = np.zeros((sample_count, 2))
    desired_rows = np.zeros((sample_count, 3))
    achieved_rows = np.zeros((sample_count, 3))
    motor_rows = np.zeros((sample_count, len(layout.wheels)))
    saturation_rows = np.zeros((sample_count, len(layout.wheels)))
    current = np.zeros(10)
    for step in range(steps):
        t = step * integration_dt_s
        first = rhs(t, current)
        midpoint = rhs(t + 0.5 * integration_dt_s, current + 0.5 * integration_dt_s * first)
        current = current + integration_dt_s * midpoint
        sample_index = (step + 1) // sample_interval
        if (step + 1) % sample_interval == 0 and sample_index < sample_count:
            state[sample_index] = current
            acceleration[sample_index] = (midpoint[1], midpoint[5])
            x, vx, theta_x, _omega_x, y, vy, theta_y, _omega_y, yaw, yaw_rate = current
            ref_x, ref_vx = reference_at(t + integration_dt_s)
            desired_x = np.clip(
                -gains.position * (x - ref_x) - gains.velocity * (vx - ref_vx) - gains.tilt * theta_x,
                -params.torque_limit_nm,
                params.torque_limit_nm,
            )
            desired_y = np.clip(
                -gains.position * y - gains.velocity * vy - gains.tilt * theta_y,
                -params.torque_limit_nm,
                params.torque_limit_nm,
            )
            desired_yaw = yaw_control_torque(y, vy, yaw, yaw_rate)
            desired = np.array([desired_x, desired_y, desired_yaw])
            achieved, motor, saturation = allocate_fast(desired, yaw)
            desired_rows[sample_index] = desired
            achieved_rows[sample_index] = achieved
            motor_rows[sample_index] = motor
            saturation_rows[sample_index] = saturation

    reference_x = np.zeros(sample_count)
    reference_y = np.zeros(sample_count)
    for index, t in enumerate(time_values):
        reference_x[index], _reference_vx = reference_at(t)
    return LayoutRun(
        time_s=time_values,
        state=state,
        reference_x_m=reference_x,
        reference_y_m=reference_y,
        desired_wrench_nm=desired_rows,
        achieved_wrench_nm=achieved_rows,
        motor_torque_nm=motor_rows,
        saturation=saturation_rows,
        acceleration_xy_m_s2=acceleration,
    )


def evaluate_layout_run(run: LayoutRun, params: StabilityParameters | None = None) -> dict[str, float | bool]:
    params = StabilityParameters() if params is None else params
    state = run.state
    tilt = np.linalg.norm(state[:, [2, 6]], axis=1)
    tilt_rate = np.linalg.norm(state[:, [3, 7]], axis=1)
    position_error = np.linalg.norm(
        np.column_stack((state[:, 0] - run.reference_x_m, state[:, 4] - run.reference_y_m)),
        axis=1,
    )
    lateral_error = np.abs(state[:, 4] - run.reference_y_m)
    acceleration = np.linalg.norm(run.acceleration_xy_m_s2, axis=1)
    max_head_shear = params.head_mass_kg * float(np.max(acceleration))
    magnetic_restore_5mm = 0.19
    wrench_error = np.linalg.norm(run.achieved_wrench_nm - run.desired_wrench_nm, axis=1)
    return {
        "finite": bool(np.all(np.isfinite(state))),
        "max_tilt_deg": float(np.rad2deg(np.max(tilt))),
        "max_tilt_rate_deg_s": float(np.rad2deg(np.max(tilt_rate))),
        "rms_tilt_rate_deg_s": float(np.rad2deg(np.sqrt(np.mean(tilt_rate * tilt_rate)))),
        "max_lateral_error_mm": float(np.max(lateral_error) * 1000.0),
        "rms_lateral_error_mm": float(np.sqrt(np.mean(lateral_error * lateral_error)) * 1000.0),
        "final_position_error_mm": float(position_error[-1] * 1000.0),
        "max_abs_yaw_deg": float(np.rad2deg(np.max(np.abs(state[:, 8])))),
        "final_abs_yaw_deg": float(np.rad2deg(abs(state[-1, 8]))),
        "max_acceleration_m_s2": float(np.max(acceleration)),
        "max_head_shear_n": float(max_head_shear),
        "head_shear_margin_at_5mm": float(magnetic_restore_5mm / max(max_head_shear, 1e-9)),
        "motor_saturation_fraction": float(np.mean(run.saturation)),
        "max_wrench_error_mnm": float(np.max(wrench_error) * 1000.0),
        "rms_wrench_error_mnm": float(np.sqrt(np.mean(wrench_error * wrench_error)) * 1000.0),
    }


def _worker(payload: tuple[str, tuple[int, ...], StabilityParameters, float, float]) -> dict[str, object]:
    key, seeds, params, slip_velocity_scale, noise_normal_scaling_exponent = payload
    layout = layout_registry()[key]
    rows = []
    for seed in seeds:
        run = simulate_layout(
            layout,
            params,
            seed=seed,
            slip_velocity_scale_m_s=slip_velocity_scale,
            noise_normal_scaling_exponent=noise_normal_scaling_exponent,
        )
        rows.append(evaluate_layout_run(run, params))

    def medspread(field: str) -> dict[str, float]:
        values = np.asarray([row[field] for row in rows], dtype=float)
        return {"median": float(np.median(values)), "min": float(np.min(values)), "max": float(np.max(values))}

    metric_names = [
        "max_tilt_deg",
        "max_tilt_rate_deg_s",
        "rms_tilt_rate_deg_s",
        "max_lateral_error_mm",
        "rms_lateral_error_mm",
        "final_position_error_mm",
        "max_abs_yaw_deg",
        "final_abs_yaw_deg",
        "max_acceleration_m_s2",
        "head_shear_margin_at_5mm",
        "motor_saturation_fraction",
        "max_wrench_error_mnm",
        "rms_wrench_error_mnm",
    ]
    return {
        "key": key,
        "label": layout.label,
        "family": layout.family,
        "wheel_count": len(layout.wheels),
        "capabilities": wrench_capabilities(layout),
        "finite": all(bool(row["finite"]) for row in rows),
        "seeds": rows,
        "summary": {name: medspread(name) for name in metric_names},
    }


def run_layout_campaign(
    seeds: Iterable[int] = (0, 1, 2, 3, 4),
    jobs: int = 4,
    *,
    params: StabilityParameters | None = None,
    slip_velocity_scale_m_s: float = 0.05,
    layout_keys: Iterable[str] | None = None,
    noise_normal_scaling_exponent: float = 1.0,
) -> dict[str, object]:
    layouts = layout_registry()
    params = StabilityParameters() if params is None else params
    selected = tuple(layouts) if layout_keys is None else tuple(layout_keys)
    seed_tuple = tuple(int(seed) for seed in seeds)
    payloads = [(key, seed_tuple, params, slip_velocity_scale_m_s, noise_normal_scaling_exponent) for key in selected]
    if jobs <= 1:
        rows = [_worker(payload) for payload in payloads]
    else:
        with ProcessPoolExecutor(max_workers=jobs) as executor:
            rows = list(executor.map(_worker, payloads, chunksize=1))
    return {
        "model": "reduced_order_spherical_contact_layout_screening_v2",
        "seed_count": len(seed_tuple),
        "seeds": list(seed_tuple),
        "parameters": asdict(params),
        "slip_velocity_scale_m_s": slip_velocity_scale_m_s,
        "noise_normal_scaling_exponent": noise_normal_scaling_exponent,
        "layouts": rows,
        "x_orientation_sweep": x_orientation_sweep(),
        "notes": [
            "Disturbance torques and the rolling-sphere plant are common across layouts.",
            "Omni X/cross wheels use 1 N per-wheel preload; fixed 2/4-wheel layouts carry the internal mass.",
            "Omni wheel wrenches use the spherical tangent basis at the CAD contact elevation; "
            "high orientations require tilted axles and lose planar rolling authority.",
            "Axial side friction is a regularized Coulomb approximation; "
            "slip stiffness, suspension compliance, and contact-patch deformation are not modeled.",
            "All-fixed layouts steer lateral error through a bounded yaw reference instead of direct lateral actuation.",
            "CPU is sufficient because the 1 ms scalar model is not GPU-bound.",
        ],
    }


def campaign_markdown_table(result: dict[str, object]) -> str:
    lines = [
        "| layout | スウェー速度 deg/s | 最大傾き deg | 横誤差 mm | 最終位置誤差 mm | 最大ヨー deg | 頭部マージン | 独立ヨー mN·m |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in result["layouts"]:
        summary = row["summary"]
        capability = row["capabilities"]
        lines.append(
            "| {label} | {sway:.1f} | {tilt:.1f} | {lateral:.2f} | {final:.2f} | {yaw:.1f} | {head:.1f}倍 | {yawcap:.1f} |".format(
                label=row["label"],
                sway=summary["max_tilt_rate_deg_s"]["median"],
                tilt=summary["max_tilt_deg"]["median"],
                lateral=summary["max_lateral_error_mm"]["median"],
                final=summary["final_position_error_mm"]["median"],
                yaw=summary["max_abs_yaw_deg"]["median"],
                head=summary["head_shear_margin_at_5mm"]["median"],
                yawcap=max(0.0, capability["yaw_max_nm"]) * 1000.0,
            )
        )
    return "\n".join(lines) + "\n"
