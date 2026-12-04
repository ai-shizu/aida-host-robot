"""Configuration for the three-dimensional AIDA drive simulation."""

from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Drive3DParameters:
    # Production-sphere geometry from cad/generate_drive_unit.py.
    sphere_radius_m: float = 0.075
    shell_thickness_m: float = 0.0025
    shell_mass_kg: float = 0.22
    chassis_mass_kg: float = 0.42
    wheel_mass_kg: float = 0.015
    head_mass_kg: float = 0.0584
    chassis_com_below_center_m: float = 0.025

    wheel_radius_m: float = 0.01905
    wheel_half_width_m: float = 0.0117
    contact_elevation_deg: float = -10.0
    wheel_preload_m: float = 0.0001
    wheel_friction: float = 0.03
    omni_axial_friction: float = 0.03
    omni_drive_friction: float = 0.8
    traction_normal_force_n: float = 1.0
    x_traction_sign: float = 1.0
    y_traction_sign: float = -1.0
    traction_effectiveness: float = 3.0
    shell_friction: float = 0.9
    inner_bead_count: int = 192
    inner_bead_radius_m: float = 0.004

    motor_rated_torque_nm: float = 0.0343
    motor_free_speed_rad_s: float = 18.8495559215  # 180 rpm rated output speed
    motor_time_constant_s: float = 0.04
    motor_torque_scale: float = 1.0
    wheel_damping_nm_s: float = 0.0002
    wheel_friction_loss_nm: float = 0.0001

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

    # CAD mast cap top for the 15 mm magnet variant: +69.618 mm from the
    # sphere center, hence +94.618 mm from the chassis COM at -25 mm.
    mast_magnet_anchor_above_chassis_com_m: float = 0.094617948706278
    magnet_nominal_force_n: float = 2.0
    magnet_lateral_decay_m: float = 0.012
    magnet_gap_decay_m: float = 0.008
    # The production two-magnet gap is about 5.4-7.5 mm depending on the
    # magnet variant; nominal force is defined at the middle of that range.
    magnet_nominal_gap_m: float = 0.006
    head_magnet_face_below_com_m: float = 0.019382
    head_collision_radius_m: float = 0.020
    head_shell_friction: float = 0.25
    head_detach_lateral_m: float = 0.030

    gravity_m_s2: float = 9.81

    @property
    def inner_radius_m(self) -> float:
        return self.sphere_radius_m - self.shell_thickness_m

    @property
    def total_internal_mass_kg(self) -> float:
        return self.chassis_mass_kg + 4.0 * self.wheel_mass_kg

    def with_overrides(self, **overrides: float | int) -> Drive3DParameters:
        return replace(self, **overrides)


DEFAULT_PARAMETERS = Drive3DParameters()
