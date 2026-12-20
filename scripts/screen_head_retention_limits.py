#!/usr/bin/env python3
"""ML-guided screen of fixed-50 mm head-mass and magnetic-retention limits."""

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
os.environ.setdefault("XLA_PYTHON_CLIENT_MEM_FRACTION", "0.20")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.compare_closed_loop_braking import candidate19_control_only_design  # noqa: E402
from scripts.optimize_two_wheel_configuration import (  # noqa: E402
    DESIGN_NAMES,
    EnvironmentSpec,
    TrialSpec,
    parameters_for,
)
from scripts.validate_diff_drive_head_retention import operational_metrics  # noqa: E402
from simulation.drive3d.braking import DistanceSpeedBrakingConfig, DistanceSpeedBrakingController  # noqa: E402
from simulation.drive3d.firmware import build_firmware_bridge  # noqa: E402
from simulation.drive3d.runtime import Drive3DSimulator  # noqa: E402

MECHANISM_NAMES = ["head_mass_kg", "magnet_force_scale", "magnet_lateral_force_scale"]
MECHANISM_BOUNDS = np.array(
    [
        [0.025, 0.100],
        [0.50, 2.50],
        [0.40, 2.50],
    ],
    dtype=float,
)
BASELINE_MECHANISM = np.array([0.058, 1.0, 1.0], dtype=float)

SCREEN_ENVIRONMENTS = (
    EnvironmentSpec("nominal_contact", 0.001, 1.0, 0.0035, 0.02),
    EnvironmentSpec("hard_narrow_contact", 0.001, 1.2, 0.0018, 0.01),
    EnvironmentSpec("high_rolling_resistance", 0.01, 0.8, 0.0035, 0.02),
)


@dataclass(frozen=True)
class RetentionTrialSpec:
    design_id: int
    round_index: int
    mechanism: tuple[float, ...]
    control_design: tuple[float, ...]
    environment: EnvironmentSpec
    direction: str
    seed: int
    surface: str
    use_gpu: bool
    startup_time_s: float
    operation_duration_s: float
    drive_before_stop_s: float
    braking_mode: str


def mechanism_payload(mechanism: np.ndarray | tuple[float, ...]) -> dict[str, float]:
    return {name: float(value) for name, value in zip(MECHANISM_NAMES, mechanism, strict=True)}


def control_payload(control_design: np.ndarray | tuple[float, ...]) -> dict[str, float]:
    return {name: float(value) for name, value in zip(DESIGN_NAMES, control_design, strict=True)}


def denormalize_mechanism(unit: np.ndarray) -> np.ndarray:
    span = MECHANISM_BOUNDS[:, 1] - MECHANISM_BOUNDS[:, 0]
    return MECHANISM_BOUNDS[:, 0] + np.asarray(unit, dtype=float) * span


def parameters_for_retention_trial(spec: RetentionTrialSpec):
    optimizer_spec = TrialSpec(
        design_id=spec.design_id,
        round_index=spec.round_index,
        design=spec.control_design,
        environment=spec.environment,
        direction=f"{spec.direction}_stop",
        seed=spec.seed,
        surface=spec.surface,
        use_gpu=spec.use_gpu,
        startup_time_s=spec.startup_time_s,
        operation_duration_s=spec.operation_duration_s,
        drive_before_stop_s=spec.drive_before_stop_s,
        target_displacement_mm=30.0,
    )
    params = parameters_for(np.asarray(spec.control_design, dtype=float), spec.environment, optimizer_spec)
    mechanism = mechanism_payload(spec.mechanism)
    return params.with_overrides(
        head_mass_kg=mechanism["head_mass_kg"],
        magnet_force_scale=mechanism["magnet_force_scale"],
        magnet_lateral_force_scale=mechanism["magnet_lateral_force_scale"],
    )


def compact_metrics(combined: dict[str, Any]) -> dict[str, Any]:
    keys = [
        "finite",
        "backend",
        "head_retained",
        "startup_retained",
        "detached_before_operation_start",
        "first_detach_time_s",
        "time_after_operation_at_first_detach_s",
        "detached_before_stop_command",
        "stop_performance_evaluable",
        "operation_max_tilt_deg",
        "operation_max_head_lateral_mm",
        "operation_dx_mm",
        "operation_dy_mm",
        "operation_max_speed_m_s",
        "displacement_at_stop_command_mm",
        "path_after_stop_while_attached_mm",
        "speed_at_stop_command_m_s",
        "final_speed_while_attached_m_s",
        "final_mean_speed_m_s",
        "max_head_lateral_mm",
        "max_magnet_force_n",
        "min_magnet_force_n",
        "stop_time_used_for_metrics_s",
        "arrival_stop_command_time_s",
        "arrival_estimated_remaining_mm",
        "arrival_estimated_speed_m_s",
        "braking_signal_source",
    ]
    return {key: combined.get(key) for key in keys}


def run_retention_trial(spec: RetentionTrialSpec) -> dict[str, Any]:
    direction_sign = 1.0 if spec.direction == "forward" else -1.0
    params = parameters_for_retention_trial(spec)
    fixed_stop_time_s = spec.startup_time_s + spec.drive_before_stop_s
    velocity = (0.5 * direction_sign, 0.0)
    policy = None
    if spec.braking_mode != "fixed_time":
        design_values = control_payload(spec.control_design)
        policy = DistanceSpeedBrakingController(
            DistanceSpeedBrakingConfig(
                operation_start_time_s=spec.startup_time_s,
                target_displacement_m=0.030,
                direction=direction_sign,
                cruise_speed_m_s=design_values["operation_speed_m_s"],
                braking_acceleration_m_s2=design_values["operation_acceleration_m_s2"],
                signal_source="shell_ground_truth" if spec.braking_mode.endswith("shell_truth") else "encoder_odometry",
                normalized_command_full_scale_speed_m_s=params.controller_max_speed_m_s,
            )
        )
    started = time.perf_counter()
    error = None
    try:
        simulator = Drive3DSimulator(params, use_gpu=spec.use_gpu, seed=spec.seed)
        log, metrics = simulator.run(
            spec.startup_time_s + spec.operation_duration_s,
            velocity_command_xy=(0.0, 0.0) if policy is not None else velocity,
            command_change_time_s=None if policy is not None else fixed_stop_time_s,
            command_after_xy=(0.0, 0.0),
            velocity_command_policy=policy,
        )
        arrays = log.arrays()
        stop_time_s = fixed_stop_time_s if policy is None else metrics.get("arrival_stop_command_time_s")
        combined: dict[str, Any] = dict(metrics)
        combined.update(operational_metrics(arrays, spec.startup_time_s, stop_time_s))
        combined["stop_time_used_for_metrics_s"] = stop_time_s
    except Exception as exc:
        combined = {
            "finite": False,
            "head_retained": False,
            "startup_retained": False,
            "first_detach_time_s": None,
            "operation_max_head_lateral_mm": 999.0,
        }
        error = f"{type(exc).__name__}: {exc}"
    return {
        "design_id": spec.design_id,
        "round_index": spec.round_index,
        "mechanism": mechanism_payload(spec.mechanism),
        "environment": asdict(spec.environment),
        "direction": spec.direction,
        "seed": spec.seed,
        "surface": spec.surface,
        "braking_mode": spec.braking_mode,
        "metrics": compact_metrics(combined),
        "wall_time_s": time.perf_counter() - started,
        "error": error,
    }


def trial_specs_for_mechanism(
    design_id: int,
    round_index: int,
    mechanism: np.ndarray,
    control_design: np.ndarray,
    args: argparse.Namespace,
    *,
    environments: tuple[EnvironmentSpec, ...],
    seed_offset: int,
    surface: str,
    use_gpu: bool,
) -> list[RetentionTrialSpec]:
    return [
        RetentionTrialSpec(
            design_id=design_id,
            round_index=round_index,
            mechanism=tuple(float(value) for value in mechanism),
            control_design=tuple(float(value) for value in control_design),
            environment=environment,
            direction=direction,
            seed=seed_offset + (1 if direction == "forward" else 2),
            surface=surface,
            use_gpu=use_gpu,
            startup_time_s=args.startup_time_s,
            operation_duration_s=args.operation_duration_s,
            drive_before_stop_s=args.drive_before_stop_s,
            braking_mode="fixed_time",
        )
        for environment in environments
        for direction in ("forward", "reverse")
    ]


def run_specs_parallel(specs: list[RetentionTrialSpec], jobs: int) -> list[dict[str, Any]]:
    if not specs:
        return []
    build_firmware_bridge()
    if jobs <= 1:
        return [run_retention_trial(spec) for spec in specs]
    with mp.Pool(processes=jobs) as pool:
        return pool.map(run_retention_trial, specs, chunksize=1)


def metric(row: dict[str, Any], key: str, default: float) -> float:
    value = row["metrics"].get(key)
    return default if value is None else float(value)


def summarize_designs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(int(row["design_id"]), []).append(row)
    summaries: list[dict[str, Any]] = []
    for design_id, group in sorted(grouped.items()):
        retained = np.asarray([bool(row["metrics"].get("head_retained")) for row in group], dtype=bool)
        startup = np.asarray([bool(row["metrics"].get("startup_retained")) for row in group], dtype=bool)
        finite = np.asarray([bool(row["metrics"].get("finite")) for row in group], dtype=bool)
        detach_after_operation = []
        for row in group:
            value = row["metrics"].get("time_after_operation_at_first_detach_s")
            if value is not None:
                detach_after_operation.append(float(value))
        by_environment: dict[str, dict[str, float | int | bool]] = {}
        for environment_key in sorted({row["environment"]["key"] for row in group}):
            env_rows = [row for row in group if row["environment"]["key"] == environment_key]
            env_retained = [bool(row["metrics"].get("head_retained")) for row in env_rows]
            env_detaches = [
                float(value)
                for row in env_rows
                if (value := row["metrics"].get("time_after_operation_at_first_detach_s")) is not None
            ]
            by_environment[environment_key] = {
                "trial_count": len(env_rows),
                "retained_count": int(np.count_nonzero(env_retained)),
                "retention_rate": float(np.mean(env_retained)),
                "min_time_after_operation_at_detach_s": None if not env_detaches else float(min(env_detaches)),
            }
        practical_rows = [row for row in group if row["environment"]["key"] != "hard_narrow_contact"]
        practical_retained = [bool(row["metrics"].get("head_retained")) for row in practical_rows]
        detach_penalty = 0.0 if not detach_after_operation else 20.0 / max(min(detach_after_operation), 0.05)
        scalar_score = (
            100.0 * (1.0 - float(np.mean(practical_retained)))
            + 30.0 * (1.0 - float(np.mean(retained)))
            + 20.0 * (1.0 - float(np.mean(startup)))
            + detach_penalty
            + 0.05 * float(np.mean([metric(row, "operation_max_head_lateral_mm", 100.0) for row in group]))
        )
        summaries.append(
            {
                "design_id": design_id,
                "round_index": int(group[0]["round_index"]),
                "mechanism": group[0]["mechanism"],
                "trial_count": len(group),
                "finite_count": int(np.count_nonzero(finite)),
                "startup_retained_count": int(np.count_nonzero(startup)),
                "retained_count": int(np.count_nonzero(retained)),
                "retention_rate": float(np.mean(retained)),
                "practical_retention_rate": float(np.mean(practical_retained)),
                "practical_retained_count": int(np.count_nonzero(practical_retained)),
                "practical_trial_count": len(practical_rows),
                "all_practical_retained": bool(np.all(practical_retained)),
                "all_retained": bool(np.all(retained)),
                "min_time_after_operation_at_detach_s": None
                if not detach_after_operation
                else float(min(detach_after_operation)),
                "mean_max_head_lateral_mm": float(
                    np.mean([metric(row, "operation_max_head_lateral_mm", 100.0) for row in group])
                ),
                "worst_max_head_lateral_mm": float(
                    np.max([metric(row, "operation_max_head_lateral_mm", 100.0) for row in group])
                ),
                "scalar_score": float(scalar_score),
                "by_environment": by_environment,
            }
        )
    return sorted(summaries, key=lambda row: row["scalar_score"])


def initial_mechanisms(args: argparse.Namespace) -> list[np.ndarray]:
    rng = np.random.default_rng(args.random_seed)
    mechanisms = [BASELINE_MECHANISM.copy()]
    corners = [
        [0.025, 0.5, 0.4],
        [0.025, 2.5, 2.5],
        [0.100, 0.5, 0.4],
        [0.100, 2.5, 2.5],
        [0.058, 0.5, 2.5],
        [0.058, 2.5, 0.4],
    ]
    mechanisms.extend(np.asarray(row, dtype=float) for row in corners)
    span = MECHANISM_BOUNDS[:, 1] - MECHANISM_BOUNDS[:, 0]
    while len(mechanisms) < args.initial_candidates:
        mechanisms.append(MECHANISM_BOUNDS[:, 0] + span * rng.random(len(MECHANISM_NAMES)))
    return mechanisms[: args.initial_candidates]


def acquisition_order(retention_probability: np.ndarray, predicted_score: np.ndarray) -> np.ndarray:
    uncertainty = 1.0 - 2.0 * np.abs(retention_probability - 0.5)
    acquisition = uncertainty - 0.004 * predicted_score
    return np.argsort(-acquisition)


def choose_active_batch(summaries: list[dict[str, Any]], evaluated: list[np.ndarray], args: argparse.Namespace) -> list[np.ndarray]:
    from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor

    x_rows = []
    retention_rows = []
    score_rows = []
    for summary in summaries:
        x_rows.append([summary["mechanism"][name] for name in MECHANISM_NAMES])
        retention_rows.append(1.0 if summary["all_practical_retained"] else 0.0)
        score_rows.append(summary["scalar_score"])
    x = np.asarray(x_rows)
    retention_y = np.asarray(retention_rows)
    score_y = np.asarray(score_rows)
    rng = np.random.default_rng(args.random_seed + 991)
    pool_unit = rng.random((args.surrogate_pool_size, len(MECHANISM_NAMES)))
    pool = denormalize_mechanism(pool_unit)
    if len(np.unique(retention_y)) > 1:
        classifier = RandomForestClassifier(n_estimators=240, min_samples_leaf=1, random_state=args.random_seed, n_jobs=1)
        classifier.fit(x, retention_y)
        retention_probability = classifier.predict_proba(pool)[:, list(classifier.classes_).index(1.0)]
    else:
        retention_probability = np.full(len(pool), float(retention_y[0]))
    regressor = RandomForestRegressor(n_estimators=240, min_samples_leaf=1, random_state=args.random_seed + 1, n_jobs=1)
    regressor.fit(x, score_y)
    predicted_score = regressor.predict(pool)
    order = acquisition_order(retention_probability, predicted_score)
    evaluated_units = [
        (np.asarray(row, dtype=float) - MECHANISM_BOUNDS[:, 0]) / (MECHANISM_BOUNDS[:, 1] - MECHANISM_BOUNDS[:, 0])
        for row in evaluated
    ]
    chosen: list[np.ndarray] = []
    chosen_units: list[np.ndarray] = []
    for index in order:
        unit = pool_unit[index]
        references = chosen_units + evaluated_units
        if references and min(float(np.linalg.norm(unit - reference)) for reference in references) < 0.12:
            continue
        chosen.append(pool[index])
        chosen_units.append(unit)
        if len(chosen) >= args.active_batch_size:
            break
    return chosen


def fit_surrogate(summaries: list[dict[str, Any]], random_seed: int) -> dict[str, Any]:
    from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
    from sklearn.inspection import permutation_importance

    x = np.asarray([[summary["mechanism"][name] for name in MECHANISM_NAMES] for summary in summaries], dtype=float)
    y_retained = np.asarray([bool(summary["all_practical_retained"]) for summary in summaries], dtype=bool)
    y_rate = np.asarray([summary["practical_retention_rate"] for summary in summaries], dtype=float)
    y_score = np.asarray([summary["scalar_score"] for summary in summaries], dtype=float)
    result: dict[str, Any] = {"feature_names": MECHANISM_NAMES}
    if len(np.unique(y_retained)) > 1:
        classifier = RandomForestClassifier(n_estimators=400, min_samples_leaf=1, random_state=random_seed, n_jobs=1)
        classifier.fit(x, y_retained)
        result["classifier_feature_importance"] = {
            name: float(value) for name, value in zip(MECHANISM_NAMES, classifier.feature_importances_, strict=True)
        }
        try:
            perm = permutation_importance(classifier, x, y_retained, n_repeats=20, random_state=random_seed, scoring="accuracy")
            result["classifier_permutation_importance"] = {
                name: float(value) for name, value in zip(MECHANISM_NAMES, perm.importances_mean, strict=True)
            }
        except Exception:
            pass
        result["classifier_training_accuracy"] = float(classifier.score(x, y_retained))
    rate_model = RandomForestRegressor(n_estimators=400, min_samples_leaf=1, random_state=random_seed + 2, n_jobs=1)
    rate_model.fit(x, y_rate)
    score_model = RandomForestRegressor(n_estimators=400, min_samples_leaf=1, random_state=random_seed + 3, n_jobs=1)
    score_model.fit(x, y_score)
    result["rate_feature_importance"] = {
        name: float(value) for name, value in zip(MECHANISM_NAMES, rate_model.feature_importances_, strict=True)
    }
    result["score_feature_importance"] = {
        name: float(value) for name, value in zip(MECHANISM_NAMES, score_model.feature_importances_, strict=True)
    }
    result["rate_training_r2"] = float(rate_model.score(x, y_rate))
    result["score_training_r2"] = float(score_model.score(x, y_score))
    return result


def boundary_table(summaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for mass in sorted({round(summary["mechanism"]["head_mass_kg"], 6) for summary in summaries}):
        mass_rows = [summary for summary in summaries if round(summary["mechanism"]["head_mass_kg"], 6) == mass]
        passing = [summary for summary in mass_rows if summary["all_practical_retained"]]
        if passing:
            best = min(
                passing,
                key=lambda row: (
                    row["mechanism"]["magnet_lateral_force_scale"],
                    row["mechanism"]["magnet_force_scale"],
                    row["scalar_score"],
                ),
            )
            rows.append(
                {
                    "head_mass_kg": mass,
                    "min_observed_lateral_scale_for_all_practical_retention": best["mechanism"][
                        "magnet_lateral_force_scale"
                    ],
                    "normal_scale_at_that_point": best["mechanism"]["magnet_force_scale"],
                    "retention_rate": best["retention_rate"],
                    "practical_retention_rate": best["practical_retention_rate"],
                }
            )
    return rows


def write_report(payload: dict[str, Any], path: Path) -> None:
    summaries = payload["design_summaries"]
    best = summaries[0] if summaries else None
    lines = [
        "# Fixed-50 mm head-mass and magnetic-retention screen",
        "",
        "CPU-bead screening only. Hard narrow contact is a stress/artifact-sensitive case; practical retention aggregates nominal and high-rolling cases. This file is machine-generated as a compact run summary.",
        "",
        "| rank | head mass [g] | normal scale | lateral scale | practical retained | all retained | min detach after op [s] | worst lateral [mm] | score |",
        "|---:|---:|---:|---:|---|---|---:|---:|---:|",
    ]
    for rank, row in enumerate(summaries[:20], start=1):
        mech = row["mechanism"]
        detach = row["min_time_after_operation_at_detach_s"]
        lines.append(
            "| {rank} | {mass:.1f} | {normal:.2f} | {lateral:.2f} | {practical} | {allret} | {detach} | {worst:.1f} | {score:.1f} |".format(
                rank=rank,
                mass=1000.0 * mech["head_mass_kg"],
                normal=mech["magnet_force_scale"],
                lateral=mech["magnet_lateral_force_scale"],
                practical=f"{row['practical_retained_count']}/{row['practical_trial_count']}",
                allret=f"{row['retained_count']}/{row['trial_count']}",
                detach="none" if detach is None else f"{detach:.2f}",
                worst=row["worst_max_head_lateral_mm"],
                score=row["scalar_score"],
            )
        )
    if best is not None:
        lines.extend(
            [
                "",
                "Best scalar row: "
                + json.dumps({"mechanism": best["mechanism"], "scalar_score": best["scalar_score"]}, ensure_ascii=False),
            ]
        )
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--initial-candidates", type=int, default=48)
    parser.add_argument("--active-rounds", type=int, default=1)
    parser.add_argument("--active-batch-size", type=int, default=16)
    parser.add_argument("--surrogate-pool-size", type=int, default=4096)
    parser.add_argument("--random-seed", type=int, default=20261220)
    parser.add_argument("--seed-offset", type=int, default=0)
    parser.add_argument("--startup-time-s", type=float, default=10.0)
    parser.add_argument("--operation-duration-s", type=float, default=8.5)
    parser.add_argument("--drive-before-stop-s", type=float, default=3.5)
    parser.add_argument("--candidates-json", type=Path, default=ROOT / "docs/two-wheel-ml-screen-2026-12-19.json")
    args = parser.parse_args()

    control = candidate19_control_only_design(args.candidates_json)
    control_design = np.asarray([control[name] for name in DESIGN_NAMES], dtype=float)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    evaluated: list[np.ndarray] = []
    next_design_id = 0

    round_mechanisms = initial_mechanisms(args)
    total_rounds = args.active_rounds + 1
    for round_index in range(total_rounds):
        specs: list[RetentionTrialSpec] = []
        for mechanism in round_mechanisms:
            design_id = next_design_id
            next_design_id += 1
            evaluated.append(np.asarray(mechanism, dtype=float))
            specs.extend(
                trial_specs_for_mechanism(
                    design_id,
                    round_index,
                    np.asarray(mechanism, dtype=float),
                    control_design,
                    args,
                    environments=SCREEN_ENVIRONMENTS,
                    seed_offset=args.seed_offset,
                    surface="beads",
                    use_gpu=False,
                )
            )
        round_rows = run_specs_parallel(specs, args.jobs)
        rows.extend(round_rows)
        summaries = summarize_designs(rows)
        print(f"round {round_index}: {len(round_rows)} trials, {len(rows)} total", flush=True)
        if round_index < args.active_rounds:
            round_mechanisms = choose_active_batch(summaries, evaluated, args)
            print(f"round {round_index + 1}: selected {len(round_mechanisms)} active candidates", flush=True)

    summaries = summarize_designs(rows)
    payload: dict[str, Any] = {
        "purpose": "Find fixed-50 mm head-mass and magnetic normal/lateral force combinations that retain the head under the frozen candidate-19 control-only load case",
        "mechanism_names": MECHANISM_NAMES,
        "mechanism_bounds": MECHANISM_BOUNDS.tolist(),
        "baseline_mechanism": mechanism_payload(BASELINE_MECHANISM),
        "candidate19_control_only_design": control,
        "environments": [asdict(row) for row in SCREEN_ENVIRONMENTS],
        "protocol": {
            "surface": "beads",
            "backend": "mujoco-cpu",
            "braking_mode": "fixed_time",
            "seed_offset": args.seed_offset,
            "startup_time_s": args.startup_time_s,
            "operation_duration_s": args.operation_duration_s,
            "drive_before_stop_s": args.drive_before_stop_s,
            "initial_candidates": args.initial_candidates,
            "active_rounds": args.active_rounds,
            "active_batch_size": args.active_batch_size,
            "surrogate_pool_size": args.surrogate_pool_size,
            "random_seed": args.random_seed,
        },
        "wall_time_s": time.perf_counter() - started,
        "design_summaries": summaries,
        "observed_boundary_rows": boundary_table(summaries),
        "surrogate": fit_surrogate(summaries, args.random_seed),
        "trials": rows,
    }
    (args.output_dir / "head_retention_limit_screen.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    )
    write_report(payload, args.output_dir / "head_retention_limit_screen.md")
    print(
        json.dumps(
            {
                "output_dir": str(args.output_dir),
                "trial_count": len(rows),
                "design_count": len(summaries),
                "wall_time_s": payload["wall_time_s"],
                "best": summaries[0] if summaries else None,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0 if all(bool(row["metrics"].get("finite")) for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
