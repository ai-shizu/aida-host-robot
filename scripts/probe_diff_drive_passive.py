#!/usr/bin/env python3
"""Probe passive settling of the differential-drive 3D contact model."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import mujoco
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from simulation.drive3d.config import DEFAULT_PARAMETERS  # noqa: E402
from simulation.drive3d.runtime import Drive3DSimulator, quat_to_matrix, rotation_error_roll_pitch  # noqa: E402


def run_passive(params, duration_s: float, free_wheels: bool) -> dict[str, float | int]:
    simulator = Drive3DSimulator(params, seed=0)
    if free_wheels:
        if simulator.xml.count('kv="0.01"') == 0:
            raise RuntimeError("wheel velocity actuator damping was not found in the generated XML")
        xml = simulator.xml.replace('kv="0.01"', 'kv="0.0"')
        simulator.model = mujoco.MjModel.from_xml_string(xml)
        simulator.data = mujoco.MjData(simulator.model)
    zero_input = np.zeros(params.wheel_count)
    total_steps = int(round((params.settle_time_s + duration_s) / params.control_dt_s))
    rows = []
    for step in range(total_steps + 1):
        time_s = step * params.control_dt_s - params.settle_time_s
        qpos, qvel = simulator.state()
        shell_xyz, chassis_xyz, head_xyz = simulator.body_positions(qpos)
        _shell_quat, chassis_quat, head_quat = simulator.body_quats(qpos)
        force_head, force_chassis, torque_chassis, torque_head, lateral, _gap, _force = simulator.magnetic_state(
            shell_xyz,
            chassis_xyz,
            chassis_quat,
            head_xyz,
            head_quat,
        )
        if time_s >= 0.0:
            roll_pitch = np.array(rotation_error_roll_pitch(quat_to_matrix(chassis_quat)))
            rows.append(
                (
                    time_s,
                    shell_xyz[0],
                    shell_xyz[1],
                    np.linalg.norm(roll_pitch),
                    np.linalg.norm(qvel[simulator.qveladr["shell"] : simulator.qveladr["shell"] + 2]),
                    lateral,
                )
            )
        if step == total_steps:
            break
        simulator.step_physics(zero_input, force_head, force_chassis, torque_chassis, torque_head)

    samples = np.asarray(rows)
    time_s = samples[:, 0]
    tilt_deg = np.rad2deg(samples[:, 3])
    speed = samples[:, 4]
    at_08 = int(np.argmin(np.abs(time_s - 0.8)))
    final_window = time_s >= time_s[-1] - 0.5
    return {
        "bead_count": params.inner_bead_count,
        "rolling_friction": params.shell_floor_rolling_friction,
        "free_wheels": int(free_wheels),
        "tilt_after_settle_deg": float(tilt_deg[0]),
        "tilt_at_0_8_after_settle_deg": float(tilt_deg[at_08]),
        "max_tilt_deg": float(np.max(tilt_deg)),
        "final_tilt_deg": float(tilt_deg[-1]),
        "final_x_mm": float(samples[-1, 1] * 1000.0),
        "final_y_mm": float(samples[-1, 2] * 1000.0),
        "max_speed_m_s": float(np.max(speed)),
        "final_mean_speed_m_s": float(np.mean(speed[final_window])),
        "max_head_lateral_mm": float(np.max(samples[:, 5]) * 1000.0),
    }


def markdown_table(rows: list[dict[str, float | int]]) -> str:
    lines = [
        "| beads | rolling | free wheels | tilt after settle [deg] | tilt@0.8s after settle [deg] | final tilt [deg] | final x [mm] | final speed [m/s] |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            "| {beads} | {rolling:.4f} | {free} | {settle:.2f} | {tilt08:.2f} | {tilt:.2f} | {x:.1f} | {speed:.4f} |".format(
                beads=row["bead_count"],
                rolling=row["rolling_friction"],
                free=row["free_wheels"],
                settle=row["tilt_after_settle_deg"],
                tilt08=row["tilt_at_0_8_after_settle_deg"],
                tilt=row["final_tilt_deg"],
                x=row["final_x_mm"],
                speed=row["final_mean_speed_m_s"],
            )
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--bead-counts", type=int, nargs="+", default=[768, 1536, 3072, 6144])
    parser.add_argument("--rolling-frictions", type=float, nargs="+", default=[0.001])
    parser.add_argument("--duration-s", type=float, default=8.0)
    parser.add_argument("--braked", action="store_true", help="keep the wheel velocity actuators enabled at zero speed")
    args = parser.parse_args()

    rows = []
    for bead_count in args.bead_counts:
        for rolling in args.rolling_frictions:
            params = DEFAULT_PARAMETERS.with_overrides(
                drive_layout="differential2",
                traction_effectiveness=0.0,
                inner_bead_count=bead_count,
                shell_floor_rolling_friction=rolling,
            )
            row = run_passive(params, args.duration_s, free_wheels=not args.braked)
            rows.append(row)
            print(
                f"beads={bead_count} rolling={rolling:g}: tilt_after_settle={row['tilt_after_settle_deg']:.2f}deg "
                f"final_tilt={row['final_tilt_deg']:.2f}deg final_x={row['final_x_mm']:.1f}mm "
                f"final_speed={row['final_mean_speed_m_s']:.4f}m/s"
            )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "passive_probe.json").write_text(json.dumps(rows, indent=2) + "\n")
    (args.output_dir / "passive_probe.md").write_text(markdown_table(rows))
    print(f"summary: {args.output_dir / 'passive_probe.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
