#!/usr/bin/env python3
"""Optimize the two-wheel AIDA configuration with simulation-guided ML screening."""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("XLA_PYTHON_CLIENT_MEM_FRACTION", "0.30")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.validate_diff_drive_head_retention import operational_metrics  # noqa: E402
from simulation.drive3d.config import DEFAULT_PARAMETERS  # noqa: E402
from simulation.drive3d.firmware import build_firmware_bridge  # noqa: E402
from simulation.drive3d.runtime import Drive3DSimulator  # noqa: E402

DESIGN_NAMES = [
    "operation_acceleration_m_s2",
    "operation_speed_m_s",
    "operation_torque_nm",
    "tilt_damping_x_gain_m_per_rad",
    "tilt_damping_y_gain_m_per_rad",
    "contact_half_track_m",
    "tire_radial_compression_m",
    "cap_interface_friction",
]

DESIGN_BOUNDS = np.array(
    [
        [0.02, 0.12],
        [0.025, 0.080],
        [0.0015, 0.0080],
        [0.0, 0.20],
        [0.0, 0.20],
        [0.020, 0.030],
        [0.0, 0.0005],
        [0.02, 0.50],
    ],
    dtype=float,
)

BASELINE_DESIGN = np.array([0.06, 0.055, 0.005, 0.0, 0.0, 0.025, 0.0, 0.5], dtype=float)


@dataclass(frozen=True)
class EnvironmentSpec:
    key: str
    rolling_friction: float
    wheel_friction: float
    tire_contact_half_width_m: float
    contact_time_constant_s: float


TRAIN_ENVIRONMENTS = (
    EnvironmentSpec("train_nominal_contact", 0.001, 1.0, 0.0035, 0.02),
    EnvironmentSpec("train_soft_low_traction", 0.0005, 0.7, 0.0025, 0.03),
)

HOLDOUT_ENVIRONMENTS = (
    EnvironmentSpec("holdout_hard_narrow_contact", 0.001, 1.2, 0.0018, 0.01),
    EnvironmentSpec("holdout_high_rolling_resistance", 0.01, 0.8, 0.0035, 0.02),
)


@dataclass(frozen=True)
class TrialSpec:
    design_id: int
    round_index: int
    design: tuple[float, ...]
    environment: EnvironmentSpec
    direction: str
    seed: int
    surface: str
    use_gpu: bool
    startup_time_s: float
    operation_duration_s: float
    drive_before_stop_s: float
    target_displacement_mm: float
    use_final_position_objective: bool = False
    configuration: str | None = None


def denormalize_design(unit: np.ndarray) -> np.ndarray:
    span = DESIGN_BOUNDS[:, 1] - DESIGN_BOUNDS[:, 0]
    return DESIGN_BOUNDS[:, 0] + np.asarray(unit, dtype=float) * span


def normalized_design(design: np.ndarray) -> np.ndarray:
    span = DESIGN_BOUNDS[:, 1] - DESIGN_BOUNDS[:, 0]
    return (np.asarray(design, dtype=float) - DESIGN_BOUNDS[:, 0]) / span


def design_payload(design: np.ndarray) -> dict[str, float]:
    return {name: float(value) for name, value in zip(DESIGN_NAMES, design, strict=True)}


def parameters_for(design: np.ndarray, environment: EnvironmentSpec, spec: TrialSpec):
    values = design_payload(design)
    return DEFAULT_PARAMETERS.with_overrides(
        drive_layout="differential2",
        traction_effectiveness=0.0,
        encoder_traction_fraction=0.0,
        inner_surface_model=spec.surface,
        shell_floor_rolling_friction=environment.rolling_friction,
        differential_wheel_friction=environment.wheel_friction,
        differential_tire_contact_half_width_m=environment.tire_contact_half_width_m,
        internal_contact_time_constant_s=environment.contact_time_constant_s,
        differential_contact_half_track_m=values["contact_half_track_m"],
        differential_tire_radial_compression_m=values["tire_radial_compression_m"],
        mast_cap_friction=values["cap_interface_friction"],
        controller_head_retention_startup_time_s=spec.startup_time_s,
        controller_head_retention_torque_ramp_s=spec.startup_time_s,
        controller_head_retention_operation_acceleration_limit_m_s2=values["operation_acceleration_m_s2"],
        controller_head_retention_operation_speed_limit_m_s=values["operation_speed_m_s"],
        controller_head_retention_operation_torque_limit_nm=values["operation_torque_nm"],
        controller_head_retention_tilt_damping_x_gain_m_per_rad=values["tilt_damping_x_gain_m_per_rad"],
        controller_head_retention_tilt_damping_y_gain_m_per_rad=values["tilt_damping_y_gain_m_per_rad"],
    )


def _metric_float(metrics: dict[str, Any], key: str, default: float) -> float:
    value = metrics.get(key)
    if value is None:
        return default
    return float(value)


def score_case(
    metrics: dict[str, Any],
    direction: str,
    target_displacement_mm: float,
    *,
    use_final_position_objective: bool = False,
) -> dict[str, float | bool]:
    sign = 1.0 if direction == "forward_stop" else -1.0
    raw_stop_displacement = _metric_float(metrics, "displacement_at_stop_command_mm", 0.0)
    directed_displacement = sign * raw_stop_displacement
    target_error = abs(directed_displacement - target_displacement_mm)
    correct_direction = bool(directed_displacement > 5.0)
    final_speed = _metric_float(metrics, "final_speed_while_attached_m_s", 1.0)
    post_stop_path = _metric_float(metrics, "path_after_stop_while_attached_mm", 500.0)
    max_tilt = _metric_float(metrics, "operation_max_tilt_deg", 90.0)
    max_head_lateral = _metric_float(metrics, "operation_max_head_lateral_mm", 100.0)
    finite = bool(metrics.get("finite", False))
    startup_retained = bool(metrics.get("startup_retained", False))
    head_retained = bool(metrics.get("head_retained", False))
    evaluable = bool(metrics.get("stop_performance_evaluable", False))
    final_position_error = _metric_float(metrics, "final_position_error_from_target_mm", target_error)
    if use_final_position_objective and not head_retained:
        final_position_error = max(final_position_error, 2.0 * target_displacement_mm)
    score_target_error = final_position_error if use_final_position_objective else target_error

    score = (
        1.5 * score_target_error
        + 0.35 * post_stop_path
        + 350.0 * final_speed
        + 0.25 * max_tilt
        + 0.15 * max_head_lateral
    )
    if not finite:
        score += 1000.0
    if not startup_retained:
        score += 150.0
    if not evaluable:
        score += 100.0
    if not head_retained:
        score += 80.0
        detach_time = metrics.get("first_detach_time_s")
        simulation_end_time = metrics.get("simulation_end_time_s")
        if use_final_position_objective and detach_time is not None and simulation_end_time is not None:
            score += 5.0 * max(0.0, float(simulation_end_time) - float(detach_time))
    if not correct_direction:
        score += 80.0 + abs(min(directed_displacement, 0.0))

    success_target_error = final_position_error if use_final_position_objective else target_error
    success = bool(
        finite
        and startup_retained
        and head_retained
        and evaluable
        and correct_direction
        and success_target_error <= 15.0
        and final_speed <= 0.010
        and post_stop_path <= 60.0
    )
    return {
        "score": float(score),
        "success": success,
        "directed_displacement_at_stop_mm": float(directed_displacement),
        "target_error_mm": float(target_error),
        "final_position_error_mm": float(final_position_error),
        "final_speed_m_s": float(final_speed),
        "post_stop_path_mm": float(post_stop_path),
    }


def run_trial(spec: TrialSpec) -> dict[str, Any]:
    design = np.asarray(spec.design, dtype=float)
    environment = spec.environment
    velocity = (0.5, 0.0) if spec.direction == "forward_stop" else (-0.5, 0.0)
    params = parameters_for(design, environment, spec)
    started = time.perf_counter()
    try:
        simulator = Drive3DSimulator(params, use_gpu=spec.use_gpu, seed=spec.seed)
        duration_s = spec.startup_time_s + spec.operation_duration_s
        stop_time_s = spec.startup_time_s + spec.drive_before_stop_s
        log, metrics = simulator.run(
            duration_s,
            velocity_command_xy=velocity,
            command_change_time_s=stop_time_s,
            command_after_xy=(0.0, 0.0),
        )
        arrays = log.arrays()
        combined: dict[str, Any] = dict(metrics)
        combined.update(operational_metrics(arrays, spec.startup_time_s, stop_time_s))
        start = min(int(np.searchsorted(arrays["time_s"], spec.startup_time_s)), len(arrays["time_s"]) - 1)
        direction_sign = 1.0 if spec.direction == "forward_stop" else -1.0
        final_relative_xy_m = arrays["shell_xyz_m"][-1, :2] - arrays["shell_xyz_m"][start, :2]
        target_xy_m = np.array([direction_sign * spec.target_displacement_mm / 1000.0, 0.0])
        combined["final_directed_displacement_mm"] = float(direction_sign * final_relative_xy_m[0] * 1000.0)
        combined["final_position_error_from_target_mm"] = float(np.linalg.norm(final_relative_xy_m - target_xy_m) * 1000.0)
        combined["simulation_end_time_s"] = spec.startup_time_s + spec.operation_duration_s
        scored = score_case(
            combined,
            spec.direction,
            spec.target_displacement_mm,
            use_final_position_objective=spec.use_final_position_objective,
        )
        error = None
    except Exception as exc:  # multiprocessing must return optimizer-usable failures
        combined = {"finite": False}
        scored = {
            "score": 1000.0,
            "success": False,
            "directed_displacement_at_stop_mm": 0.0,
            "target_error_mm": spec.target_displacement_mm,
            "final_speed_m_s": 1.0,
            "post_stop_path_mm": 500.0,
        }
        error = f"{type(exc).__name__}: {exc}"
    compact_keys = [
        "finite",
        "head_retained",
        "startup_retained",
        "first_detach_time_s",
        "detached_before_stop_command",
        "stop_performance_evaluable",
        "operation_max_tilt_deg",
        "operation_max_head_lateral_mm",
        "operation_dx_mm",
        "operation_dy_mm",
        "displacement_at_stop_command_mm",
        "path_after_stop_while_attached_mm",
        "net_displacement_after_stop_while_attached_mm",
        "speed_at_stop_command_m_s",
        "final_speed_while_attached_m_s",
        "final_mean_speed_m_s",
        "final_directed_displacement_mm",
        "final_position_error_from_target_mm",
    ]
    return {
        "design_id": spec.design_id,
        "round_index": spec.round_index,
        "configuration": spec.configuration,
        "direction": spec.direction,
        "seed": spec.seed,
        "surface": spec.surface,
        "environment": asdict(environment),
        "design": design_payload(design),
        "score": scored["score"],
        "success": scored["success"],
        "success_terms": scored,
        "metrics": {key: combined.get(key) for key in compact_keys},
        "wall_time_s": time.perf_counter() - started,
        "error": error,
    }


def trial_specs_for_design(
    design_id: int,
    round_index: int,
    design: np.ndarray,
    environments: tuple[EnvironmentSpec, ...],
    *,
    seed_offset: int,
    surface: str,
    use_gpu: bool,
    startup_time_s: float,
    operation_duration_s: float,
    drive_before_stop_s: float,
    target_displacement_mm: float,
    use_final_position_objective: bool = False,
    configuration: str | None = None,
) -> list[TrialSpec]:
    return [
        TrialSpec(
            design_id=design_id,
            round_index=round_index,
            design=tuple(float(value) for value in design),
            environment=environment,
            direction=direction,
            seed=seed_offset + (1 if direction == "forward_stop" else 2),
            surface=surface,
            use_gpu=use_gpu,
            startup_time_s=startup_time_s,
            operation_duration_s=operation_duration_s,
            drive_before_stop_s=drive_before_stop_s,
            target_displacement_mm=target_displacement_mm,
            use_final_position_objective=use_final_position_objective,
            configuration=configuration,
        )
        for environment in environments
        for direction in ("forward_stop", "reverse_stop")
    ]


def summarize_designs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(int(row["design_id"]), []).append(row)
    summaries = []
    for design_id, group in sorted(grouped.items()):
        scores = np.asarray([row["score"] for row in group], dtype=float)
        successes = np.asarray([row["success"] for row in group], dtype=bool)
        summaries.append(
            {
                "design_id": design_id,
                "round_index": int(group[0]["round_index"]),
                "design": group[0]["design"],
                "trial_count": len(group),
                "mean_score": float(np.mean(scores)),
                "worst_score": float(np.max(scores)),
                "std_score": float(np.std(scores)),
                "success_count": int(np.count_nonzero(successes)),
                "success_rate": float(np.mean(successes)),
                "mean_target_error_mm": float(np.mean([row["success_terms"]["target_error_mm"] for row in group])),
                "mean_post_stop_path_mm": float(np.mean([row["success_terms"]["post_stop_path_mm"] for row in group])),
                "mean_final_speed_m_s": float(np.mean([row["success_terms"]["final_speed_m_s"] for row in group])),
            }
        )
    return sorted(summaries, key=lambda row: (row["mean_score"], -row["success_rate"]))


def choose_batch(
    model: Any,
    rng: np.random.Generator,
    evaluated: list[np.ndarray],
    *,
    batch_size: int,
    pool_size: int,
    fixed_unit_values: dict[int, float] | None = None,
) -> list[np.ndarray]:
    unit_pool = rng.random((pool_size, len(DESIGN_NAMES)))
    for index, value in (fixed_unit_values or {}).items():
        unit_pool[:, index] = value
    candidates = denormalize_design(unit_pool)
    tree_predictions = np.stack([tree.predict(candidates) for tree in model.estimators_], axis=0)
    means = np.mean(tree_predictions, axis=0)
    stds = np.std(tree_predictions, axis=0)
    acquisition = means - 0.35 * stds
    order = np.argsort(acquisition)
    evaluated_units = [normalized_design(design) for design in evaluated]
    chosen: list[np.ndarray] = []
    chosen_units: list[np.ndarray] = []
    for index in order:
        unit = unit_pool[index]
        references = chosen_units + evaluated_units
        if references:
            distances = [float(np.linalg.norm(unit - reference)) for reference in references]
            if min(distances) < 0.10:
                continue
        chosen.append(candidates[index])
        chosen_units.append(unit)
        if len(chosen) >= batch_size:
            break
    if len(chosen) < batch_size:
        for index in order:
            if any(np.allclose(candidates[index], row) for row in chosen):
                continue
            chosen.append(candidates[index])
            if len(chosen) >= batch_size:
                break
    return chosen


def run_trials_parallel(specs: list[TrialSpec], jobs: int) -> list[dict[str, Any]]:
    if not specs:
        return []
    build_firmware_bridge()
    if jobs <= 1:
        return [run_trial(spec) for spec in specs]
    with mp.Pool(processes=jobs) as pool:
        return pool.map(run_trial, specs, chunksize=1)


def fixed_mechanism_unit_values(args: argparse.Namespace) -> dict[int, float]:
    if not args.fixed_current_mechanism:
        return {}
    baseline_unit = normalized_design(BASELINE_DESIGN)
    return {index: float(baseline_unit[index]) for index in (5, 6, 7)}


def constrain_design(design: np.ndarray, args: argparse.Namespace) -> np.ndarray:
    constrained = np.asarray(design, dtype=float).copy()
    if args.fixed_current_mechanism:
        constrained[5:8] = BASELINE_DESIGN[5:8]
    return constrained


def screen(args: argparse.Namespace) -> dict[str, Any]:
    from sklearn.ensemble import RandomForestRegressor

    rng = np.random.default_rng(args.random_seed)
    designs: list[np.ndarray] = [BASELINE_DESIGN.copy()]
    if args.seed_candidates_json is not None:
        seed_payload = json.loads(args.seed_candidates_json.read_text())
        seed_summaries = seed_payload.get("design_summaries", [])
        seed_summary = next((row for row in seed_summaries if row["design_id"] == args.seed_design_id), None)
        if seed_summary is None:
            raise ValueError(f"seed candidates JSON has no design_id {args.seed_design_id}")
        seed_design = control_only_design(seed_summary["design"]) if args.fixed_current_mechanism else seed_summary["design"]
        designs.append(np.asarray([seed_design[name] for name in DESIGN_NAMES], dtype=float))
    span = DESIGN_BOUNDS[:, 1] - DESIGN_BOUNDS[:, 0]
    for _ in range(max(0, args.initial_candidates - len(designs))):
        designs.append(constrain_design(DESIGN_BOUNDS[:, 0] + span * rng.random(len(DESIGN_NAMES)), args))

    all_rows: list[dict[str, Any]] = []
    evaluated: list[np.ndarray] = []
    next_design_id = 0
    started = time.perf_counter()

    for round_index in range(args.rounds + 1):
        if round_index == 0:
            round_designs = designs
        else:
            train_rows = [row for row in all_rows if row["round_index"] < round_index]
            summaries = summarize_designs(train_rows)
            x_rows = []
            y_rows = []
            for summary in summaries:
                x_rows.append([summary["design"][name] for name in DESIGN_NAMES])
                y_rows.append(summary["mean_score"])
            model = RandomForestRegressor(
                n_estimators=160,
                min_samples_leaf=1,
                random_state=args.random_seed + round_index,
                n_jobs=1,
            )
            model.fit(np.asarray(x_rows), np.asarray(y_rows))
            round_designs = choose_batch(
                model,
                rng,
                evaluated,
                batch_size=args.batch_size,
                pool_size=args.surrogate_pool_size,
                fixed_unit_values=fixed_mechanism_unit_values(args),
            )

        specs: list[TrialSpec] = []
        for design in round_designs:
            design_id = next_design_id
            next_design_id += 1
            evaluated.append(np.asarray(design, dtype=float))
            specs.extend(
                trial_specs_for_design(
                    design_id,
                    round_index,
                    np.asarray(design, dtype=float),
                    TRAIN_ENVIRONMENTS,
                    seed_offset=args.seed_offset,
                    surface="beads",
                    use_gpu=False,
                    startup_time_s=args.startup_time_s,
                    operation_duration_s=args.operation_duration_s,
                    drive_before_stop_s=args.drive_before_stop_s,
                    target_displacement_mm=args.target_displacement_mm,
                    use_final_position_objective=args.use_final_position_objective,
                )
            )
        rows = run_trials_parallel(specs, args.jobs)
        all_rows.extend(rows)
        print(f"round {round_index}: {len(rows)} trials complete", flush=True)

    summaries = summarize_designs(all_rows)
    return {
        "purpose": "ML-guided screening of two-wheel differential configurations against head retention, target displacement, and stopping",
        "design_names": DESIGN_NAMES,
        "design_bounds": DESIGN_BOUNDS.tolist(),
        "baseline_design": design_payload(BASELINE_DESIGN),
        "train_environments": [asdict(row) for row in TRAIN_ENVIRONMENTS],
        "success_definition": {
            "head_retained": True,
            "correct_direction_minimum_mm": 5.0,
            "target_error_max_mm": 15.0,
            "final_speed_max_m_s": 0.010,
            "post_stop_path_max_mm": 60.0,
        },
        "protocol": {
            "surface": "beads",
            "backend": "mujoco-cpu",
            "startup_time_s": args.startup_time_s,
            "operation_duration_s": args.operation_duration_s,
            "drive_before_stop_s": args.drive_before_stop_s,
            "target_displacement_mm": args.target_displacement_mm,
            "seed_offset": args.seed_offset,
            "fixed_current_mechanism": args.fixed_current_mechanism,
            "use_final_position_objective": args.use_final_position_objective,
            "seed_candidates_json": str(args.seed_candidates_json) if args.seed_candidates_json else None,
            "seed_design_id": args.seed_design_id,
        },
        "wall_time_s": time.perf_counter() - started,
        "design_summaries": summaries,
        "trials": all_rows,
    }


def validation_environments(args: argparse.Namespace) -> tuple[EnvironmentSpec, ...]:
    return HOLDOUT_ENVIRONMENTS


def comparison_summary(label_rows: list[dict[str, Any]]) -> dict[str, dict[str, float | int]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in label_rows:
        grouped.setdefault(row["configuration"], []).append(row)
    comparison: dict[str, dict[str, float | int]] = {}
    for label, group in grouped.items():
        comparison[label] = {
            "trial_count": len(group),
            "success_count": int(np.count_nonzero([row["success"] for row in group])),
            "success_rate": float(np.mean([row["success"] for row in group])),
            "mean_score": float(np.mean([row["score"] for row in group])),
            "worst_score": float(np.max([row["score"] for row in group])),
            "mean_target_error_mm": float(np.mean([row["success_terms"]["target_error_mm"] for row in group])),
            "mean_post_stop_path_mm": float(np.mean([row["success_terms"]["post_stop_path_mm"] for row in group])),
            "mean_final_speed_m_s": float(np.mean([row["success_terms"]["final_speed_m_s"] for row in group])),
        }
    return comparison


def control_only_design(candidate_design: dict[str, float]) -> dict[str, float]:
    baseline = design_payload(BASELINE_DESIGN)
    return {
        **candidate_design,
        "contact_half_track_m": baseline["contact_half_track_m"],
        "tire_radial_compression_m": baseline["tire_radial_compression_m"],
        "cap_interface_friction": baseline["cap_interface_friction"],
    }


def selected_configurations(
    candidates_json: Path,
    candidate_design_id: int | None = None,
    include_control_only: bool = False,
    include_baseline: bool = True,
    control_only_candidates_json: Path | None = None,
    control_only_design_id: int | None = None,
) -> list[tuple[str, dict[str, float]]]:
    input_payload = json.loads(candidates_json.read_text())
    summaries = input_payload.get("design_summaries", [])
    if not summaries:
        raise ValueError("candidates JSON has no design_summaries")
    baseline_key = design_payload(BASELINE_DESIGN)
    baseline_summary = next((row for row in summaries if row["design"] == baseline_key), summaries[0])
    if candidate_design_id is not None:
        best_summary = next((row for row in summaries if row["design_id"] == candidate_design_id), None)
        if best_summary is None:
            raise ValueError(f"candidates JSON has no design_id {candidate_design_id}")
    else:
        nonbaseline_summaries = [row for row in summaries if row["design"] != baseline_key]
        best_summary = nonbaseline_summaries[0] if nonbaseline_summaries else summaries[0]
    selected = [("best_train", best_summary["design"])]
    if include_baseline:
        selected.insert(0, ("baseline", baseline_summary["design"]))
    if include_control_only:
        reference_summaries = summaries
        reference_name = "candidates JSON"
        if control_only_candidates_json is not None:
            reference_payload = json.loads(control_only_candidates_json.read_text())
            reference_summaries = reference_payload.get("design_summaries", [])
            reference_name = "control-only candidates JSON"
        if control_only_design_id is not None:
            reference_summary = next(
                (row for row in reference_summaries if row["design_id"] == control_only_design_id), None
            )
            if reference_summary is None:
                raise ValueError(f"{reference_name} has no design_id {control_only_design_id}")
        elif control_only_candidates_json is not None:
            nonbaseline_references = [row for row in reference_summaries if row["design"] != baseline_key]
            reference_summary = nonbaseline_references[0] if nonbaseline_references else reference_summaries[0]
        else:
            reference_summary = best_summary
        selected.append(("control_only", control_only_design(reference_summary["design"])))
    return selected


def validation_specs(
    selected: list[tuple[str, dict[str, float]]],
    environments: tuple[EnvironmentSpec, ...],
    args: argparse.Namespace,
    *,
    seed_offset: int,
    surface: str,
    use_gpu: bool,
) -> list[TrialSpec]:
    specs: list[TrialSpec] = []
    for design_index, (label, design_values) in enumerate(selected):
        design = np.asarray([design_values[name] for name in DESIGN_NAMES], dtype=float)
        specs.extend(
            trial_specs_for_design(
                design_index,
                99,
                design,
                environments,
                seed_offset=seed_offset,
                surface=surface,
                use_gpu=use_gpu,
                startup_time_s=args.startup_time_s,
                operation_duration_s=args.operation_duration_s,
                drive_before_stop_s=args.drive_before_stop_s,
                target_displacement_mm=args.target_displacement_mm,
                use_final_position_objective=args.use_final_position_objective,
                configuration=label,
            )
        )
    return specs


def labeled_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    labels = {0: "baseline", 1: "best_train", 2: "control_only"}
    labeled = []
    for row in rows:
        copied = dict(row)
        copied["configuration"] = row.get("configuration") or labels.get(row["design_id"], "best_train")
        labeled.append(copied)
    return labeled


def validate(args: argparse.Namespace) -> dict[str, Any]:
    selected = selected_configurations(
        args.candidates_json,
        args.candidate_design_id,
        include_control_only=args.control_only_validation,
        include_baseline=not getattr(args, "skip_baseline_validation", False),
        control_only_candidates_json=args.control_only_candidates_json,
        control_only_design_id=args.control_only_design_id,
    )
    payload: dict[str, Any] = {}
    if args.validate:
        specs = validation_specs(
            selected,
            validation_environments(args),
            args,
            seed_offset=args.seed_offset + 100,
            surface="beads",
            use_gpu=False,
        )
        rows = run_trials_parallel(specs, args.jobs)
        label_rows = labeled_rows(rows)
        payload.update(
            {
                "holdout_environments": [asdict(row) for row in validation_environments(args)],
                "seed_offset": args.seed_offset + 100,
                "comparison": comparison_summary(label_rows),
                "trials": label_rows,
            }
        )
    if args.smooth_validation:
        smooth_environment_spec = next(
            environment for environment in HOLDOUT_ENVIRONMENTS if environment.key == args.smooth_environment
        )
        smooth_environment = (smooth_environment_spec,)
        smooth_specs = validation_specs(
            selected,
            smooth_environment,
            args,
            seed_offset=args.seed_offset + 200,
            surface="smooth",
            use_gpu=True,
        )
        smooth_rows = labeled_rows(run_trials_parallel(smooth_specs, min(2, args.jobs)))
        payload["smooth_crosscheck"] = {
            "purpose": "T4/MJX smooth continuous inner-surface check; limited to one holdout because GPU stepping is costly",
            "environment": asdict(smooth_environment_spec),
            "seed_offset": args.seed_offset + 200,
            "comparison": comparison_summary(smooth_rows),
            "trials": smooth_rows,
        }
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--initial-candidates", type=int, default=24)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=6)
    parser.add_argument("--surrogate-pool-size", type=int, default=2048)
    parser.add_argument("--random-seed", type=int, default=20261219)
    parser.add_argument("--seed-offset", type=int, default=0)
    parser.add_argument("--startup-time-s", type=float, default=10.0)
    parser.add_argument("--operation-duration-s", type=float, default=6.5)
    parser.add_argument("--drive-before-stop-s", type=float, default=1.5)
    parser.add_argument("--target-displacement-mm", type=float, default=30.0)
    parser.add_argument("--skip-screen", action="store_true")
    parser.add_argument("--validate", action="store_true")
    parser.add_argument("--smooth-validation", action="store_true")
    parser.add_argument("--smooth-environment", choices=[row.key for row in HOLDOUT_ENVIRONMENTS], default=HOLDOUT_ENVIRONMENTS[1].key)
    parser.add_argument("--candidates-json", type=Path, default=None)
    parser.add_argument("--candidate-design-id", type=int, default=None)
    parser.add_argument("--control-only-validation", action="store_true")
    parser.add_argument("--skip-baseline-validation", action="store_true")
    parser.add_argument("--control-only-candidates-json", type=Path, default=None)
    parser.add_argument("--control-only-design-id", type=int, default=None)
    parser.add_argument("--fixed-current-mechanism", action="store_true")
    parser.add_argument("--use-final-position-objective", action="store_true")
    parser.add_argument("--seed-candidates-json", type=Path, default=None)
    parser.add_argument("--seed-design-id", type=int, default=None)
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {}
    screen_path = args.output_dir / "two_wheel_ml_screen.json"
    if not args.skip_screen:
        payload["screen"] = screen(args)
        screen_path.write_text(json.dumps(payload["screen"], indent=2, ensure_ascii=False) + "\n")
    elif screen_path.exists():
        payload["screen"] = json.loads(screen_path.read_text())

    if args.validate or args.smooth_validation:
        candidates_json = args.candidates_json or screen_path
        args.candidates_json = candidates_json
        validation = validate(args)
        payload["validation"] = validation
        if args.validate:
            bead_validation = {key: value for key, value in validation.items() if key != "smooth_crosscheck"}
            (args.output_dir / "two_wheel_holdout_validation.json").write_text(
                json.dumps(bead_validation, indent=2, ensure_ascii=False) + "\n"
            )
        if args.smooth_validation:
            smooth_payload = {"smooth_crosscheck": validation["smooth_crosscheck"]}
            (args.output_dir / "two_wheel_smooth_validation.json").write_text(
                json.dumps(smooth_payload, indent=2, ensure_ascii=False) + "\n"
            )
    print(json.dumps({"output_dir": str(args.output_dir), "keys": sorted(payload)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
