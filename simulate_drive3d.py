#!/usr/bin/env python3
"""Run and sweep the MuJoCo/MJX 3D simulation of the AIDA BB-8 drive."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from simulation.drive3d.analysis import save_run, serializable_metrics, write_sweep_summary
from simulation.drive3d.config import DEFAULT_PARAMETERS, Drive3DParameters
from simulation.drive3d.render import render_trajectory
from simulation.drive3d.runtime import Drive3DSimulator

ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT = ROOT / "simulation" / "results" / "drive3d"


def run_case(
    params: Drive3DParameters,
    *,
    duration_s: float,
    use_gpu: bool,
    seed: int,
    velocity_xy: tuple[float, float],
    output_dir: Path | None = None,
    name: str = "baseline",
):
    simulator = Drive3DSimulator(params, use_gpu=use_gpu, seed=seed)
    log, metrics = simulator.run(duration_s, velocity_command_xy=velocity_xy)
    paths = {}
    if output_dir is not None:
        paths = save_run(output_dir, log, metrics, params, xml=simulator.xml, name=name)
    return log, metrics, paths


def resolve_duration_s(
    duration_arg: float | None,
    *,
    sweep: bool,
    fast: bool,
    startup_time_s: float,
    release_time_s: float,
) -> float:
    if fast:
        return 0.35
    if duration_arg is not None:
        return duration_arg
    if sweep:
        return startup_time_s + release_time_s + 2.0
    return 2.0


def sweep_cases(base: Drive3DParameters) -> list[tuple[str, Drive3DParameters, tuple[float, float], int]]:
    cases: list[tuple[str, Drive3DParameters, tuple[float, float], int]] = [
        ("hold_nominal", base, (0.0, 0.0), 0),
        ("move_x_nominal", base, (0.5, 0.0), 1),
        ("move_y_nominal", base, (0.0, 0.5), 2),
        ("move_diag_nominal", base, (0.35, 0.35), 3),
    ]
    for value in (0.0, 0.04, 0.12):
        cases.append((f"motor_delay_{value:.2f}", base.with_overrides(motor_time_constant_s=value), (0.5, 0.0), 10 + int(value * 100)))
    for value in (0.0, 0.5, 1.0, 2.0):
        cases.append(
            (
                f"magnet_scale_{value:.1f}",
                base.with_overrides(magnet_force_scale=value),
                (0.5, 0.0),
                20 + int(value),
            )
        )
    for scale in (0.0, 1.0, 4.0):
        cases.append(
            (
                f"imu_noise_{scale:.1f}",
                base.with_overrides(
                    accel_noise_m_s2=base.accel_noise_m_s2 * scale,
                    gyro_noise_rad_s=base.gyro_noise_rad_s * scale,
                ),
                (0.5, 0.0),
                30 + int(scale),
            )
        )
    for value in (0.01, 0.03, 0.08):
        if base.drive_layout == "differential2":
            cases.append((f"wheel_friction_{value:.2f}", base.with_overrides(differential_wheel_friction=value), (0.5, 0.0), 40 + int(value * 100)))
        else:
            cases.append((f"omni_axial_friction_{value:.2f}", base.with_overrides(omni_axial_friction=value, wheel_friction=value), (0.5, 0.0), 40 + int(value * 100)))
    for value in (1.0, 3.0, 6.0):
        cases.append((f"traction_effectiveness_{value:.1f}", base.with_overrides(traction_effectiveness=value), (0.5, 0.0), 60 + int(value)))
    for value in (0.2, 0.3, 0.4):
        cases.append((f"magnet_lateral_scale_{value:.1f}", base.with_overrides(magnet_lateral_force_scale=value), (0.5, 0.0), 80 + int(value * 100)))
    for value in (0.10, 0.15, 0.20):
        cases.append((f"ptfe_friction_{value:.2f}", base.with_overrides(head_shell_friction=value), (0.5, 0.0), 90 + int(value * 100)))
    if base.drive_layout == "differential2":
        # The differential cart's ballast is part of its CAD-derived mass
        # properties, so the cross steel/lead keel masses do not apply.  Vary
        # the documented cavity-fill scenarios instead (design estimates).
        from simulation.diff_drive_mass import DIFF_DRIVE_MASS

        ballast_variants = (
            ("unballasted", DIFF_DRIVE_MASS.unballasted_internal_mass_kg - 2 * DIFF_DRIVE_MASS.wheel_mass_kg, DIFF_DRIVE_MASS.unballasted_com_below_center_m),
            ("lead_ballast", DIFF_DRIVE_MASS.chassis_mass_kg, DIFF_DRIVE_MASS.chassis_com_below_center_m),
        )
        for label, chassis_mass, com_below in ballast_variants:
            for acceleration in (0.03, 0.06, 0.12, 0.18):
                cases.append(
                    (
                        f"{label}_accel_{acceleration:.2f}",
                        base.with_overrides(
                            differential_chassis_mass_kg=chassis_mass,
                            differential_chassis_com_below_center_m=com_below,
                            controller_normal_acceleration_m_s2=acceleration,
                            controller_head_retention_operation_acceleration_limit_m_s2=acceleration,
                        ),
                        (0.5, 0.0),
                        70 + int(chassis_mass * 1000) + int(acceleration * 100),
                    )
                )
    else:
        for label, total_mass, ballast in (("steel_ballast", 0.522, 0.122), ("lead_ballast", 0.577, 0.177)):
            for acceleration in (0.03, 0.06, 0.12, 0.18):
                cases.append(
                    (
                        f"{label}_accel_{acceleration:.2f}",
                        base.with_overrides(
                            chassis_mass_kg=total_mass,
                            keel_ballast_mass_kg=ballast,
                            controller_normal_acceleration_m_s2=acceleration,
                            controller_head_retention_operation_acceleration_limit_m_s2=acceleration,
                        ),
                        (0.5, 0.0),
                        70 + int(total_mass * 1000) + int(acceleration * 100),
                    )
                )
    cases.append(("encoder_stall_protection", base.with_overrides(encoder_stall_fault_enabled=True, encoder_traction_fraction=0.0, simulated_encoder_stall=True), (0.5, 0.0), 50))
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=float, default=None, help="run duration; defaults to 2 s, or startup time plus 2 s for sweeps")
    parser.add_argument("--gpu", action="store_true", help="use MJX CUDA stepping on the NVIDIA GPU")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--velocity-x", type=float, default=0.0)
    parser.add_argument("--magnet-option", choices=("b15x3", "a20x5"), default="b15x3")
    parser.add_argument("--drive-layout", choices=("cross4", "differential2"), default="cross4")
    parser.add_argument("--controller-acceleration", type=float, default=None)
    parser.add_argument("--head-retention-startup-time", type=float, default=None)
    parser.add_argument("--head-retention-torque-ramp", type=float, default=None)
    parser.add_argument("--head-retention-acceleration", type=float, default=None)
    parser.add_argument("--head-retention-speed", type=float, default=None)
    parser.add_argument("--head-retention-torque", type=float, default=None, help="equivalent planar torque limit in N m")
    parser.add_argument("--head-retention-centering-x", type=float, default=None, help="x tilt-centering speed gain in m/s per rad")
    parser.add_argument("--head-retention-centering-y", type=float, default=None, help="y tilt-centering speed gain in m/s per rad")
    parser.add_argument("--head-retention-position-gain-scale", type=float, default=None)
    parser.add_argument("--head-retention-velocity-gain-scale", type=float, default=None)
    parser.add_argument("--head-retention-tilt-gain-scale", type=float, default=None)
    parser.add_argument("--head-retention-tilt-rate-gain-scale", type=float, default=None)
    parser.add_argument("--head-retention-release-time", type=float, default=None)
    parser.add_argument("--head-retention-operation-acceleration", type=float, default=None)
    parser.add_argument("--head-retention-operation-speed", type=float, default=None)
    parser.add_argument("--head-retention-operation-torque", type=float, default=None, help="post-release planar torque limit in N m")
    parser.add_argument("--keel-ballast", type=float, default=0.0, help="low keel ballast mass in kg")
    parser.add_argument("--velocity-y", type=float, default=0.0)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--sweep", action="store_true", help="run the broad condition sweep")
    parser.add_argument("--traction-effectiveness", type=float, default=None, help="override the torque-proxy traction effectiveness; 0 validates pure contact physics")
    parser.add_argument("--wheel-friction", type=float, default=None, help="override the active wheel contact friction")
    parser.add_argument("--fast", action="store_true", help="use a shorter smoke-test duration")
    parser.add_argument("--render", action="store_true", help="render the baseline trajectory as an mp4")
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    base = DEFAULT_PARAMETERS.with_overrides(
        magnet_option=args.magnet_option,
        keel_ballast_mass_kg=args.keel_ballast,
        drive_layout=args.drive_layout,
    )
    if args.keel_ballast:
        base = base.with_overrides(chassis_mass_kg=base.chassis_mass_kg + args.keel_ballast)
    if args.controller_acceleration is not None:
        base = base.with_overrides(controller_normal_acceleration_m_s2=args.controller_acceleration)
    friction_overrides = {}
    if args.traction_effectiveness is not None:
        friction_overrides["traction_effectiveness"] = args.traction_effectiveness
    if args.wheel_friction is not None:
        friction_overrides["differential_wheel_friction" if args.drive_layout == "differential2" else "wheel_friction"] = args.wheel_friction
    if friction_overrides:
        base = base.with_overrides(**friction_overrides)
    retention_overrides = {
        "controller_head_retention_startup_time_s": args.head_retention_startup_time,
        "controller_head_retention_torque_ramp_s": args.head_retention_torque_ramp,
        "controller_head_retention_acceleration_limit_m_s2": args.head_retention_acceleration,
        "controller_head_retention_speed_limit_m_s": args.head_retention_speed,
        "controller_head_retention_torque_limit_nm": args.head_retention_torque,
        "controller_head_retention_centering_x_gain_m_s_per_rad": args.head_retention_centering_x,
        "controller_head_retention_centering_y_gain_m_s_per_rad": args.head_retention_centering_y,
        "controller_head_retention_position_gain_scale": args.head_retention_position_gain_scale,
        "controller_head_retention_velocity_gain_scale": args.head_retention_velocity_gain_scale,
        "controller_head_retention_tilt_gain_scale": args.head_retention_tilt_gain_scale,
        "controller_head_retention_tilt_rate_gain_scale": args.head_retention_tilt_rate_gain_scale,
        "controller_head_retention_release_time_s": args.head_retention_release_time,
        "controller_head_retention_operation_acceleration_limit_m_s2": args.head_retention_operation_acceleration,
        "controller_head_retention_operation_speed_limit_m_s": args.head_retention_operation_speed,
        "controller_head_retention_operation_torque_limit_nm": args.head_retention_operation_torque,
    }
    retention_overrides = {key: value for key, value in retention_overrides.items() if value is not None}
    if retention_overrides:
        base = base.with_overrides(**retention_overrides)
    duration = resolve_duration_s(
        args.duration,
        sweep=args.sweep,
        fast=args.fast,
        startup_time_s=base.controller_head_retention_startup_time_s,
        release_time_s=base.controller_head_retention_release_time_s,
    )

    if not args.sweep:
        log, metrics, paths = run_case(
            base,
            duration_s=duration,
            use_gpu=args.gpu,
            seed=args.seed,
            velocity_xy=(args.velocity_x, args.velocity_y),
            output_dir=args.output_dir,
        )
        if args.render:
            arrays = log.arrays()
            video_path = args.output_dir / "baseline_simulation.mp4"
            render_trajectory(arrays["qpos"], arrays["time_s"], base, video_path)
            paths["video"] = video_path
        print(json.dumps({"metrics": serializable_metrics(metrics), "paths": {k: str(v) for k, v in paths.items()}}, indent=2))
        return 0 if bool(metrics["finite"]) else 1

    rows: list[dict[str, object]] = []
    started = time.perf_counter()
    for index, (name, params, velocity, seed) in enumerate(sweep_cases(base)):
        case_started = time.perf_counter()
        simulator = Drive3DSimulator(params, use_gpu=args.gpu, seed=seed)
        log, metrics = simulator.run(duration, velocity_command_xy=velocity)
        case_dir = args.output_dir / "sweep"
        paths = save_run(case_dir, log, metrics, params, xml=simulator.xml, name=name)
        row: dict[str, object] = {
            "case": name,
            "backend": metrics["backend"],
            "case_wall_time_s": time.perf_counter() - case_started,
            "metrics": serializable_metrics(metrics),
            "plot": str(paths["plot"]),
        }
        rows.append(row)
        print(f"[{index + 1}/{len(sweep_cases(base))}] {name}: finite={metrics['finite']} detaches={metrics['head_detach_count']}")
    write_sweep_summary(rows, args.output_dir / "sweep" / "sweep_summary.json")
    print(json.dumps({"cases": len(rows), "wall_time_s": time.perf_counter() - started, "summary": str(args.output_dir / "sweep" / "sweep_summary.json")}, indent=2))
    return 0 if all(bool(row["metrics"]["finite"]) for row in rows) else 1  # type: ignore[index]


if __name__ == "__main__":
    raise SystemExit(main())
