#!/usr/bin/env python3
"""Probe magnet-free differential wheel and mast-cap contact behavior.

The constant-spin probe drives the MuJoCo actuators directly.  It never calls
the runtime magnetic-force model, so every row is a magnet-free contact
diagnostic rather than a full robot behavior prediction.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
import time
from pathlib import Path

import mujoco
import numpy as np
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from simulation.drive3d.config import DEFAULT_PARAMETERS  # noqa: E402
from simulation.drive3d.mjcf import fibonacci_directions, generate_mjcf  # noqa: E402


def geom_id(model: mujoco.MjModel, name: str) -> int:
    return mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, name)


def capsule_pitch_onset_deg(
    params,
    samples_per_edge: int = 120,
    *,
    length_delta_m: float = 0.0,
    width_delta_m: float = 0.0,
    top_offset_m: float = 0.0,
) -> float:
    """Continuous-sphere analytical first contact angle for the flat capsule top.

    Positive ``top_offset_m`` moves the cap top outward toward the shell.
    """
    spec = params.magnet_spec
    inner_radius_mm = params.inner_radius_m * 1000.0
    length_mm = (spec.cap_length_m + length_delta_m) * 1000.0
    width_mm = (spec.cap_width_m + width_delta_m) * 1000.0
    top_z_mm = (spec.cap_top_above_sphere_center_m + top_offset_m) * 1000.0
    pivot_z_mm = -params.active_chassis_com_below_center_m * 1000.0
    radius_mm = width_mm / 2.0
    center_half_x_mm = (length_mm - width_mm) / 2.0
    points: list[tuple[float, float]] = []
    for x in np.linspace(-center_half_x_mm, center_half_x_mm, samples_per_edge):
        points.extend(((float(x), -radius_mm), (float(x), radius_mm)))
    for sign in (-1.0, 1.0):
        center_x = sign * center_half_x_mm
        for theta in np.linspace(0.0, 2.0 * np.pi, samples_per_edge * 4, endpoint=False):
            points.append((center_x + radius_mm * float(np.cos(theta)), radius_mm * float(np.sin(theta))))

    def max_radius(pitch_rad: float) -> float:
        cosine = np.cos(pitch_rad)
        sine = np.sin(pitch_rad)
        maximum = 0.0
        for x, y in points:
            z_relative = top_z_mm - pivot_z_mm
            rotated_x = cosine * x + sine * z_relative
            rotated_z = -sine * x + cosine * z_relative + pivot_z_mm
            maximum = max(maximum, float(np.sqrt(rotated_x**2 + y**2 + rotated_z**2)))
        return maximum

    low = 0.0
    high = np.radians(10.0)
    for _ in range(48):
        middle = (low + high) / 2.0
        if max_radius(middle) >= inner_radius_mm:
            high = middle
        else:
            low = middle
    return float(np.degrees(high))


def inner_bead_surface_audit(params, sample_count: int = 20000) -> dict[str, float | int]:
    bead_directions = np.asarray(fibonacci_directions(params.inner_bead_count))
    sample_directions = np.asarray(fibonacci_directions(sample_count))
    chord_distances, _ = cKDTree(bead_directions).query(sample_directions, k=1)
    nearest_angles = np.arccos(np.clip(1.0 - chord_distances**2 / 2.0, -1.0, 1.0))

    bead_center_radius = params.inner_radius_m + params.inner_bead_radius_m
    bead_radius = params.inner_bead_radius_m
    angular_radius = np.arcsin(bead_radius / bead_center_radius)
    sin_angle = np.sin(nearest_angles)
    discriminant = bead_radius**2 - (bead_center_radius * sin_angle) ** 2
    covered = discriminant >= 0.0
    surface_radii = bead_center_radius * np.cos(nearest_angles[covered]) - np.sqrt(discriminant[covered])
    radial_gaps_mm = (surface_radii - params.inner_radius_m) * 1000.0
    return {
        "bead_count": params.inner_bead_count,
        "sample_count": sample_count,
        "bead_angular_radius_deg": float(np.rad2deg(angular_radius)),
        "mean_nearest_bead_angle_deg": float(np.rad2deg(np.mean(nearest_angles))),
        "max_nearest_bead_angle_deg": float(np.rad2deg(np.max(nearest_angles))),
        "covered_fraction": float(np.mean(covered)),
        "median_radial_gap_mm": float(np.median(radial_gaps_mm)),
        "p95_radial_gap_mm": float(np.quantile(radial_gaps_mm, 0.95)),
        "max_radial_gap_mm": float(np.max(radial_gaps_mm)),
    }


def contact_geometry_audit(bead_count: int = DEFAULT_PARAMETERS.inner_bead_count) -> dict[str, object]:
    params = DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2", inner_bead_count=bead_count)
    model = mujoco.MjModel.from_xml_string(generate_mjcf(params))
    wheels = []
    for wheel in range(2):
        name = f"wheel_{wheel}_contact_center"
        gid = geom_id(model, name)
        half_width = float(model.geom_size[gid, 1])
        center_z = float(model.geom_pos[gid, 2])
        wheels.append(
            {
                "name": name,
                "type": "cylinder",
                "radius_mm": float(model.geom_size[gid, 0]) * 1000.0,
                "contact_half_width_mm": half_width * 1000.0,
                "contact_z_extent_mm": [1000.0 * (center_z - half_width), 1000.0 * (center_z + half_width)],
                "cad_tire_half_width_mm": params.differential_wheel_half_width_m * 1000.0,
            }
        )
    caps = []
    for name in ("mast_cap_center", "mast_cap_xpos", "mast_cap_xneg"):
        gid = geom_id(model, name)
        geom_type = int(model.geom_type[gid])
        caps.append(
            {
                "name": name,
                "type": "box" if geom_type == int(mujoco.mjtGeom.mjGEOM_BOX) else "cylinder",
                "size_mm": (np.asarray(model.geom_size[gid]) * 1000.0).round(4).tolist(),
                "pos_mm": (np.asarray(model.geom_pos[gid]) * 1000.0).round(4).tolist(),
            }
        )
    return {
        "wheel_count_per_wheel": 1,
        "wheels": wheels,
        "mast_cap": caps,
        "cad_cap_length_mm": params.magnet_spec.cap_length_m * 1000.0,
        "cad_cap_width_mm": params.magnet_spec.cap_width_m * 1000.0,
        "cad_cap_height_mm": params.magnet_spec.cap_height_m * 1000.0,
        "continuous_sphere_capsule_pitch_onset_deg": capsule_pitch_onset_deg(params),
        "inner_bead_surface": inner_bead_surface_audit(params),
    }


def contact_names(model: mujoco.MjModel, contact: mujoco.MjContact) -> str:
    n1 = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_GEOM, contact.geom1) or ""
    n2 = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_GEOM, contact.geom2) or ""
    return n1 + "|" + n2


def run_case(args: tuple[float, float, float, float, float, int, float, float, int]) -> dict[str, object]:
    (
        tire_half_width,
        contact_time_constant,
        rolling_friction,
        wheel_friction,
        tire_compression,
        direction,
        duration_s,
        settle_s,
        bead_count,
    ) = args
    params = DEFAULT_PARAMETERS.with_overrides(
        drive_layout="differential2",
        traction_effectiveness=0.0,
        shell_floor_rolling_friction=rolling_friction,
        differential_wheel_friction=wheel_friction,
        differential_tire_contact_half_width_m=tire_half_width,
        differential_tire_radial_compression_m=tire_compression,
        internal_contact_time_constant_s=contact_time_constant,
        inner_bead_count=bead_count,
    )
    model = mujoco.MjModel.from_xml_string(generate_mjcf(params))
    data = mujoco.MjData(model)
    contact_geom_ids: set[int] = set()
    for geom_id in range(model.ngeom):
        name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_GEOM, geom_id)
        if name and ("mast_cap" in name or (name.startswith("wheel_") and "_contact" in name)):
            contact_geom_ids.add(geom_id)

    def contact_measurements() -> tuple[float, float, float]:
        cap_n = 0.0
        wheel_n = 0.0
        deepest = 0.0
        for contact_index in range(data.ncon):
            contact = data.contact[contact_index]
            if contact.geom1 not in contact_geom_ids and contact.geom2 not in contact_geom_ids:
                continue
            names = contact_names(model, contact)
            force = np.zeros(6)
            mujoco.mj_contactForce(model, data, contact_index, force)
            if "mast_cap" in names:
                cap_n += abs(float(force[0]))
            if "wheel_" in names:
                wheel_n += abs(float(force[0]))
            deepest = max(deepest, -float(contact.dist))
        return cap_n, wheel_n, deepest * 1000.0

    def contact_penetration_mm() -> float:
        deepest = 0.0
        for contact_index in range(data.ncon):
            contact = data.contact[contact_index]
            if contact.geom1 in contact_geom_ids or contact.geom2 in contact_geom_ids:
                deepest = max(deepest, -float(contact.dist))
        return deepest * 1000.0

    samples: list[tuple[float, float]] = []
    cap_normal: list[float] = []
    wheel_normal: list[float] = []
    penetration_mm: list[float] = []
    command = 10.0 * direction
    sample_every = max(1, int(0.1 / params.physics_dt_s))
    steps = int((settle_s + duration_s) / params.physics_dt_s)
    settle_step = int(round(settle_s / params.physics_dt_s))
    final2_start_s = settle_s + duration_s - 2.0
    max_penetration_mm = 0.0
    final2_max_penetration_mm = 0.0
    settle_cap_n = 0.0
    settle_wheel_n = 0.0
    settle_penetration_mm = 0.0
    mujoco.mj_forward(model, data)
    for step in range(steps + 1):
        time_s = step * params.physics_dt_s
        penetration_now_mm = contact_penetration_mm()
        max_penetration_mm = max(max_penetration_mm, penetration_now_mm)
        if time_s >= final2_start_s:
            final2_max_penetration_mm = max(final2_max_penetration_mm, penetration_now_mm)
        if step == settle_step:
            settle_cap_n, settle_wheel_n, settle_penetration_mm = contact_measurements()
        if step % sample_every == 0:
            samples.append((time_s, float(data.qpos[0])))
            cap_n, wheel_n, _ = contact_measurements()
            cap_normal.append(cap_n)
            wheel_normal.append(wheel_n)
            penetration_mm.append(penetration_now_mm)
        if step == steps:
            break
        if time_s >= settle_s:
            data.ctrl[:] = [command, command]
        else:
            data.ctrl[:] = [0.0, 0.0]
        mujoco.mj_step(model, data)

    series = np.asarray(samples)

    def x_at(time_s: float) -> float:
        return float(series[np.argmin(abs(series[:, 0] - time_s)), 1]) * 1000.0

    x_reference = x_at(settle_s)

    def x_displaced(time_s: float) -> float:
        return x_at(time_s) - x_reference

    relative_positions_mm = (series[:, 1] * 1000.0 - x_reference) * direction
    x4 = x_displaced(settle_s + min(4.0, duration_s))
    x8 = x_displaced(settle_s + min(8.0, duration_s))
    final = x_displaced(settle_s + duration_s)
    late_window = min(4.0, duration_s)
    late_velocity = (final - x_displaced(settle_s + duration_s - late_window)) / late_window if late_window > 0.0 else 0.0
    signed_late_velocity = late_velocity * direction
    signed_final = final * direction
    weight_n = (params.total_internal_mass_kg + params.shell_mass_kg + params.head_mass_kg) * params.gravity_m_s2
    final_sample_count = min(len(cap_normal), int(2.0 / 0.1))
    cap_mean = float(np.mean(cap_normal[-final_sample_count:]))
    wheel_mean = float(np.mean(wheel_normal[-final_sample_count:]))
    cap_transient_mean = float(np.mean(cap_normal))
    wheel_transient_mean = float(np.mean(wheel_normal))
    return {
        "tire_half_width_m": tire_half_width,
        "contact_time_constant_s": contact_time_constant,
        "rolling_friction": rolling_friction,
        "wheel_friction": wheel_friction,
        "tire_compression_m": tire_compression,
        "direction": "forward" if direction > 0 else "reverse",
        "duration_s": duration_s,
        "x_4s_mm": x4 * direction,
        "x_8s_mm": x8 * direction,
        "x_final_mm": signed_final,
        "late_velocity_mm_s": signed_late_velocity,
        "peak_signed_x_mm": float(relative_positions_mm.max()),
        "useful_5mm_s": bool(signed_final >= 50.0 and signed_late_velocity >= 5.0),
        "cap_normal_mean_n": cap_mean,
        "cap_normal_max_n": float(np.max(cap_normal)),
        "wheel_normal_mean_n": wheel_mean,
        "wheel_normal_max_n": float(np.max(wheel_normal)),
        "cap_normal_full_run_mean_n": cap_transient_mean,
        "wheel_normal_full_run_mean_n": wheel_transient_mean,
        "cap_normal_after_settle_n": settle_cap_n,
        "wheel_normal_after_settle_n": settle_wheel_n,
        "contact_penetration_after_settle_mm": settle_penetration_mm,
        "max_contact_penetration_final2s_mm": final2_max_penetration_mm,
        "cap_mean_over_total_weight": cap_mean / weight_n,
        "wheel_mean_over_total_weight": wheel_mean / weight_n,
        "max_contact_penetration_mm": max_penetration_mm,
        "total_weight_n": weight_n,
    }


def markdown_report(summary: dict[str, object]) -> str:
    rows = summary["rows"]
    lines = [
        "# Magnet-free differential contact probe",
        "",
        "Constant +10/-10 rad/s wheel commands step MuJoCo directly after a zero-command settle. The runtime magnetic force model is not called. Normal-force means use final-2 s samples and force maxima use 0.1 s samples; penetration maxima are tracked every physics step. `inner_bead_surface` radial gaps are a ray-cast proxy for the geometric depth past the ideal inner sphere before intersecting the nearest tangent bead surface.",
        "`useful` means at least 50 mm signed travel and at least 5 mm/s signed speed over the last 4 s; it is a screening threshold, not a product requirement.",
        "",
        "| width [mm] | compression [mm] | tc [s] | rolling | wheel friction | direction | x4 [mm] | x final [mm] | late v [mm/s] | useful | cap mean/max [N] | wheel mean/max [N] | penetration max [mm] |",
        "|---:|---:|---:|---:|---:|---|---:|---:|---:|---|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            "| {width:.2f} | {compression:.2f} | {tc:.3f} | {rolling:.4f} | {friction:.2f} | {direction} | {x4:.1f} | {xf:.1f} | {v:.1f} | {useful} | {capm:.1f}/{capx:.1f} | {wheelm:.1f}/{wheelx:.1f} | {pen:.2f} |".format(
                width=1000.0 * row["tire_half_width_m"],
                compression=1000.0 * row["tire_compression_m"],
                tc=row["contact_time_constant_s"],
                rolling=row["rolling_friction"],
                friction=row["wheel_friction"],
                direction=row["direction"],
                x4=row["x_4s_mm"],
                xf=row["x_final_mm"],
                v=row["late_velocity_mm_s"],
                useful="yes" if row["useful_5mm_s"] else "no",
                capm=row["cap_normal_mean_n"],
                capx=row["cap_normal_max_n"],
                wheelm=row["wheel_normal_mean_n"],
                wheelx=row["wheel_normal_max_n"],
                pen=row["max_contact_penetration_mm"],
            )
        )
    lines.extend(["", "## Contact geometry audit", "", "```json", json.dumps(summary["geometry"], indent=2), "```", ""])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--tire-contact-half-widths", type=float, nargs="+", default=[0.0018, 0.0025, 0.0035])
    parser.add_argument("--contact-time-constants", type=float, nargs="+", default=[0.01, 0.02, 0.05])
    parser.add_argument("--tire-compressions", type=float, nargs="+", default=[0.0])
    parser.add_argument("--rolling-frictions", type=float, nargs="+", default=[0.0001, 0.001, 0.01])
    parser.add_argument("--wheel-frictions", type=float, nargs="+", default=[0.5, 1.0, 1.5])
    parser.add_argument("--duration-s", type=float, default=12.0)
    parser.add_argument("--settle-s", type=float, default=0.8)
    parser.add_argument("--bead-count", type=int, default=3072)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    case_args = [
        (
            width,
            time_constant,
            rolling,
            friction,
            compression,
            direction,
            args.duration_s,
            args.settle_s,
            args.bead_count,
        )
        for width in args.tire_contact_half_widths
        for compression in args.tire_compressions
        for time_constant in args.contact_time_constants
        for rolling in args.rolling_frictions
        for friction in args.wheel_frictions
        for direction in (1, -1)
    ]
    started = time.perf_counter()
    with mp.Pool(min(args.workers, len(case_args))) as pool:
        rows = pool.map(run_case, case_args)
    rows.sort(
        key=lambda row: (
            row["tire_half_width_m"],
            row["tire_compression_m"],
            row["contact_time_constant_s"],
            row["rolling_friction"],
            row["wheel_friction"],
            row["direction"],
        )
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "duration_s": args.duration_s,
        "settle_s": args.settle_s,
        "bead_count": args.bead_count,
        "wall_time_s": time.perf_counter() - started,
        "magnet_free": True,
        "geometry": contact_geometry_audit(args.bead_count),
        "rows": rows,
    }
    (args.output_dir / "contact_geometry_probe.json").write_text(json.dumps(summary, indent=2) + "\n")
    (args.output_dir / "contact_geometry_probe.md").write_text(markdown_report(summary))
    useful = sum(bool(row["useful_5mm_s"]) for row in rows)
    print(f"contact probe: {useful}/{len(rows)} cases meet the 5 mm/s screening threshold")
    print(f"summary: {args.output_dir / 'contact_geometry_probe.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
