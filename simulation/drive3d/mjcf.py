"""MJCF generation for the AIDA three-dimensional BB-8 drive model."""

from __future__ import annotations

import math

import numpy as np

from .config import Drive3DParameters


def quat_z_to(vector: np.ndarray) -> tuple[float, float, float, float]:
    """Quaternion rotating local +Z onto ``vector`` (MuJoCo w,x,y,z order)."""
    target = np.asarray(vector, dtype=float)
    target /= np.linalg.norm(target)
    z_axis = np.array([0.0, 0.0, 1.0])
    cosine = float(np.dot(z_axis, target))
    if cosine > 0.999999:
        return (1.0, 0.0, 0.0, 0.0)
    if cosine < -0.999999:
        return (0.0, 1.0, 0.0, 0.0)
    axis = np.cross(z_axis, target)
    axis /= np.linalg.norm(axis)
    angle = math.acos(max(-1.0, min(1.0, cosine)))
    scale = math.sin(angle / 2.0)
    return (math.cos(angle / 2.0), *(axis * scale))


def fibonacci_directions(count: int) -> list[np.ndarray]:
    golden_angle = math.pi * (3.0 - math.sqrt(5.0))
    points: list[np.ndarray] = []
    for index in range(count):
        z = 1.0 - 2.0 * (index + 0.5) / count
        radius = math.sqrt(max(0.0, 1.0 - z * z))
        theta = golden_angle * index
        points.append(np.array([radius * math.cos(theta), radius * math.sin(theta), z]))
    return points


def head_pad_geometry(params: Drive3DParameters) -> list[tuple[np.ndarray, np.ndarray]]:
    """CAD PTFE pad positions as contact-sphere centers relative to head COM."""
    shell_radius = params.sphere_radius_m
    head_center = np.array([0.0, 0.0, shell_radius + params.head_com_above_shell_top_m])
    pads: list[tuple[np.ndarray, np.ndarray]] = []
    for x, y in params.ptfe_pad_positions_xy_m:
        xy_norm_sq = x * x + y * y
        surface_z = math.sqrt(max(shell_radius * shell_radius - xy_norm_sq, 0.0))
        surface = np.array([x, y, surface_z])
        normal = surface / shell_radius
        contact_radius = params.ptfe_pad_contact_sphere_radius_m
        center = surface + normal * (contact_radius - params.ptfe_pad_compression_m)
        pads.append((center - head_center, normal))
    return pads


def wheel_geometry(params: Drive3DParameters) -> list[dict[str, object]]:
    wheels: list[dict[str, object]] = []
    if params.drive_layout == "differential2":
        # PR #34's production cart places the left/right fixed wheels on a
        # 50 mm contact track and staggers the motor bodies by x=±6.5 mm.
        for index, side in enumerate((1.0, -1.0)):
            x = side * params.differential_wheel_x_offset_m
            y = side * params.differential_contact_half_track_m
            shell_z = -math.sqrt(max(params.inner_radius_m**2 - x * x - y * y, 0.0))
            wheel_center_z = shell_z + params.active_wheel_radius_m - params.differential_tire_radial_compression_m
            sphere_relative = np.array([x, y, wheel_center_z])
            chassis_relative = sphere_relative + np.array([0.0, 0.0, params.active_chassis_com_below_center_m])
            axle = np.array([0.0, 1.0, 0.0])
            wheels.append(
                {
                    "index": index,
                    "angle_deg": 90.0 if index == 0 else 270.0,
                    "position": chassis_relative,
                    "sphere_relative": sphere_relative,
                    "axle": axle,
                    "quat": quat_z_to(axle),
                }
            )
        return wheels

    beta = math.radians(params.contact_elevation_deg)
    center_radius = params.inner_radius_m - params.active_wheel_radius_m + params.wheel_preload_m
    horizontal_radius = center_radius * math.cos(beta)
    sphere_relative_z = center_radius * math.sin(beta)
    for index, angle_deg in enumerate((0.0, 180.0, 90.0, 270.0)):
        phi = math.radians(angle_deg)
        radial = np.array([math.cos(phi), math.sin(phi), 0.0])
        # Firmware wheel signs are defined in drive axes: a same-sign command on
        # opposite wheels is translation, not counter-rotation.  Model the
        # mirrored negative-side motor wiring explicitly so positive encoder
        # speed has the same drive-axis meaning on both wheels of each pair.
        if index < 2:
            axle = np.array([0.0, 1.0 if index == 0 else -1.0, 0.0])
        else:
            axle = np.array([1.0 if index == 2 else -1.0, 0.0, 0.0])
        sphere_relative = np.array(
            [horizontal_radius * radial[0], horizontal_radius * radial[1], sphere_relative_z]
        )
        chassis_relative = sphere_relative + np.array([0.0, 0.0, params.active_chassis_com_below_center_m])
        wheels.append(
            {
                "index": index,
                "angle_deg": angle_deg,
                "position": chassis_relative,
                "sphere_relative": sphere_relative,
                "axle": axle,
                "quat": quat_z_to(axle),
            }
        )
    return wheels


def generate_mjcf(params: Drive3DParameters) -> str:
    """Generate MJCF for the hollow sphere, keel, selected drive wheels, and head."""
    if params.drive_layout not in {"cross4", "differential2"}:
        raise ValueError(f"unsupported drive layout: {params.drive_layout}")
    radius = params.sphere_radius_m
    if params.inner_surface_model not in {"beads", "smooth"}:
        raise ValueError(f"unsupported inner surface model: {params.inner_surface_model}")
    if params.inner_surface_model == "smooth" and params.drive_layout != "differential2":
        raise ValueError("smooth inner surface comparison is implemented for differential2 only")
    bead_xml: list[str] = []
    if params.inner_surface_model == "beads":
        bead_radius = params.inner_bead_radius_m
        bead_center_radius = params.inner_radius_m + bead_radius
        for bead_index, direction in enumerate(fibonacci_directions(params.inner_bead_count)):
            position = direction * bead_center_radius
            bead_xml.append(
                f'<geom name="inner_bead_{bead_index}" type="sphere" size="{bead_radius:.8f}" '
                f'pos="{position[0]:.8f} {position[1]:.8f} {position[2]:.8f}" '
                'contype="4" conaffinity="24" '
                f'solref="{params.internal_contact_time_constant_s:.8f} 1.0" '
                f'friction="{params.inner_surface_friction:.4f} 0.002 0.0002" rgba="0.1 0.65 1 0.16"/>'
            )
        smooth_xml = ""
        extension_xml = ""
        custom_xml = ""
        sdf_option = ""
    else:
        # The CPU SDF plugin represents a thin spherical shell.  Its inner
        # zero-distance face is exactly params.inner_radius_m; MJX uses the
        # exact analytic radius in custom_xml instead of the mesh tessellation.
        smooth_shell_half_thickness_m = 0.00001
        sdf_sphere_radius = params.inner_radius_m + smooth_shell_half_thickness_m
        smooth_xml = (
            '<geom name="inner_shell_smooth" type="sdf" mesh="smooth_inner_shell" '
            'contype="4" conaffinity="24" '
            f'solref="{params.internal_contact_time_constant_s:.8f} 1.0" '
            f'friction="{params.inner_surface_friction:.4f} 0.002 0.0002" rgba="0.1 0.65 1 0.16">'
            '<plugin instance="smooth_inner_shell"/></geom>'
        )
        extension_xml = f'''  <extension>
    <plugin plugin="mujoco.sdf.bowl">
      <instance name="smooth_inner_shell">
        <config key="height" value="{sdf_sphere_radius:.8f}"/>
        <config key="radius" value="{sdf_sphere_radius:.8f}"/>
        <config key="thickness" value="{smooth_shell_half_thickness_m:.8f}"/>
      </instance>
    </plugin>
  </extension>
  <asset>
    <mesh name="smooth_inner_shell">
      <plugin instance="smooth_inner_shell"/>
    </mesh>
  </asset>
'''
        custom_xml = (
            '  <custom>\n'
            f'    <numeric name="smooth_inner_surface" data="{params.inner_radius_m:.8f} {smooth_shell_half_thickness_m:.8f}"/>\n'
            '  </custom>\n'
        )
        # CPU SDF collision needs enough initial samples to find the concave
        # interior.  GPU stepping resets these to one before put_model because
        # the custom analytic collider returns one contact per collider pair.
        sdf_option = ' sdf_iterations="5" sdf_initpoints="20"'
        bead_xml.append(smooth_xml)

    shell_inertia = (2.0 / 3.0) * params.shell_mass_kg * radius * radius
    head_inertia_xy = (params.head_mass_kg / 12.0) * (3.0 * params.head_radius_m**2 + params.head_height_m**2)
    head_inertia_z = 0.5 * params.head_mass_kg * params.head_radius_m**2
    if params.drive_layout == "differential2":
        # CAD-derived mass distribution of the PR #34/#48 cart.  Its ballast is
        # part of the chassis mass properties already, so the cross-only keel
        # ballast bookkeeping does not apply.
        total_chassis_mass = params.differential_chassis_mass_kg
        # CAD inertias are already about the chassis COM, which is the body
        # origin reference for the differential layout.
        chassis_com_z = 0.0
        chassis_inertia_x = params.differential_chassis_inertia_x_kgm2
        chassis_inertia_y = params.differential_chassis_inertia_y_kgm2
        chassis_inertia_z = params.differential_chassis_inertia_z_kgm2
    else:
        base_chassis_mass = max(params.chassis_mass_kg - params.keel_ballast_mass_kg, 1e-9)
        ballast_mass = params.keel_ballast_mass_kg
        ballast_z = -params.keel_ballast_center_below_chassis_origin_m
        total_chassis_mass = base_chassis_mass + ballast_mass
        chassis_com_z = params.chassis_com_local_z_m
        base_inertia_xy = 0.0008 * (base_chassis_mass / 0.42)
        chassis_inertia_z = 0.0005 * (base_chassis_mass / 0.42)
        ballast_inertia_roll = ballast_mass * (0.0240**2 + 0.0110**2) / 12.0
        ballast_inertia_pitch = ballast_mass * (0.0520**2 + 0.0110**2) / 12.0
        ballast_inertia_z = ballast_mass * (0.0520**2 + 0.0240**2) / 12.0
        parallel_axis = (
            base_chassis_mass * chassis_com_z**2
            + ballast_mass * (ballast_z - chassis_com_z) ** 2
        )
        chassis_inertia_x = base_inertia_xy + ballast_inertia_roll + parallel_axis
        chassis_inertia_y = base_inertia_xy + ballast_inertia_pitch + parallel_axis
        chassis_inertia_z += ballast_inertia_z
    wheel_axial_inertia = 0.5 * params.active_wheel_mass_kg * params.active_wheel_radius_m**2
    wheel_radial_inertia = (params.active_wheel_mass_kg / 12.0) * (
        3.0 * params.active_wheel_radius_m**2 + (2.0 * params.active_wheel_half_width_m) ** 2
    )

    wheel_bodies: list[str] = []
    actuators: list[str] = []
    for wheel in wheel_geometry(params):
        index = int(wheel["index"])
        position = wheel["position"]
        quat = wheel["quat"]
        if params.drive_layout == "differential2":
            contact_xml = (
                f'<geom name="wheel_{index}_contact_center" type="cylinder" '
                f'size="{params.active_wheel_radius_m:.8f} {params.differential_tire_contact_half_width_m:.8f}" '
                f'pos="0 0 0" contype="16" conaffinity="4" solref="{params.internal_contact_time_constant_s:.8f} 1.0" '
                f'friction="{params.active_wheel_friction:.4f} 0.002 0.0002" rgba="0.5 0 0 0.5"/>'
            )
        else:
            contact_xml = "\n      ".join(
                f'<geom name="wheel_{index}_contact_{contact_index}" type="cylinder" size="{params.active_wheel_radius_m:.8f} 0.0018" pos="0 0 {contact_z:.8f}" contype="16" conaffinity="4" friction="{params.active_wheel_friction:.4f} 0.002 0.0002" rgba="0.5 0 0 0.5"/>'
                for contact_index, contact_z in enumerate((-0.0065, 0.0, 0.0065))
            )
        wheel_bodies.append(
            f'''<body name="wheel_{index}" pos="{position[0]:.8f} {position[1]:.8f} {position[2]:.8f}" quat="{quat[0]:.9f} {quat[1]:.9f} {quat[2]:.9f} {quat[3]:.9f}">
      <joint name="wheel_{index}_spin" type="hinge" axis="0 0 1" damping="{params.wheel_damping_nm_s:.8f}" frictionloss="{params.wheel_friction_loss_nm:.8f}"/>
      <inertial mass="{params.active_wheel_mass_kg:.8f}" pos="0 0 0" diaginertia="{wheel_radial_inertia:.10f} {wheel_radial_inertia:.10f} {wheel_axial_inertia:.10f}"/>
      <geom name="wheel_{index}_visual" type="cylinder" size="{params.active_wheel_radius_m:.8f} {params.active_wheel_half_width_m:.8f}" contype="0" conaffinity="0" rgba="0.9 0.08 0.06 0.75"/>
      {contact_xml}
    </body>'''
        )
        if params.wheel_motor_actuators_enabled:
            actuators.append(
                f'<velocity name="wheel_{index}_motor" joint="wheel_{index}_spin" kv="0.01" '
                f'ctrlrange="{-params.motor_rated_speed_rad_s:.8f} {params.motor_rated_speed_rad_s:.8f}" '
                f'forcerange="{-params.motor_rated_torque_nm:.8f} {params.motor_rated_torque_nm:.8f}"/>'
            )

    chassis_initial_z = radius - params.active_chassis_com_below_center_m
    head_initial_z = 2.0 * radius + params.head_com_above_shell_top_m

    spec = params.magnet_spec
    cap_center_z = spec.cap_top_above_sphere_center_m + params.active_chassis_com_below_center_m - spec.cap_height_m / 2.0
    cap_center_half_x = max(0.0, (spec.cap_length_m - spec.cap_width_m) / 2.0)
    cap_end_half_x = spec.cap_width_m / 4.0
    cap_end_offset_x = cap_center_half_x + cap_end_half_x
    cap_half_y = spec.cap_width_m / 2.0
    cap_half_z = spec.cap_height_m / 2.0
    cap_common = (
        f'contype="8" conaffinity="4" priority="1" solref="{params.internal_contact_time_constant_s:.8f} 1.0" '
        f'friction="{params.mast_cap_friction:.4f} 0.01 0.001" rgba="0.45 0.45 0.48 0.9"'
    )
    if params.drive_layout == "differential2":
        cap_xml = "\n      ".join(
            [
                f'<geom name="mast_cap_center" type="box" size="{cap_center_half_x:.8f} {cap_half_y:.8f} {cap_half_z:.8f}" pos="0 0 {cap_center_z:.8f}" {cap_common}/>',
                f'<geom name="mast_cap_xpos" type="cylinder" size="{cap_half_y:.8f} {cap_half_z:.8f}" pos="{cap_center_half_x:.8f} 0 {cap_center_z:.8f}" {cap_common}/>',
                f'<geom name="mast_cap_xneg" type="cylinder" size="{cap_half_y:.8f} {cap_half_z:.8f}" pos="{-cap_center_half_x:.8f} 0 {cap_center_z:.8f}" {cap_common}/>',
            ]
        )
    else:
        cap_xml = "\n      ".join(
            [
                f'<geom name="mast_cap_center" type="box" size="{cap_center_half_x:.8f} {cap_half_y:.8f} {cap_half_z:.8f}" pos="0 0 {cap_center_z:.8f}" {cap_common}/>',
                f'<geom name="mast_cap_xpos" type="box" size="{cap_end_half_x:.8f} {cap_half_y:.8f} {cap_half_z:.8f}" pos="{cap_end_offset_x:.8f} 0 {cap_center_z:.8f}" {cap_common}/>',
                f'<geom name="mast_cap_xneg" type="box" size="{cap_end_half_x:.8f} {cap_half_y:.8f} {cap_half_z:.8f}" pos="{-cap_end_offset_x:.8f} 0 {cap_center_z:.8f}" {cap_common}/>',
            ]
        )

    pad_xml: list[str] = []
    pad_pairs: list[str] = []
    for pad_index, (pad_position, pad_normal) in enumerate(head_pad_geometry(params)):
        pad_quat = quat_z_to(pad_normal)
        pad_xml.append(
            f'<geom name="head_ptfe_pad_{pad_index}" type="sphere" '
            f'size="{params.ptfe_pad_contact_sphere_radius_m:.8f}" '
            f'pos="{pad_position[0]:.8f} {pad_position[1]:.8f} {pad_position[2]:.8f}" '
            f'quat="{pad_quat[0]:.9f} {pad_quat[1]:.9f} {pad_quat[2]:.9f} {pad_quat[3]:.9f}" '
            f'contype="32" conaffinity="2" friction="{params.head_shell_friction:.4f} 0.002 0.0001" '
            'rgba="1.0 0.76 0.18 0.95"/>'
        )
        pad_pairs.append(
            f'<pair geom1="shell_outer" geom2="head_ptfe_pad_{pad_index}" '
            f'friction="{params.head_shell_friction:.4f} {params.head_shell_friction:.4f} 0.002 0.0001 0.0001"/>'
        )

    if params.drive_layout == "differential2":
        # PR #34/#48 CAD envelope of the lower chassis (ballast tubs and
        # battery cage bottom): the real part clears the shell by only
        # 0.42 mm, so the collider uses slightly reduced horizontal extents
        # to avoid spurious constant contact while keeping the bottom plane
        # faithful.  Half sizes in chassis-local frame (origin at the COM,
        # 30.7 mm below the sphere center).
        keel_half_x, keel_half_y, keel_half_z, keel_pos_z = 0.028, 0.018, 0.008, -0.024
    else:
        keel_half_x, keel_half_y, keel_half_z, keel_pos_z = 0.045, 0.021, 0.0094, -0.025

    beads = "\n    ".join(bead_xml)
    wheel_xml = "\n    ".join(wheel_bodies)
    actuator_xml = "\n  ".join(actuators)
    pads = "\n      ".join(pad_xml)
    head_contact_pairs = "\n    ".join(pad_pairs)
    return f'''<mujoco model="aida_drive3d">
{extension_xml}  <compiler angle="radian"/>
  <option timestep="{params.physics_dt_s:.8f}" solver="Newton" iterations="100" ls_iterations="20" gravity="0 0 {-params.gravity_m_s2:.8f}" integrator="implicitfast"{sdf_option}/>
  <size memory="64M"/>
{custom_xml}  <visual>
    <quality shadowsize="2048"/>
  </visual>
  <worldbody>
    <light name="key" directional="true" diffuse="0.7 0.7 0.7" specular="0.2 0.2 0.2" pos="0.8 -0.8 2.2" dir="-0.35 0.35 -1"/>
    <geom name="floor" type="plane" pos="0 0 0" size="2.5 2.5 0.05" contype="1" conaffinity="34" friction="1.0 0.01 0.001" rgba="0.32 0.34 0.36 1"/>
    <camera name="side" pos="0.42 -0.46 0.24" xyaxes="0.72 1 0 -0.20 0.15 0.96" fovy="38"/>

    <body name="shell" pos="0 0 {radius:.8f}">
      <freejoint name="shell_free"/>
      <inertial mass="{params.shell_mass_kg:.8f}" pos="0 0 0" diaginertia="{shell_inertia:.10f} {shell_inertia:.10f} {shell_inertia:.10f}"/>
      <geom name="shell_outer" type="sphere" size="{radius:.8f}" contype="2" conaffinity="33" friction="{params.shell_friction:.4f} 0.01 0.001" rgba="0.68 0.9 1.0 0.32"/>
      {beads}
    </body>

    <body name="chassis" pos="0 0 {chassis_initial_z:.8f}">
      <freejoint name="chassis_free"/>
      <inertial mass="{total_chassis_mass:.8f}" pos="0 0 {chassis_com_z:.8f}" diaginertia="{chassis_inertia_x:.10f} {chassis_inertia_y:.10f} {chassis_inertia_z:.10f}"/>
      <geom name="keel" type="box" size="{keel_half_x:.8f} {keel_half_y:.8f} {keel_half_z:.8f}" pos="0 0 {keel_pos_z:.8f}" contype="8" conaffinity="4" solref="{params.internal_contact_time_constant_s:.8f} 1.0" friction="0.5 0.01 0.001" rgba="0.95 0.45 0.08 0.88"/>
      <geom name="mast_column" type="cylinder" size="0.0044 0.0324" pos="0 0 0.0574" contype="8" conaffinity="4" solref="{params.internal_contact_time_constant_s:.8f} 1.0" friction="0.5 0.01 0.001" rgba="0.45 0.45 0.48 0.9"/>
      {cap_xml}
      {wheel_xml}
    </body>

    <body name="head" pos="0 0 {head_initial_z:.8f}">
      <freejoint name="head_free"/>
      <inertial mass="{params.head_mass_kg:.8f}" pos="0 0 0" diaginertia="{head_inertia_xy:.10f} {head_inertia_xy:.10f} {head_inertia_z:.10f}"/>
      <geom name="head_visual" type="cylinder" size="{params.head_radius_m:.8f} {params.head_height_m / 2.0:.8f}" contype="0" conaffinity="0" rgba="0.92 0.92 0.95 0.55"/>
      {pads}
    </body>
  </worldbody>
  <contact>
    <pair geom1="floor" geom2="shell_outer" condim="6" friction="{params.shell_friction:.4f} {params.shell_friction:.4f} {params.shell_floor_torsional_friction:.4f} {params.shell_floor_rolling_friction:.4f} {params.shell_floor_rolling_friction:.4f}"/>
    {head_contact_pairs}
  </contact>
  <actuator>
  {actuator_xml}
  </actuator>
</mujoco>'''
