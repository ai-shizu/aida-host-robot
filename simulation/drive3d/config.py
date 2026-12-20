"""Configuration for the three-dimensional AIDA drive simulation."""

from __future__ import annotations

from dataclasses import dataclass, replace

from simulation.diff_drive_mass import DIFF_DRIVE_MASS


@dataclass(frozen=True)
class MagnetSpec:
    """Hard-bot mast-magnet option dimensions and catalog pull data."""

    key: str
    diameter_m: float
    thickness_m: float
    center_spacing_m: float
    total_gap_m: float
    catalog_pull_each_kgf: float
    cap_length_m: float
    cap_width_m: float
    cap_height_m: float
    cap_top_above_sphere_center_m: float
    measured_nominal_force_n: float

    @property
    def catalog_pair_pull_n(self) -> float:
        return 2.0 * self.catalog_pull_each_kgf * 9.80665


# Mast dimensions are from cad/output/validation.json and head-side gaps from
# cad/output/head_validation.json.  The total magnetic gap includes the 2.5 mm
# shell, mast resin, and head resin; it is not an air gap.
MAGNET_SPECS = {
    "a20x5": MagnetSpec(
        key="a20x5",
        diameter_m=0.020,
        thickness_m=0.005,
        center_spacing_m=0.0220,
        total_gap_m=0.019497200150442076,
        catalog_pull_each_kgf=5.7,
        cap_length_m=0.0450,
        cap_width_m=0.0230,
        cap_height_m=0.0188,
        cap_top_above_sphere_center_m=0.06812024376045112,
        measured_nominal_force_n=4.03,
    ),
    "b15x3": MagnetSpec(
        key="b15x3",
        diameter_m=0.015,
        thickness_m=0.003,
        center_spacing_m=0.0165,
        total_gap_m=0.01801,
        catalog_pull_each_kgf=2.6,
        cap_length_m=0.0345,
        cap_width_m=0.0180,
        cap_height_m=0.0168,
        cap_top_above_sphere_center_m=0.069617948706278,
        measured_nominal_force_n=1.01,
    ),
}


def magnet_gap_force_scale(spec: MagnetSpec, gap_m: float, gap_power: float) -> float:
    return ((spec.thickness_m + spec.total_gap_m) / max(spec.thickness_m + gap_m, 1e-9)) ** gap_power


@dataclass(frozen=True)
class Drive3DParameters:
    # Production-sphere geometry from cad/generate_drive_unit.py.
    sphere_radius_m: float = 0.075
    shell_thickness_m: float = 0.0025
    shell_mass_kg: float = 0.22
    chassis_mass_kg: float = 0.40
    wheel_mass_kg: float = 0.015
    head_mass_kg: float = 0.058
    chassis_com_below_center_m: float = 0.025
    # Ballast is additional mass in the low keel cavity.  It shifts the
    # chassis COM downward instead of only scaling the total mass.
    keel_ballast_mass_kg: float = 0.0
    keel_ballast_center_below_chassis_origin_m: float = 0.03175

    drive_layout: str = "cross4"
    wheel_radius_m: float = 0.01905
    wheel_half_width_m: float = 0.0117
    differential_wheel_radius_m: float = 0.016
    differential_wheel_half_width_m: float = 0.0035
    # Full Pololu 32x7 mm half width by default; narrower values are sensitivity surrogates.
    differential_tire_contact_half_width_m: float = 0.0035
    # Effective contact compliance surrogate, not a measured material constant.
    internal_contact_time_constant_s: float = 0.02
    # Silicone radial-compression sensitivity surrogate; zero keeps the rigid CAD envelope.
    differential_tire_radial_compression_m: float = 0.0
    differential_contact_half_track_m: float = 0.025
    differential_wheel_x_offset_m: float = 0.0065
    # CAD-derived mass properties of the PR #34/#48 differential cart
    # (simulation/diff_drive_mass.py: design estimates, pre-purchase; lead
    # ballast at 80% cavity fill).  Used only when drive_layout is
    # "differential2"; cross4 keeps the shared legacy values above.
    differential_chassis_mass_kg: float = DIFF_DRIVE_MASS.chassis_mass_kg
    differential_chassis_com_below_center_m: float = DIFF_DRIVE_MASS.chassis_com_below_center_m
    differential_wheel_mass_kg: float = DIFF_DRIVE_MASS.wheel_mass_kg
    differential_chassis_inertia_x_kgm2: float = DIFF_DRIVE_MASS.chassis_inertia_com_x_kgm2
    differential_chassis_inertia_y_kgm2: float = DIFF_DRIVE_MASS.chassis_inertia_com_y_kgm2
    differential_chassis_inertia_z_kgm2: float = DIFF_DRIVE_MASS.chassis_inertia_com_z_kgm2
    contact_elevation_deg: float = -10.0
    wheel_preload_m: float = 0.0001
    wheel_friction: float = 0.03
    # Silicone tire friction of the Pololu 32x7 mm wheels on smooth acrylic.
    # Published coefficients for silicone rubber on hard plastics span roughly
    # 0.3-1.5; 1.0 is the plausible center.  Design estimate, pre-purchase --
    # the omni wheels of the cross layout keep their own lower value above.
    differential_wheel_friction: float = 1.0
    # Smooth acrylic inner surface of the shell.  Independent of the tire
    # friction so friction sensitivity runs isolate the tire parameter.
    inner_surface_friction: float = 0.5
    # Resin mast-cap sliding friction against the shell interior.  This is a
    # design estimate until cap-material bench measurements arrive.
    mast_cap_friction: float = 0.5
    omni_axial_friction: float = 0.03
    omni_drive_friction: float = 0.8
    traction_normal_force_n: float = 1.0
    x_traction_sign: float = 1.0
    y_traction_sign: float = -1.0
    traction_effectiveness: float = 3.0
    shell_friction: float = 0.9
    shell_floor_torsional_friction: float = 0.01
    shell_floor_rolling_friction: float = 0.001
    inner_bead_count: int = 3072
    inner_bead_radius_m: float = 0.004
    # Contact geometry representation only; "beads" keeps the legacy discrete
    # shell and "smooth" uses a continuous spherical interior for comparison.
    inner_surface_model: str = "beads"

    motor_rated_torque_nm: float = 0.0343
    motor_rated_speed_rad_s: float = 18.8495559215  # 180 rpm rated output speed
    motor_time_constant_s: float = 0.04
    motor_torque_scale: float = 1.0
    wheel_damping_nm_s: float = 0.0002
    wheel_friction_loss_nm: float = 0.0001
    # False removes the active velocity actuators while keeping wheel contact,
    # damping, and friction loss; used for control-off stationary diagnostics.
    wheel_motor_actuators_enabled: bool = True

    settle_time_s: float = 0.8
    control_dt_s: float = 0.005
    physics_dt_s: float = 0.001

    accel_noise_m_s2: float = 0.05
    gyro_noise_rad_s: float = 0.005
    encoder_noise_rad_s: float = 0.02
    encoder_traction_fraction: float = 1.0
    imu_dropout_probability: float = 0.0
    encoder_stall_fault_enabled: bool = False
    simulated_encoder_stall: bool = False
    controller_max_speed_m_s: float = 0.20
    controller_normal_acceleration_m_s2: float = 0.12
    controller_head_retention_startup_time_s: float = 10.0
    controller_head_retention_torque_ramp_s: float = 10.0
    controller_head_retention_acceleration_limit_m_s2: float = 0.002
    controller_head_retention_speed_limit_m_s: float = 0.01
    controller_head_retention_torque_limit_nm: float = 0.0005
    controller_head_retention_position_gain_scale: float = 0.0
    controller_head_retention_velocity_gain_scale: float = 0.0
    controller_head_retention_tilt_gain_scale: float = 0.05
    controller_head_retention_tilt_rate_gain_scale: float = 0.05
    controller_head_retention_centering_x_gain_m_s_per_rad: float = 0.1
    controller_head_retention_centering_y_gain_m_s_per_rad: float = 0.1
    controller_head_retention_tilt_damping_x_gain_m_per_rad: float = 0.0
    controller_head_retention_tilt_damping_y_gain_m_per_rad: float = 0.0
    controller_head_retention_release_time_s: float = 3.0
    controller_head_retention_operation_acceleration_limit_m_s2: float = 0.06
    controller_head_retention_operation_speed_limit_m_s: float = 0.055
    controller_head_retention_operation_torque_limit_nm: float = 0.005

    # The φ15 nominal coupling uses the updated same-polarity Hard Bot design:
    # 1.01 N at the 18.01 mm effective magnet-face gap.  The normal-force gap
    # exponent remains a placeholder until bench measurements arrive.
    magnet_option: str = "b15x3"
    magnet_force_scale: float = 1.0
    magnet_gap_power: float = 2.2062145660470014
    magnet_lateral_decay_m: float = 0.012
    # Same-polarity φ15 pair lateral restoring force from Hard Bot's updated
    # magnetic calculation.  Scale/interpolate these calibration points when
    # the 12/21 bench measurements arrive.
    magnet_lateral_offsets_m: tuple[float, ...] = (0.0, 0.005, 0.010, 0.015, 0.020)
    magnet_lateral_forces_n: tuple[float, ...] = (0.0, 0.19, 0.30, 0.34, 0.36)
    magnet_lateral_force_scale: float = 1.0
    magnet_detach_lateral_scale: float = 1.25
    # CAD recesses both magnet options 0.3 mm plus the added 12.0 mm below the
    # cap top; the magnetic force anchor is the magnet face, not the resin cap.
    mast_magnet_face_recess_m: float = 0.0123

    # The functional head core is about 45 mm tall and 91 mm in diameter.  Its
    # contacts are three 1 mm thick PTFE pads on the spherical underside, not
    # rollers or a continuous spherical contact.
    head_radius_m: float = 0.0455
    head_height_m: float = 0.040
    head_com_above_shell_top_m: float = 0.018
    head_magnet_face_below_com_m: float = 0.017672051293722
    head_shell_friction: float = 0.15
    ptfe_pad_radius_m: float = 0.004
    ptfe_pad_contact_sphere_radius_m: float = 0.0005
    ptfe_pad_thickness_m: float = 0.001
    ptfe_pad_compression_m: float = 0.0002
    ptfe_pad_positions_xy_m: tuple[tuple[float, float], ...] = (
        (-0.018, -0.017),
        (0.018, -0.017),
        (0.0, 0.013),
    )

    gravity_m_s2: float = 9.81

    @property
    def inner_radius_m(self) -> float:
        return self.sphere_radius_m - self.shell_thickness_m

    @property
    def total_internal_mass_kg(self) -> float:
        return self.active_chassis_mass_kg + self.wheel_count * self.active_wheel_mass_kg

    @property
    def wheel_count(self) -> int:
        return 2 if self.drive_layout == "differential2" else 4

    @property
    def active_wheel_radius_m(self) -> float:
        return self.differential_wheel_radius_m if self.drive_layout == "differential2" else self.wheel_radius_m

    @property
    def active_wheel_half_width_m(self) -> float:
        return self.differential_wheel_half_width_m if self.drive_layout == "differential2" else self.wheel_half_width_m

    @property
    def active_chassis_mass_kg(self) -> float:
        return self.differential_chassis_mass_kg if self.drive_layout == "differential2" else self.chassis_mass_kg

    @property
    def active_chassis_com_below_center_m(self) -> float:
        return self.differential_chassis_com_below_center_m if self.drive_layout == "differential2" else self.chassis_com_below_center_m

    @property
    def active_wheel_mass_kg(self) -> float:
        return self.differential_wheel_mass_kg if self.drive_layout == "differential2" else self.wheel_mass_kg

    @property
    def active_wheel_friction(self) -> float:
        return self.differential_wheel_friction if self.drive_layout == "differential2" else self.wheel_friction

    @property
    def magnet_spec(self) -> MagnetSpec:
        return MAGNET_SPECS[self.magnet_option]

    @property
    def mast_magnet_anchor_above_chassis_origin_m(self) -> float:
        return (
            self.magnet_spec.cap_top_above_sphere_center_m
            - self.mast_magnet_face_recess_m
            + self.active_chassis_com_below_center_m
        )

    @property
    def chassis_com_local_z_m(self) -> float:
        if self.chassis_mass_kg <= 0.0:
            return 0.0
        ballast_z = -self.keel_ballast_center_below_chassis_origin_m
        return self.keel_ballast_mass_kg * ballast_z / self.chassis_mass_kg

    @property
    def magnet_nominal_gap_m(self) -> float:
        return self.magnet_spec.total_gap_m

    @property
    def magnet_nominal_force_n(self) -> float:
        spec = self.magnet_spec
        return spec.measured_nominal_force_n * self.magnet_force_scale

    @property
    def head_detach_lateral_m(self) -> float:
        return self.magnet_spec.center_spacing_m * self.magnet_detach_lateral_scale

    def with_overrides(self, **overrides: float | int | str | bool) -> Drive3DParameters:
        return replace(self, **overrides)


DEFAULT_PARAMETERS = Drive3DParameters()
