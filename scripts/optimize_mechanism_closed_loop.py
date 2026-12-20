#!/usr/bin/env python3
"""Search fixed-width two-wheel mechanism parameters under PR67 distance-speed braking."""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("XLA_PYTHON_CLIENT_MEM_FRACTION", "0.24")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.compare_closed_loop_braking import (  # noqa: E402
    ClosedLoopTrialSpec,
    candidate19_control_only_design,
    run_closed_loop_trial,
)
from scripts.optimize_two_wheel_configuration import (  # noqa: E402
    BASELINE_DESIGN,
    DESIGN_NAMES,
    HOLDOUT_ENVIRONMENTS,
    TRAIN_ENVIRONMENTS,
)
from simulation.drive3d.firmware import build_firmware_bridge  # noqa: E402

MECHANISM_NAMES = ["tire_radial_compression_m", "cap_interface_friction"]
MECHANISM_BOUNDS = np.array([[0.0, 0.0005], [0.02, 0.50]], dtype=float)
CURRENT_MECHANISM = np.array([0.0, 0.5], dtype=float)
DEFAULT_CANDIDATES_JSON = ROOT / "docs/two-wheel-ml-screen-2026-12-19.json"


@dataclass(frozen=True)
class MechanismTrialSpec:
    design_id: int
    round_index: int
    label: str
    closed_spec: ClosedLoopTrialSpec


def fixed_control_values(candidates_json: Path) -> dict[str, float]:
    return candidate19_control_only_design(candidates_json)


def control_values_equal(left: dict[str, float], right: dict[str, float]) -> bool:
    return left.keys() == right.keys() and all(np.isclose(float(left[key]), float(right[key])) for key in left)


def fixed_control_for_run(candidates_json: Path | None, screen_payload: dict[str, Any] | None = None) -> dict[str, float]:
    if screen_payload is not None and candidates_json is None:
        return dict(screen_payload["fixed_control"])
    control = fixed_control_values(candidates_json or DEFAULT_CANDIDATES_JSON)
    if screen_payload is not None and not control_values_equal(control, screen_payload["fixed_control"]):
        raise ValueError("candidates-json control values do not match the saved screen")
    return control


def validation_artifact_name(surface: str, seed_offset: int, braking_mode: str) -> str:
    suffix = "" if braking_mode == "distance_speed" else "_shell_truth"
    return f"mechanism_closed_loop_holdout_{surface}_seed{seed_offset}{suffix}.json"


def candidate19_original_design(candidates_json: Path) -> dict[str, float]:
    payload = json.loads(candidates_json.read_text())
    summary = next((row for row in payload.get("design_summaries", []) if row["design_id"] == 19), None)
    if summary is None:
        raise ValueError(f"{candidates_json} has no design_id 19")
    return summary["design"]


def full_design(mechanism: np.ndarray, control: dict[str, float]) -> dict[str, float]:
    values = dict(control)
    values["contact_half_track_m"] = float(BASELINE_DESIGN[5])
    values["tire_radial_compression_m"] = float(mechanism[0])
    values["cap_interface_friction"] = float(mechanism[1])
    return values


def mechanism_tuple(design: dict[str, float]) -> tuple[float, float]:
    return (float(design["tire_radial_compression_m"]), float(design["cap_interface_friction"]))


def denormalize_mechanism(unit: np.ndarray) -> np.ndarray:
    span = MECHANISM_BOUNDS[:, 1] - MECHANISM_BOUNDS[:, 0]
    return MECHANISM_BOUNDS[:, 0] + np.asarray(unit, dtype=float) * span


def normalized_mechanism(design: np.ndarray) -> np.ndarray:
    span = MECHANISM_BOUNDS[:, 1] - MECHANISM_BOUNDS[:, 0]
    return (np.asarray(design, dtype=float) - MECHANISM_BOUNDS[:, 0]) / span


def _metric_float(metrics: dict[str, Any], key: str, default: float) -> float:
    value = metrics.get(key)
    return default if value is None else float(value)


def mechanism_score(row: dict[str, Any], simulation_end_time_s: float) -> dict[str, float | bool]:
    metrics = row["metrics"]
    finite = bool(metrics.get("finite", False))
    startup_retained = bool(metrics.get("startup_retained", False))
    head_retained = bool(metrics.get("head_retained", False))
    final_error = _metric_float(metrics, "ground_truth_final_target_error_mm", 100.0)
    raw_final_error = final_error
    if not head_retained:
        final_error = max(final_error, 30.0)
    end_drift = _metric_float(metrics, "final_net_speed_mm_s", 20.0)
    max_tilt = _metric_float(metrics, "operation_max_tilt_deg", 90.0)
    max_head_lateral = _metric_float(metrics, "operation_max_head_lateral_mm", 100.0)
    arrival_time = metrics.get("arrival_stop_command_time_s")
    arrival_commanded = bool(row.get("arrival_commanded")) and arrival_time is not None

    score = 2.0 * final_error + 8.0 * end_drift + 0.2 * max_head_lateral + 0.1 * max_tilt
    if not finite:
        score += 1000.0
    if not startup_retained:
        score += 150.0
    if not head_retained:
        score += 150.0
        detach_time = metrics.get("first_detach_time_s")
        if detach_time is not None:
            score += 5.0 * max(0.0, simulation_end_time_s - float(detach_time))
    if not arrival_commanded:
        score += 40.0

    clean_zero_stop = bool(
        finite and startup_retained and head_retained and arrival_commanded and final_error <= 5.0 and end_drift <= 1.0
    )
    accurate_positioning = bool(finite and startup_retained and head_retained and final_error <= 5.0 and end_drift <= 1.0)
    return {
        "score": float(score),
        "clean_zero_stop": clean_zero_stop,
        "accurate_positioning": accurate_positioning,
        "final_target_error_mm": float(raw_final_error),
        "scored_final_target_error_mm": float(final_error),
        "end_drift_mm_s": float(end_drift),
        "arrival_commanded": arrival_commanded,
    }


def make_closed_spec(
    args: argparse.Namespace,
    design: dict[str, float],
    environment,
    direction: str,
    *,
    surface: str,
    use_gpu: bool,
    seed: int,
) -> ClosedLoopTrialSpec:
    return ClosedLoopTrialSpec(
        braking_mode=args.braking_mode,
        environment=environment,
        direction=direction,
        seed=seed,
        surface=surface,
        use_gpu=use_gpu,
        startup_time_s=args.startup_time_s,
        operation_duration_s=args.operation_duration_s,
        drive_before_stop_s=args.drive_before_stop_s,
        target_displacement_mm=args.target_displacement_mm,
        save_artifacts=False,
        output_dir=args.output_dir,
        design=tuple(float(design[name]) for name in DESIGN_NAMES),
    )


def run_mechanism_trial(spec: MechanismTrialSpec) -> dict[str, Any]:
    row = run_closed_loop_trial(spec.closed_spec)
    row["design_id"] = spec.design_id
    row["round_index"] = spec.round_index
    row["label"] = spec.label
    row["mechanism_score_terms"] = mechanism_score(
        row, spec.closed_spec.startup_time_s + spec.closed_spec.operation_duration_s
    )
    row["mechanism_score"] = row["mechanism_score_terms"]["score"]
    return row


def run_parallel(specs: list[MechanismTrialSpec], jobs: int) -> list[dict[str, Any]]:
    if not specs:
        return []
    build_firmware_bridge()
    if jobs <= 1:
        return [run_mechanism_trial(spec) for spec in specs]
    with mp.Pool(processes=jobs) as pool:
        return pool.map(run_mechanism_trial, specs, chunksize=1)


def summarize_designs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(int(row["design_id"]), []).append(row)
    summaries = []
    for design_id, group in sorted(grouped.items()):
        scores = np.asarray([row["mechanism_score"] for row in group], dtype=float)
        terms = [row["mechanism_score_terms"] for row in group]
        metrics = [row["metrics"] for row in group]
        summaries.append(
            {
                "design_id": design_id,
                "round_index": int(group[0]["round_index"]),
                "label": group[0]["label"],
                "design": group[0]["design"],
                "mechanism": {
                    "tire_radial_compression_m": group[0]["design"]["tire_radial_compression_m"],
                    "cap_interface_friction": group[0]["design"]["cap_interface_friction"],
                },
                "trial_count": len(group),
                "mean_score": float(np.mean(scores)),
                "worst_score": float(np.max(scores)),
                "std_score": float(np.std(scores)),
                "head_retained_count": int(np.count_nonzero([row.get("head_retained") for row in metrics])),
                "arrival_commanded_count": int(np.count_nonzero([row["arrival_commanded"] for row in terms])),
                "clean_zero_stop_count": int(np.count_nonzero([row["clean_zero_stop"] for row in terms])),
                "accurate_positioning_count": int(np.count_nonzero([row["accurate_positioning"] for row in terms])),
                "mean_final_target_error_mm": float(np.mean([row["final_target_error_mm"] for row in terms])),
                "mean_end_drift_mm_s": float(np.mean([row["end_drift_mm_s"] for row in terms])),
            }
        )
    return sorted(summaries, key=lambda row: (row["mean_score"], -row["head_retained_count"]))


def choose_batch(model, rng: np.random.Generator, evaluated: list[np.ndarray], *, batch_size: int, pool_size: int) -> list[np.ndarray]:
    unit_pool = rng.random((pool_size, len(MECHANISM_NAMES)))
    candidates = denormalize_mechanism(unit_pool)
    tree_predictions = np.stack([tree.predict(candidates) for tree in model.estimators_], axis=0)
    means = np.mean(tree_predictions, axis=0)
    stds = np.std(tree_predictions, axis=0)
    acquisition = means - 0.35 * stds
    order = np.argsort(acquisition)
    evaluated_units = [normalized_mechanism(design) for design in evaluated]
    chosen: list[np.ndarray] = []
    chosen_units: list[np.ndarray] = []
    for index in order:
        unit = unit_pool[index]
        references = chosen_units + evaluated_units
        if references and min(float(np.linalg.norm(unit - reference)) for reference in references) < 0.08:
            continue
        chosen.append(candidates[index])
        chosen_units.append(unit)
        if len(chosen) >= batch_size:
            break
    for index in order:
        if len(chosen) >= batch_size:
            break
        if not any(np.allclose(candidates[index], row) for row in chosen):
            chosen.append(candidates[index])
    return chosen[:batch_size]


def trial_specs_for(
    args: argparse.Namespace,
    design_id: int,
    round_index: int,
    label: str,
    design: dict[str, float],
    environments,
    *,
    surface: str,
    use_gpu: bool,
    seed_offset: int,
) -> list[MechanismTrialSpec]:
    return [
        MechanismTrialSpec(
            design_id=design_id,
            round_index=round_index,
            label=label,
            closed_spec=make_closed_spec(
                args,
                design,
                environment,
                direction,
                surface=surface,
                use_gpu=use_gpu,
                seed=seed_offset + (1 if direction == "forward" else 2),
            ),
        )
        for environment in environments
        for direction in ("forward", "reverse")
    ]


def screen(args: argparse.Namespace, control: dict[str, float], candidates_json: Path) -> dict[str, Any]:
    from sklearn.ensemble import RandomForestRegressor

    rng = np.random.default_rng(args.random_seed)
    candidate19_full = candidate19_original_design(candidates_json)
    candidate19_mechanism = np.asarray(mechanism_tuple(candidate19_full), dtype=float)
    seed_mechanisms = [
        CURRENT_MECHANISM.copy(),
        candidate19_mechanism,
        np.array([0.0, 0.02]),
        np.array([0.0005, 0.5]),
        np.array([0.0005, 0.02]),
        np.array([0.0, 0.25]),
    ]
    seed_labels = [
        "current_mechanism",
        "candidate19_mechanism",
        "no_preload_low_friction",
        "max_preload_high_friction",
        "max_preload_low_friction",
        "no_preload_mid_friction",
    ]
    random_count = max(0, args.initial_candidates - len(seed_mechanisms))
    random_mechanisms = [denormalize_mechanism(rng.random(len(MECHANISM_NAMES))) for _ in range(random_count)]
    initial = seed_mechanisms + random_mechanisms
    initial_labels = seed_labels + [f"random_{index}" for index in range(random_count)]

    all_rows: list[dict[str, Any]] = []
    evaluated: list[np.ndarray] = []
    next_design_id = 0
    started = time.perf_counter()
    for round_index in range(args.rounds + 1):
        if round_index == 0:
            round_designs = initial
            round_labels = initial_labels
        else:
            train_rows = [row for row in all_rows if row["round_index"] < round_index]
            summaries = summarize_designs(train_rows)
            x_rows = []
            y_rows = []
            for summary in summaries:
                mech = summary["mechanism"]
                x_rows.append([mech[name] for name in MECHANISM_NAMES])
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
            )
            round_labels = [f"surrogate_round_{round_index}_{index}" for index in range(len(round_designs))]

        specs: list[MechanismTrialSpec] = []
        for design_index, mechanism in enumerate(round_designs):
            mechanism = np.asarray(mechanism, dtype=float)
            design = full_design(mechanism, control)
            specs.extend(
                trial_specs_for(
                    args,
                    next_design_id,
                    round_index,
                    round_labels[design_index],
                    design,
                    TRAIN_ENVIRONMENTS,
                    surface="beads",
                    use_gpu=False,
                    seed_offset=args.seed_offset,
                )
            )
            evaluated.append(mechanism)
            next_design_id += 1
        rows = run_parallel(specs, args.jobs)
        all_rows.extend(rows)
        print(
            json.dumps(
                {
                    "round": round_index,
                    "completed_trials": len(all_rows),
                    "best_mean_score": min(row["mean_score"] for row in summarize_designs(all_rows)),
                }
            ),
            flush=True,
        )

    payload = {
        "purpose": "ML screen of remaining fixed-50 mm mechanism parameters under the PR67 distance-speed braking law",
        "fixed_control": control,
        "fixed_contact_half_track_m": float(BASELINE_DESIGN[5]),
        "mechanism_bounds": {name: MECHANISM_BOUNDS[index].tolist() for index, name in enumerate(MECHANISM_NAMES)},
        "protocol": {
            "surface": "beads",
            "backend": "mujoco-cpu",
            "braking_mode": args.braking_mode,
            "startup_time_s": args.startup_time_s,
            "operation_duration_s": args.operation_duration_s,
            "target_displacement_mm": args.target_displacement_mm,
            "seed_offset": args.seed_offset,
            "initial_candidates": args.initial_candidates,
            "rounds": args.rounds,
            "batch_size": args.batch_size,
        },
        "design_summaries": summarize_designs(all_rows),
        "trials": all_rows,
        "wall_time_s": time.perf_counter() - started,
    }
    return payload


def validation_designs(
    screen_payload: dict[str, Any], control: dict[str, float], candidate_design_id: int | None
) -> list[tuple[str, dict[str, float], int]]:
    summaries = screen_payload["design_summaries"]
    by_label = {row["label"]: row for row in summaries}
    selected: list[tuple[str, dict[str, float], int]] = []
    for label in ("current_mechanism", "candidate19_mechanism"):
        if label in by_label:
            row = by_label[label]
            selected.append((label, row["design"], int(row["design_id"])))
    if candidate_design_id is None:
        best = summaries[0]
    else:
        best = next((row for row in summaries if row["design_id"] == candidate_design_id), None)
        if best is None:
            raise ValueError(f"screen has no design_id {candidate_design_id}")
    best_design = best["design"]
    if all(mechanism_tuple(best_design) != mechanism_tuple(design) for _label, design, _design_id in selected):
        selected.append(("best_train", best_design, int(best["design_id"])))
    return [(label, full_design(np.asarray(mechanism_tuple(design)), control), design_id) for label, design, design_id in selected]


def validate(args: argparse.Namespace, control: dict[str, float], screen_payload: dict[str, Any]) -> dict[str, Any]:
    selected = validation_designs(screen_payload, control, args.candidate_design_id)
    if args.validation_labels is not None:
        wanted = set(args.validation_labels)
        missing = sorted(wanted - {label for label, _design, _design_id in selected})
        if missing:
            raise ValueError(f"validation labels not selected: {missing}")
        selected = [(label, design, design_id) for label, design, design_id in selected if label in wanted]
    payload: dict[str, Any] = {"selected_configurations": {label: design for label, design, _design_id in selected}}
    for validation_kind, environments, surface, use_gpu in (
        ("holdout_beads", HOLDOUT_ENVIRONMENTS, "beads", False),
        ("holdout_smooth", HOLDOUT_ENVIRONMENTS, "smooth", True),
    ):
        if validation_kind == "holdout_beads" and not args.validate:
            continue
        if validation_kind == "holdout_smooth" and not args.smooth_validation:
            continue
        specs: list[MechanismTrialSpec] = []
        for label, design, design_id in selected:
            specs.extend(
                trial_specs_for(
                    args,
                    design_id,
                    99,
                    label,
                    design,
                    environments,
                    surface=surface,
                    use_gpu=use_gpu,
                    seed_offset=args.validation_seed_offset,
                )
            )
        rows = run_parallel(specs, args.validation_jobs)
        for spec, row in zip(specs, rows, strict=True):
            row["configuration"] = spec.label
        comparison: dict[str, Any] = {}
        for label, _design, _design_id in selected:
            group = [row for row in rows if row["configuration"] == label]
            comparison[label] = {
                "trial_count": len(group),
                "head_retained_count": int(np.count_nonzero([row["metrics"].get("head_retained") for row in group])),
                "arrival_commanded_count": int(np.count_nonzero([row["mechanism_score_terms"]["arrival_commanded"] for row in group])),
                "clean_zero_stop_count": int(np.count_nonzero([row["mechanism_score_terms"]["clean_zero_stop"] for row in group])),
                "accurate_positioning_count": int(
                    np.count_nonzero([row["mechanism_score_terms"]["accurate_positioning"] for row in group])
                ),
                "mean_score": float(np.mean([row["mechanism_score"] for row in group])),
                "mean_final_target_error_mm": float(
                    np.mean([row["mechanism_score_terms"]["final_target_error_mm"] for row in group])
                ),
                "mean_end_drift_mm_s": float(np.mean([row["mechanism_score_terms"]["end_drift_mm_s"] for row in group])),
            }
        payload[validation_kind] = {
            "surface": surface,
            "seed_offset": args.validation_seed_offset,
            "comparison": comparison,
            "trials": rows,
        }
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--candidates-json", type=Path, default=None)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--validation-jobs", type=int, default=2)
    parser.add_argument("--initial-candidates", type=int, default=12)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--surrogate-pool-size", type=int, default=1024)
    parser.add_argument("--random-seed", type=int, default=20261220)
    parser.add_argument("--seed-offset", type=int, default=300)
    parser.add_argument("--validation-seed-offset", type=int, default=200)
    parser.add_argument("--startup-time-s", type=float, default=10.0)
    parser.add_argument("--operation-duration-s", type=float, default=8.5)
    parser.add_argument("--drive-before-stop-s", type=float, default=3.5)
    parser.add_argument("--target-displacement-mm", type=float, default=30.0)
    parser.add_argument("--skip-screen", action="store_true")
    parser.add_argument("--validate", action="store_true")
    parser.add_argument("--smooth-validation", action="store_true")
    parser.add_argument("--candidate-design-id", type=int, default=None)
    parser.add_argument("--validation-labels", nargs="+", default=None)
    parser.add_argument("--braking-mode", choices=["distance_speed", "distance_speed_shell_truth"], default="distance_speed")
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    screen_path = args.output_dir / "mechanism_closed_loop_screen.json"
    payload: dict[str, Any] = {}
    if args.skip_screen:
        payload["screen"] = json.loads(screen_path.read_text())
        control = fixed_control_for_run(args.candidates_json, payload["screen"])
    else:
        control = fixed_control_for_run(args.candidates_json)
        candidates_json = args.candidates_json or DEFAULT_CANDIDATES_JSON
        payload["screen"] = screen(args, control, candidates_json)
        screen_path.write_text(json.dumps(payload["screen"], indent=2, ensure_ascii=False) + "\n")
    if args.validate or args.smooth_validation:
        payload["validation"] = validate(args, control, payload["screen"])
        if args.validate:
            bead_payload = dict(payload["validation"])
            bead_payload.pop("holdout_smooth", None)
            artifact_name = validation_artifact_name("beads", args.validation_seed_offset, args.braking_mode)
            (args.output_dir / artifact_name).write_text(json.dumps(bead_payload, indent=2, ensure_ascii=False) + "\n")
        if args.smooth_validation:
            smooth_payload = dict(payload["validation"])
            smooth_payload.pop("holdout_beads", None)
            artifact_name = validation_artifact_name("smooth", args.validation_seed_offset, args.braking_mode)
            (args.output_dir / artifact_name).write_text(json.dumps(smooth_payload, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"output_dir": str(args.output_dir), "keys": sorted(payload)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
