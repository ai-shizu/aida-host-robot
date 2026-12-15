"""Continuous spherical inner-shell collision support for drive3d.

MJX does not implement collisions with MuJoCo's plugin SDF geom.  The smooth
shell comparison registers narrow collision functions for the two primitive
types that can touch the AIDA inner shell.  They model only the interior
surface, not the thin shell exterior, which keeps the comparison specific to
the bead-discretization artifact under test.
"""

from __future__ import annotations

import contextlib
import io
import math

import mujoco
import numpy as np

try:
    import jax
    import jax.numpy as jp

    # MJX probes the optional mujoco_warp backend and prints when it is absent;
    # that probe noise must not corrupt machine-readable CLI stdout.
    with contextlib.redirect_stdout(io.StringIO()):
        from mujoco.mjx._src import collision_driver
        from mujoco.mjx._src import math as mjx_math
        from mujoco.mjx._src.collision_types import GeomInfo
except ImportError:  # pragma: no cover - exercised in the dev-only CI environment
    jax = None
    jp = None
    collision_driver = None
    mjx_math = None
    GeomInfo = object

from .config import Drive3DParameters
from .mjcf import wheel_geometry

SMOOTH_SURFACE_NUMERIC_INDEX = 0
_SDF_GEOM = int(mujoco.mjtGeom.mjGEOM_SDF)
_CYLINDER_GEOM = int(mujoco.mjtGeom.mjGEOM_CYLINDER)
_BOX_GEOM = int(mujoco.mjtGeom.mjGEOM_BOX)


def _inner_radius(m) -> jax.Array:
    return m.numeric_data[SMOOTH_SURFACE_NUMERIC_INDEX]


def _contact_frame(normal: jax.Array) -> jax.Array:
    return mjx_math.make_frame(normal)


def _cylinder_inner_sphere(cylinder: GeomInfo, shell: GeomInfo, inner_radius: jax.Array):
    # A point in the cylinder is center + z*axis + rho, with z in +/- half
    # height and rho perpendicular to axis with magnitude <= radius.  Because
    # those components are orthogonal, the farthest radial point from the
    # shell center chooses the endcap away from the center and the radial
    # direction of the center projected perpendicular to the axle.
    center = cylinder.pos - shell.pos
    axis = cylinder.mat[:, 2]
    center_axial = jp.dot(center, axis)
    center_perp = center - center_axial * axis
    perp_norm = jp.linalg.norm(center_perp)
    radial_direction = jp.where(
        perp_norm > 1e-9,
        center_perp / jp.maximum(perp_norm, 1e-12),
        cylinder.mat[:, 0],
    )
    axial_sign = jp.where(center_axial < 0.0, -1.0, 1.0)
    witness = (
        center
        + axial_sign * cylinder.size[1] * axis
        + cylinder.size[0] * radial_direction
    )
    witness_radius = jp.linalg.norm(witness)
    normal = jp.where(
        witness_radius > 1e-9,
        witness / jp.maximum(witness_radius, 1e-12),
        jp.array([0.0, 0.0, 1.0]),
    )
    distance = inner_radius - witness_radius
    position = shell.pos + witness + 0.5 * distance * normal
    return distance, position, _contact_frame(normal)


def _box_inner_sphere(box: GeomInfo, shell: GeomInfo, inner_radius: jax.Array):
    # The squared distance from a point is convex, so its maximum over a box is
    # attained at a vertex.  Checking the eight vertices is therefore exact,
    # unlike a bead or triangulated shell approximation.
    center = box.pos - shell.pos
    signs = jp.array(
        [
            [-1.0, -1.0, -1.0],
            [-1.0, -1.0, 1.0],
            [-1.0, 1.0, -1.0],
            [-1.0, 1.0, 1.0],
            [1.0, -1.0, -1.0],
            [1.0, -1.0, 1.0],
            [1.0, 1.0, -1.0],
            [1.0, 1.0, 1.0],
        ]
    )
    vertices = center + (box.mat @ (signs * box.size).T).T
    radii = jp.linalg.norm(vertices, axis=1)
    witness = vertices[jp.argmax(radii)]
    witness_radius = jp.linalg.norm(witness)
    normal = jp.where(
        witness_radius > 1e-9,
        witness / jp.maximum(witness_radius, 1e-12),
        jp.array([0.0, 0.0, 1.0]),
    )
    distance = inner_radius - witness_radius
    position = shell.pos + witness + 0.5 * distance * normal
    return distance, position, _contact_frame(normal)


def _collide_inner_shell(shape_func):
    def collide(m, d, _key, geom):
        g1, g2 = geom.T
        shape = GeomInfo(d.geom_xpos[g1], d.geom_xmat[g1], m.geom_size[g1])
        shell = GeomInfo(d.geom_xpos[g2], d.geom_xmat[g2], m.geom_size[g2])
        inner_radius = _inner_radius(m)
        return jax.vmap(lambda a, b: shape_func(a, b, inner_radius))(shape, shell)

    collide.ncon = 1
    return collide


def register_smooth_inner_surface_collisions() -> None:
    """Register exact interior-sphere contacts missing from MJX.

    The keys are integer geom ids because ``GeomType`` has no SDF member and
    Python enum equality with ``mjtGeom`` is asymmetric inside tuple lookup.
    """

    if collision_driver is None:
        raise RuntimeError("mujoco-mjx and jax are required for smooth-shell GPU stepping")
    collision_driver._COLLISION_FUNC[(_CYLINDER_GEOM, _SDF_GEOM)] = _collide_inner_shell(
        _cylinder_inner_sphere
    )
    collision_driver._COLLISION_FUNC[(_BOX_GEOM, _SDF_GEOM)] = _collide_inner_shell(
        _box_inner_sphere
    )


def quat_to_matrix_np(quat_wxyz: np.ndarray) -> np.ndarray:
    w, x, y, z = np.asarray(quat_wxyz, dtype=float)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def cylinder_inner_clearance(
    center: np.ndarray,
    axis: np.ndarray,
    radius: float,
    half_height: float,
    shell_center: np.ndarray,
    inner_radius: float,
) -> float:
    center = np.asarray(center, dtype=float) - np.asarray(shell_center, dtype=float)
    axis = np.asarray(axis, dtype=float)
    axis /= np.linalg.norm(axis)
    center_axial = float(np.dot(center, axis))
    center_perp = center - center_axial * axis
    perp_norm = float(np.linalg.norm(center_perp))
    if perp_norm > 1e-12:
        radial_direction = center_perp / perp_norm
    else:
        reference = np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        radial_direction = np.cross(axis, reference)
        radial_direction /= np.linalg.norm(radial_direction)
    axial_sign = -1.0 if center_axial < 0.0 else 1.0
    witness = center + axial_sign * half_height * axis + radius * radial_direction
    return float(inner_radius - np.linalg.norm(witness))


def box_inner_clearance(
    center: np.ndarray,
    rotation: np.ndarray,
    half_sizes: np.ndarray,
    shell_center: np.ndarray,
    inner_radius: float,
) -> float:
    center = np.asarray(center, dtype=float) - np.asarray(shell_center, dtype=float)
    vertices = []
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            for sz in (-1.0, 1.0):
                local = np.array([sx, sy, sz]) * np.asarray(half_sizes, dtype=float)
                vertices.append(center + rotation @ local)
    return float(inner_radius - max(np.linalg.norm(vertex) for vertex in vertices))


def internal_collider_clearances(
    shell_xyz: np.ndarray,
    chassis_xyz: np.ndarray,
    chassis_quat: np.ndarray,
    params: Drive3DParameters,
) -> dict[str, float]:
    """Exact geometric clearances of internal rigid colliders to the smooth shell."""

    if params.drive_layout != "differential2":
        raise ValueError("smooth clearance audit currently supports differential2 only")
    rotation = quat_to_matrix_np(chassis_quat)
    inner_radius = params.inner_radius_m
    clearances: dict[str, float] = {}

    for wheel in wheel_geometry(params):
        center = chassis_xyz + rotation @ np.asarray(wheel["position"], dtype=float)
        axis = rotation @ np.asarray(wheel["axle"], dtype=float)
        clearances[f"wheel_{wheel['index']}"] = cylinder_inner_clearance(
            center,
            axis,
            params.active_wheel_radius_m,
            params.differential_tire_contact_half_width_m,
            shell_xyz,
            inner_radius,
        )

    if params.drive_layout == "differential2":
        keel_half = np.array([0.028, 0.018, 0.008])
        keel_pos_z = -0.024
    else:
        keel_half = np.array([0.045, 0.021, 0.0094])
        keel_pos_z = -0.025
    keel_center = chassis_xyz + rotation @ np.array([0.0, 0.0, keel_pos_z])
    clearances["keel"] = box_inner_clearance(keel_center, rotation, keel_half, shell_xyz, inner_radius)

    mast_center = chassis_xyz + rotation @ np.array([0.0, 0.0, 0.0574])
    mast_axis = rotation @ np.array([0.0, 0.0, 1.0])
    clearances["mast_column"] = cylinder_inner_clearance(
        mast_center,
        mast_axis,
        0.0044,
        0.0324,
        shell_xyz,
        inner_radius,
    )

    spec = params.magnet_spec
    cap_center_z = spec.cap_top_above_sphere_center_m + params.active_chassis_com_below_center_m - spec.cap_height_m / 2.0
    cap_center_half_x = max(0.0, (spec.cap_length_m - spec.cap_width_m) / 2.0)
    cap_half_y = spec.cap_width_m / 2.0
    cap_half_z = spec.cap_height_m / 2.0
    cap_center = chassis_xyz + rotation @ np.array([0.0, 0.0, cap_center_z])
    clearances["mast_cap_center"] = box_inner_clearance(
        cap_center,
        rotation,
        np.array([cap_center_half_x, cap_half_y, cap_half_z]),
        shell_xyz,
        inner_radius,
    )
    for label, x in (("mast_cap_xpos", cap_center_half_x), ("mast_cap_xneg", -cap_center_half_x)):
        center = chassis_xyz + rotation @ np.array([x, 0.0, cap_center_z])
        clearances[label] = cylinder_inner_clearance(
            center,
            mast_axis,
            cap_half_y,
            cap_half_z,
            shell_xyz,
            inner_radius,
        )
    return clearances


def smooth_shell_clearance_metrics(log, params: Drive3DParameters) -> dict[str, float | str]:
    """Control-rate exact clearance audit for a smooth-shell trajectory."""

    if params.inner_surface_model != "smooth":
        return {}
    qpos = log.arrays()["qpos"]
    if len(qpos) == 0:
        return {}
    per_step_min = []
    deepest: dict[str, float] = {}
    for row in qpos:
        clearances = internal_collider_clearances(row[0:3], row[7:10], row[10:14], params)
        per_step_min.append(min(clearances.values()))
        for label, value in clearances.items():
            deepest[label] = min(value, deepest.get(label, math.inf))
    minimum = float(np.min(per_step_min))
    deepest_label = min(deepest, key=deepest.get)
    detach_indices = np.flatnonzero(np.asarray(log.head_detached, dtype=bool))
    pre_detach = per_step_min[: int(detach_indices[0]) + 1] if len(detach_indices) else per_step_min
    pre_detach_minimum = float(np.min(pre_detach))
    return {
        "smooth_initial_min_clearance_mm": float(per_step_min[0]) * 1000.0,
        "smooth_min_control_clearance_mm": minimum * 1000.0,
        "smooth_max_control_penetration_mm": max(0.0, -minimum) * 1000.0,
        "smooth_max_control_penetration_before_detach_mm": max(0.0, -pre_detach_minimum) * 1000.0,
        "smooth_final_min_clearance_mm": float(per_step_min[-1]) * 1000.0,
        "smooth_deepest_collider": deepest_label,
        "smooth_deepest_collider_clearance_mm": deepest[deepest_label] * 1000.0,
    }
