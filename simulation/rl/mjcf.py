"""MJCF model for the two-wheel AIDA MJX reinforcement-learning environment."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import mujoco


@dataclass(frozen=True)
class RLModelConfig:
    sphere_radius_m: float = 0.075
    shell_thickness_m: float = 0.0025
    shell_mass_kg: float = 0.22
    base_internal_mass_kg: float = 0.2997
    ballast_mass_kg: float = 0.097
    base_internal_com_z_m: float = -0.02605
    ballast_com_z_m: float = -0.054
    wheel_mass_kg: float = 0.008
    mast_mass_kg: float = 0.008
    head_mass_kg: float = 0.04616
    head_com_above_shell_top_m: float = 0.0104
    head_magnet_face_below_com_m: float = 0.0104
    mast_magnet_face_above_sphere_center_m: float = 0.0570
    wheel_radius_m: float = 0.016
    wheel_half_width_m: float = 0.004
    wheel_track_half_m: float = 0.028
    wheel_preload_m: float = 0.0002
    bead_radius_m: float = 0.006
    beads_per_wheel: int = 96
    wheel_damping_nm_s_per_rad: float = 0.00002
    wheel_friction: float = 0.8
    shell_friction: float = 0.9
    head_shell_friction: float = 0.08
    contact_solref_timeconst_s: float = 0.002
    contact_solimp_scale: float = 1.0
    mass_inertia_scale: float = 1.0
    motor_kv: float = 0.01
    motor_max_speed_rad_s: float = 25.0
    # Per-wheel torque cap used by the velocity actuators.  Set to the rated
    # torque of the purchased drive motor (Akizuki MG12A06E-060310-50, N20,
    # 6 V, 50:1): rated 0.35 kgf*cm = 0.0343 N*m (stall 0.8 kgf*cm =
    # 0.0785 N*m), the same value used by simulation/drive_architectures.py.
    # The earlier 0.003 N*m cap was a conservative head-retention budget, not
    # a motor limit; it stalled in-place turns, so the policy now has to learn
    # smooth commands instead of being hard-capped.
    motor_max_torque_nm: float = 0.0343
    servo_max_torque_nm: float = 0.03
    physics_dt_s: float = 0.001
    gravity_m_s2: float = 9.81
    chassis_com_x_offset_m: float = 0.0
    chassis_com_y_offset_m: float = 0.0
    randomize_chassis_cog: bool = True
    table_tilt_angle_rad: float = 0.0
    table_tilt_azimuth_rad: float = 0.0
    randomize_table_tilt: bool = True

    @property
    def inner_radius_m(self) -> float:
        return self.sphere_radius_m - self.shell_thickness_m

    @property
    def internal_mass_kg(self) -> float:
        return self.base_internal_mass_kg + self.ballast_mass_kg

    @property
    def internal_com_z_m(self) -> float:
        total = self.internal_mass_kg
        return (
            self.base_internal_mass_kg * self.base_internal_com_z_m
            + self.ballast_mass_kg * self.ballast_com_z_m
        ) / total

    @property
    def chassis_mass_kg(self) -> float:
        # The mass budget includes the two wheels and mast.  Their child-body
        # masses are represented explicitly, so they are removed here.
        return max(0.05, self.internal_mass_kg - 2.0 * self.wheel_mass_kg - self.mast_mass_kg)

    def with_overrides(self, **overrides: float | int) -> "RLModelConfig":
        return replace(self, **overrides)


DEFAULT_MODEL_CONFIG = RLModelConfig()


def _wheel_bead_xml(config: RLModelConfig) -> str:
    rows: list[str] = []

    def row(index: int, x: float, y: float, z: float) -> str:
        return (
            f'<geom name="inner_bead_{index}" type="sphere" size="{config.bead_radius_m:.8f}" '
            f'pos="{x:.8f} {y:.8f} {z:.8f}" contype="4" conaffinity="8" '
            f'friction="{config.wheel_friction:.5f} 0.005 0.0002" '
            f'solref="{config.contact_solref_timeconst_s:.6f} 1.0" solimp="{0.90 * config.contact_solimp_scale:.5f} {min(0.999, 0.95 * config.contact_solimp_scale):.5f} 0.001 0.5 2.0" rgba="0.1 0.5 1 0.18"/>'
        )

    index = 0
    # Dense rings sit exactly on the nominal rolling tracks and give smooth
    # contact while driving straight.
    for y in (-config.wheel_track_half_m, config.wheel_track_half_m):
        ring_radius = math.sqrt(max(config.inner_radius_m * config.inner_radius_m - y * y, 1e-12)) + config.bead_radius_m
        for bead_index in range(config.beads_per_wheel):
            theta = 2.0 * math.pi * bead_index / config.beads_per_wheel
            x = ring_radius * math.sin(theta)
            z = -ring_radius * math.cos(theta)
            rows.append(row(index, x, y, z))
            index += 1

    return "\n      ".join(rows)


def _head_pad_xml(config: RLModelConfig) -> str:
    radius = config.sphere_radius_m
    solimp = f"{0.90 * config.contact_solimp_scale:.5f} {min(0.999, 0.95 * config.contact_solimp_scale):.5f} 0.001 0.5 2.0"
    head_center = radius + config.head_com_above_shell_top_m
    contact_radius = 0.0005
    compression = 0.0002
    rows: list[str] = []
    for index, (x, y) in enumerate(((-0.018, -0.017), (0.018, -0.017), (0.0, 0.013))):
        surface_z = math.sqrt(max(radius * radius - x * x - y * y, 0.0))
        xy_norm = math.hypot(x, y)
        # A small radial correction follows the spherical normal.  For these
        # pad positions it is sub-millimetre; the z term carries the contact.
        normal_z = surface_z / radius
        z = surface_z + normal_z * (contact_radius - compression) - head_center
        radial_scale = (surface_z + (contact_radius - compression)) / max(surface_z, 1e-9)
        px = x * radial_scale if xy_norm else x
        py = y * radial_scale if xy_norm else y
        rows.append(
            f'<geom name="head_ptfe_pad_{index}" type="sphere" size="{contact_radius:.8f}" '
            f'pos="{px:.8f} {py:.8f} {z:.8f}" contype="16" conaffinity="2" '
            f'friction="{config.head_shell_friction:.5f} 0.002 0.0001" '
            f'solref="{config.contact_solref_timeconst_s:.6f} 1.0" solimp="{0.90 * config.contact_solimp_scale:.5f} {min(0.999, 0.95 * config.contact_solimp_scale):.5f} 0.001 0.5 2.0" rgba="1.0 0.72 0.1 0.9"/>'
        )
    return "\n        ".join(rows)


def generate_mjcf(config: RLModelConfig = DEFAULT_MODEL_CONFIG) -> str:
    """Generate the contact-approximate two-wheel AIDA model.

    The hollow acrylic shell cannot be represented directly by a primitive
    sphere in MuJoCo.  Two circumferential rings of small beads approximate
    the wheel tracks on the inner shell while the outer primitive sphere
    handles table and head-pad contacts.
    """

    radius = config.sphere_radius_m
    solimp = f"{0.90 * config.contact_solimp_scale:.5f} {min(0.999, 0.95 * config.contact_solimp_scale):.5f} 0.001 0.5 2.0"
    shell_inertia = (2.0 / 3.0) * config.shell_mass_kg * radius * radius
    chassis_mass = config.chassis_mass_kg * config.mass_inertia_scale
    com_z = config.internal_com_z_m
    chassis_inertia_xy = 0.00075 * (chassis_mass / 0.37) * config.mass_inertia_scale
    chassis_inertia_z = 0.00042 * (chassis_mass / 0.37) * config.mass_inertia_scale
    wheel_axial = 0.5 * config.wheel_mass_kg * config.wheel_radius_m**2
    wheel_radial = (config.wheel_mass_kg / 12.0) * (
        3.0 * config.wheel_radius_m**2 + (2.0 * config.wheel_half_width_m) ** 2
    )
    wheel_surface_z = -math.sqrt(
        max(config.inner_radius_m**2 - config.wheel_track_half_m**2, 1e-12)
    )
    wheel_z = wheel_surface_z + config.wheel_radius_m - config.wheel_preload_m
    mast_z = 0.04
    mast_anchor_local_z = config.mast_magnet_face_above_sphere_center_m - mast_z
    head_z = 2.0 * radius + config.head_com_above_shell_top_m
    beads = _wheel_bead_xml(config)
    pads = _head_pad_xml(config)
    tilt = config.table_tilt_angle_rad
    azimuth = config.table_tilt_azimuth_rad
    gravity_xyz = (
        config.gravity_m_s2 * math.sin(tilt) * math.cos(azimuth),
        config.gravity_m_s2 * math.sin(tilt) * math.sin(azimuth),
        -config.gravity_m_s2 * math.cos(tilt),
    )
    cog_x = config.chassis_com_x_offset_m
    cog_y = config.chassis_com_y_offset_m

    return f'''<mujoco model="aida_rl_two_wheel">
  <compiler angle="radian"/>
  <option timestep="{config.physics_dt_s:.8f}" solver="Newton" iterations="24" ls_iterations="8" gravity="{gravity_xyz[0]:.8f} {gravity_xyz[1]:.8f} {gravity_xyz[2]:.8f}" integrator="implicitfast"/>
  <size memory="8M"/>
  <worldbody>
    <geom name="floor" type="plane" pos="0 0 0" size="2.5 2.5 0.05" contype="1" conaffinity="2" friction="1.0 0.01 0.001"/>
    <body name="shell" pos="0 0 {radius:.8f}">
      <freejoint name="shell_free"/>
      <inertial mass="{config.shell_mass_kg:.8f}" pos="0 0 0" diaginertia="{shell_inertia:.10f} {shell_inertia:.10f} {shell_inertia:.10f}"/>
      <geom name="shell_outer" type="sphere" size="{radius:.8f}" contype="2" conaffinity="17" friction="{config.shell_friction:.5f} 0.01 0.001" solref="{config.contact_solref_timeconst_s:.6f} 1.0" solimp="{solimp}" rgba="0.65 0.9 1.0 0.28"/>
      {beads}
    </body>

    <body name="chassis" pos="0 0 {radius:.8f}">
      <freejoint name="chassis_free"/>
      <inertial mass="{chassis_mass:.8f}" pos="{cog_x:.8f} {cog_y:.8f} {com_z:.8f}" diaginertia="{chassis_inertia_xy:.10f} {chassis_inertia_xy:.10f} {chassis_inertia_z:.10f}"/>
      <geom name="keel" type="box" size="0.036 0.022 0.012" pos="0 0 -0.041" contype="0" conaffinity="0" rgba="0.95 0.45 0.08 0.8"/>
      <geom name="mast_column" type="cylinder" size="0.004 0.028" pos="0 0 0.014" contype="0" conaffinity="0" rgba="0.45 0.45 0.48 0.8"/>

      <body name="wheel_left" pos="0 {-config.wheel_track_half_m:.8f} {wheel_z:.8f}">
        <joint name="wheel_left_spin" type="hinge" axis="0 1 0" damping="{config.wheel_damping_nm_s_per_rad:.6f}"/>
        <inertial mass="{config.wheel_mass_kg:.8f}" pos="0 0 0" diaginertia="{wheel_radial:.10f} {wheel_axial:.10f} {wheel_radial:.10f}"/>
        <geom name="wheel_left_geom" type="sphere" size="{config.wheel_radius_m:.8f}" contype="8" conaffinity="4" friction="{config.wheel_friction:.5f} 0.005 0.0002" solref="{config.contact_solref_timeconst_s:.6f} 1.0" solimp="{solimp}" rgba="0.9 0.08 0.06 0.8"/>
      </body>
      <body name="wheel_right" pos="0 {config.wheel_track_half_m:.8f} {wheel_z:.8f}">
        <joint name="wheel_right_spin" type="hinge" axis="0 1 0" damping="{config.wheel_damping_nm_s_per_rad:.6f}"/>
        <inertial mass="{config.wheel_mass_kg:.8f}" pos="0 0 0" diaginertia="{wheel_radial:.10f} {wheel_axial:.10f} {wheel_radial:.10f}"/>
        <geom name="wheel_right_geom" type="sphere" size="{config.wheel_radius_m:.8f}" contype="8" conaffinity="4" friction="{config.wheel_friction:.5f} 0.005 0.0002" solref="{config.contact_solref_timeconst_s:.6f} 1.0" solimp="{solimp}" rgba="0.9 0.08 0.06 0.8"/>
      </body>

      <body name="mast" pos="0 0 {mast_z:.8f}">
        <joint name="mast_yaw" type="hinge" axis="0 0 1" damping="0.0005" range="-3.14159 3.14159"/>
        <inertial mass="{config.mast_mass_kg:.8f}" pos="0 0 {mast_anchor_local_z / 2.0:.8f}" diaginertia="0.000002 0.000002 0.000001"/>
        <geom name="mast_magnet_carrier" type="cylinder" size="0.011 0.003" pos="0 0 {mast_anchor_local_z:.8f}" contype="0" conaffinity="0" rgba="0.4 0.4 0.45 0.9"/>
      </body>
    </body>

    <body name="head" pos="0 0 {head_z:.8f}">
      <freejoint name="head_free"/>
      <inertial mass="{config.head_mass_kg:.8f}" pos="0 0 0" diaginertia="0.000035 0.000035 0.000045"/>
      <geom name="head_visual" type="cylinder" size="0.0455 0.020" contype="0" conaffinity="0" rgba="0.92 0.92 0.95 0.45"/>
      {pads}
    </body>
  </worldbody>
  <equality>
    <connect name="chassis_in_shell" body1="shell" body2="chassis" anchor="0 0 0" solref="0.02 1.0"/>
  </equality>
  <contact>
    <pair geom1="floor" geom2="shell_outer" friction="{config.shell_friction:.5f} {config.shell_friction:.5f} 0.01 0.001 0.001"/>
    <pair geom1="shell_outer" geom2="head_ptfe_pad_0" friction="{config.head_shell_friction:.5f} {config.head_shell_friction:.5f} 0.002 0.0001 0.0001"/>
    <pair geom1="shell_outer" geom2="head_ptfe_pad_1" friction="{config.head_shell_friction:.5f} {config.head_shell_friction:.5f} 0.002 0.0001 0.0001"/>
    <pair geom1="shell_outer" geom2="head_ptfe_pad_2" friction="{config.head_shell_friction:.5f} {config.head_shell_friction:.5f} 0.002 0.0001 0.0001"/>
  </contact>
  <actuator>
    <velocity name="wheel_left_motor" joint="wheel_left_spin" kv="{config.motor_kv:.6f}" ctrlrange="{-config.motor_max_speed_rad_s:.8f} {config.motor_max_speed_rad_s:.8f}" forcerange="{-config.motor_max_torque_nm:.8f} {config.motor_max_torque_nm:.8f}"/>
    <velocity name="wheel_right_motor" joint="wheel_right_spin" kv="{config.motor_kv:.6f}" ctrlrange="{-config.motor_max_speed_rad_s:.8f} {config.motor_max_speed_rad_s:.8f}" forcerange="{-config.motor_max_torque_nm:.8f} {config.motor_max_torque_nm:.8f}"/>
    <position name="mast_yaw_servo" joint="mast_yaw" kp="1.0" ctrlrange="-3.14159 3.14159" forcerange="{-config.servo_max_torque_nm:.8f} {config.servo_max_torque_nm:.8f}"/>
  </actuator>
</mujoco>'''


def build_model(config: RLModelConfig = DEFAULT_MODEL_CONFIG) -> mujoco.MjModel:
    return mujoco.MjModel.from_xml_string(generate_mjcf(config))


def randomized_model_config(rng, config: RLModelConfig = DEFAULT_MODEL_CONFIG) -> RLModelConfig:
    """Sample the model-level part of the domain randomization.

    Episode-state randomization in env.py covers magnet pull, servo lag, mass
    jitter and sensor noise.  This helper covers quantities that must be baked
    into an MJCF/MJX model: ballast, friction, and compliant-contact time
    constant.  Training resamples it between batches; tests also verify the
    sampled ranges directly.
    """

    import numpy as np

    rng = np.random.default_rng(rng)
    if config.randomize_chassis_cog:
        cog_radius = float(rng.uniform(0.002, 0.003))
        cog_direction = float(rng.uniform(0.0, 2.0 * math.pi))
        cog_x = cog_radius * math.cos(cog_direction)
        cog_y = cog_radius * math.sin(cog_direction)
    else:
        cog_x = 0.0
        cog_y = 0.0
    if config.randomize_table_tilt:
        tilt_angle = math.radians(float(rng.uniform(1.0, 2.0)))
        tilt_azimuth = float(rng.uniform(0.0, 2.0 * math.pi))
    else:
        tilt_angle = 0.0
        tilt_azimuth = 0.0
    return config.with_overrides(
        ballast_mass_kg=float(rng.uniform(0.097, 0.160)),
        wheel_friction=float(config.wheel_friction * rng.uniform(0.70, 1.20)),
        contact_solref_timeconst_s=float(config.contact_solref_timeconst_s * rng.uniform(0.70, 1.30)),
        contact_solimp_scale=float(config.contact_solimp_scale * rng.uniform(0.85, 1.15)),
        mass_inertia_scale=float(config.mass_inertia_scale * rng.uniform(0.95, 1.05)),
        servo_max_torque_nm=float(config.servo_max_torque_nm * rng.uniform(0.75, 1.15)),
        # Motor-to-motor and battery-voltage spread; same band as the servo.
        # 1.15x rated (0.0394 N*m) stays well below the 0.0785 N*m stall torque.
        motor_max_torque_nm=float(config.motor_max_torque_nm * rng.uniform(0.75, 1.15)),
        chassis_com_x_offset_m=cog_x,
        chassis_com_y_offset_m=cog_y,
        table_tilt_angle_rad=tilt_angle,
        table_tilt_azimuth_rad=tilt_azimuth,
    )
