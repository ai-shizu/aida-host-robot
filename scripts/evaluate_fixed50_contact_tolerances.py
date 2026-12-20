#!/usr/bin/env python3
"""Monte-Carlo contact-tolerance evaluation for the fixed-50 mm two-wheel mechanism."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("XLA_PYTHON_CLIENT_MEM_FRACTION", "0.18")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.optimize_two_wheel_configuration import (  # noqa: E402
    EnvironmentSpec,
    TrialSpec,
    run_trial,
    run_trials_parallel,
)
from scripts.probe_diff_drive_contact_geometry import capsule_pitch_onset_deg  # noqa: E402
from simulation.drive3d.config import DEFAULT_PARAMETERS  # noqa: E402

CANDIDATE19_OPERATION_CONTROL = (
    0.02671275674467311,
    0.026027670916074993,
    0.007767201300460384,
    0.05565957520641216,
    0.18820022320830262,
)
FIXED_CONTACT_HALF_TRACK_M = 0.025

TOLERANCE_RANGES = {
    "rolling_friction": (0.0001, 0.01),
    "wheel_friction": (0.5, 1.5),
    "tire_contact_half_width_m": (0.0018, 0.0035),
    "contact_time_constant_s": (0.01, 0.05),
    "tire_compression_m": (0.0, 0.0005),
    "cap_interface_friction": (0.02, 0.50),
}

FEATURE_NAMES = tuple(TOLERANCE_RANGES)


@dataclass(frozen=True)
class ToleranceCase:
    case_index: int
    case_id: str
    family: str
    rolling_friction: float
    wheel_friction: float
    tire_contact_half_width_m: float
    contact_time_constant_s: float
    tire_compression_m: float
    cap_interface_friction: float

    def environment(self) -> EnvironmentSpec:
        return EnvironmentSpec(
            self.case_id,
            self.rolling_friction,
            self.wheel_friction,
            self.tire_contact_half_width_m,
            self.contact_time_constant_s,
        )

    def design(self) -> tuple[float, ...]:
        return (
            *CANDIDATE19_OPERATION_CONTROL,
            FIXED_CONTACT_HALF_TRACK_M,
            self.tire_compression_m,
            self.cap_interface_friction,
        )

    def feature_row(self) -> list[float]:
        return [float(getattr(self, name)) for name in FEATURE_NAMES]


def nominal_case(case_index: int = 0) -> ToleranceCase:
    return ToleranceCase(
        case_index=case_index,
        case_id="nominal_reference",
        family="reference",
        rolling_friction=0.001,
        wheel_friction=1.0,
        tire_contact_half_width_m=0.0035,
        contact_time_constant_s=0.02,
        tire_compression_m=0.0,
        cap_interface_friction=0.5,
    )


def _with(case: ToleranceCase, case_index: int, name: str, value: float, label: str) -> ToleranceCase:
    values = asdict(case)
    values.update(case_index=case_index, case_id=f"oat_{label}", family="one_at_a_time", **{name: value})
    return ToleranceCase(**values)


def one_at_a_time_cases() -> list[ToleranceCase]:
    base = nominal_case()
    levels = {
        "tire_contact_half_width_m": [0.0018, 0.0025],
        "tire_compression_m": [0.0001, 0.0003, 0.0005],
        "wheel_friction": [0.5, 0.8, 1.2, 1.5],
        "cap_interface_friction": [0.02, 0.1, 0.2, 0.35],
        "contact_time_constant_s": [0.01, 0.05],
        "rolling_friction": [0.0001, 0.01],
    }
    cases = [base]
    for name, values in levels.items():
        for value in values:
            label = name.replace("_m", "").replace("_friction", "friction").replace("_s", "")
            cases.append(_with(base, len(cases), name, value, f"{label}_{value:g}"))
    return cases


def latin_hypercube(count: int, rng: np.random.Generator) -> np.ndarray:
    result = np.zeros((count, len(FEATURE_NAMES)))
    for column in range(len(FEATURE_NAMES)):
        permuted = rng.permutation(count)
        result[:, column] = (permuted + rng.random(count)) / count
    return result


def monte_carlo_cases(count: int, seed: int, start_index: int, prefix: str = "") -> list[ToleranceCase]:
    rng = np.random.default_rng(seed)
    unit = latin_hypercube(count, rng)
    cases: list[ToleranceCase] = []
    for row_index, row in enumerate(unit):
        values: dict[str, float] = {}
        for value, name in zip(row, FEATURE_NAMES, strict=True):
            low, high = TOLERANCE_RANGES[name]
            if name in {"rolling_friction", "contact_time_constant_s"}:
                values[name] = float(np.exp(np.log(low) + value * (np.log(high) - np.log(low))))
            else:
                values[name] = float(low + value * (high - low))
        cases.append(
            ToleranceCase(
                case_index=start_index + row_index,
                case_id=f"{prefix}mc{row_index:02d}",
                family="monte_carlo",
                rolling_friction=values["rolling_friction"],
                wheel_friction=values["wheel_friction"],
                tire_contact_half_width_m=values["tire_contact_half_width_m"],
                contact_time_constant_s=values["contact_time_constant_s"],
                tire_compression_m=values["tire_compression_m"],
                cap_interface_friction=values["cap_interface_friction"],
            )
        )
    return cases


def build_cases(random_count: int, random_seed: int, include_oat: bool = True, prefix: str = "") -> list[ToleranceCase]:
    oat = one_at_a_time_cases() if include_oat else []
    return oat + monte_carlo_cases(random_count, random_seed, len(oat), prefix)


def mast_cap_geometry_tolerance_audit(tolerance_m: float = 0.0002) -> dict[str, object]:
    """Analytical first-contact-angle sensitivity for illustrative ±0.2 mm cap geometry variation."""
    params = DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2")
    rows = [
        ("nominal", {}, capsule_pitch_onset_deg(params)),
        ("length +0.2 mm", {"length_delta_m": tolerance_m}, capsule_pitch_onset_deg(params, length_delta_m=tolerance_m)),
        ("length -0.2 mm", {"length_delta_m": -tolerance_m}, capsule_pitch_onset_deg(params, length_delta_m=-tolerance_m)),
        ("width +0.2 mm", {"width_delta_m": tolerance_m}, capsule_pitch_onset_deg(params, width_delta_m=tolerance_m)),
        ("width -0.2 mm", {"width_delta_m": -tolerance_m}, capsule_pitch_onset_deg(params, width_delta_m=-tolerance_m)),
        ("top +0.2 mm outward", {"top_offset_m": tolerance_m}, capsule_pitch_onset_deg(params, top_offset_m=tolerance_m)),
        ("top -0.2 mm inward", {"top_offset_m": -tolerance_m}, capsule_pitch_onset_deg(params, top_offset_m=-tolerance_m)),
        (
            "combined outward/larger",
            {"length_delta_m": tolerance_m, "width_delta_m": tolerance_m, "top_offset_m": tolerance_m},
            capsule_pitch_onset_deg(
                params,
                length_delta_m=tolerance_m,
                width_delta_m=tolerance_m,
                top_offset_m=tolerance_m,
            ),
        ),
        (
            "combined inward/smaller",
            {"length_delta_m": -tolerance_m, "width_delta_m": -tolerance_m, "top_offset_m": -tolerance_m},
            capsule_pitch_onset_deg(
                params,
                length_delta_m=-tolerance_m,
                width_delta_m=-tolerance_m,
                top_offset_m=-tolerance_m,
            ),
        ),
    ]
    return {
        "assumed_tolerance_m": tolerance_m,
        "nominal_pitch_onset_deg": rows[0][2],
        "rows": [
            {"case": label, "overrides": overrides, "pitch_onset_deg": float(value)} for label, overrides, value in rows
        ],
    }


def trial_specs_for_cases(cases: list[ToleranceCase], args: argparse.Namespace) -> list[TrialSpec]:
    if args.operation_duration_s < args.drive_before_stop_s:
        raise ValueError("operation_duration_s must reach drive_before_stop_s so the stop command is issued")
    specs: list[TrialSpec] = []
    for case in cases:
        for replicate in range(args.replicates):
            for direction_index, direction in enumerate(("forward_stop", "reverse_stop")):
                seed = args.seed_offset + case.case_index * 211 + direction_index * 23 + replicate * 97
                specs.append(
                    TrialSpec(
                        design_id=case.case_index,
                        round_index=replicate,
                        design=case.design(),
                        environment=case.environment(),
                        direction=direction,
                        seed=seed,
                        surface=args.surface,
                        use_gpu=args.surface == "smooth",
                        startup_time_s=args.startup_time_s,
                        operation_duration_s=args.operation_duration_s,
                        drive_before_stop_s=args.drive_before_stop_s,
                        target_displacement_mm=args.target_displacement_mm,
                        use_final_position_objective=True,
                        configuration=case.case_id,
                    )
                )
    return specs


def classify_row(row: dict[str, Any]) -> dict[str, Any]:
    metrics = row.get("metrics", {})
    finite = bool(metrics.get("finite", False))
    startup_retained = bool(metrics.get("startup_retained", False))
    detached_before_stop = bool(metrics.get("detached_before_stop_command", True))
    drive_head_retained = bool(finite and startup_retained and not detached_before_stop)
    stop_evaluable = bool(metrics.get("stop_performance_evaluable", False))
    full_head_retained = bool(metrics.get("head_retained", False))
    detach_time = metrics.get("first_detach_time_s")
    return {
        **row,
        "finite": finite,
        "startup_retained": startup_retained,
        "drive_head_retained": drive_head_retained,
        "stop_evaluable": stop_evaluable,
        "full_head_retained": full_head_retained,
        "operationally_viable": bool(drive_head_retained and stop_evaluable),
        "first_detach_time_s": None if detach_time is None else float(detach_time),
    }


def mean_metric(rows: list[dict[str, Any]], key: str) -> float | None:
    values = []
    for row in rows:
        value = row.get("metrics", {}).get(key)
        if value is not None:
            values.append(float(value))
    return None if not values else float(np.mean(values))


def summarize_rows(rows: list[dict[str, Any]], cases: list[ToleranceCase]) -> dict[str, Any]:
    def rate(key: str, group: list[dict[str, Any]] | None = None) -> float:
        source = rows if group is None else group
        return float(np.mean([bool(row[key]) for row in source])) if source else 0.0

    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["configuration"]), []).append(row)
    case_by_id = {case.case_id: case for case in cases}
    case_summaries = []
    for case_id, group in sorted(grouped.items()):
        case = case_by_id[case_id]
        detach_times = [row["first_detach_time_s"] for row in group if row["first_detach_time_s"] is not None]
        drive_retained_group = [row for row in group if row["drive_head_retained"]]
        case_summaries.append(
            {
                "case_id": case_id,
                "family": case.family,
                "parameters": asdict(case),
                "trial_count": len(group),
                "startup_retention_rate": rate("startup_retained", group),
                "drive_head_retention_rate": rate("drive_head_retained", group),
                "stop_evaluable_rate": rate("stop_evaluable", group),
                "operationally_viable_rate": rate("operationally_viable", group),
                "full_head_retention_rate": rate("full_head_retained", group),
                "legacy_strict_success_rate": float(np.mean([bool(row["success"]) for row in group])),
                "earliest_detach_time_s": None if not detach_times else float(min(detach_times)),
                "mean_final_position_error_mm": mean_metric(drive_retained_group, "final_position_error_from_target_mm"),
                "mean_post_stop_path_mm": mean_metric(group, "path_after_stop_while_attached_mm"),
                "mean_operation_max_tilt_deg": mean_metric(group, "operation_max_tilt_deg"),
                "mean_operation_max_head_lateral_mm": mean_metric(group, "operation_max_head_lateral_mm"),
            }
        )

    random_case_ids = {case.case_id for case in cases if case.family == "monte_carlo"}
    random_rows = [row for row in rows if str(row["configuration"]) in random_case_ids]
    importance: dict[str, float] | None = None
    importance_target = "drive_head_retained"
    if len(random_rows) >= 8 and len({bool(row[importance_target]) for row in random_rows}) == 2:
        from sklearn.ensemble import RandomForestClassifier

        x_rows = [case_by_id[str(row["configuration"])].feature_row() for row in random_rows]
        y_rows = [bool(row[importance_target]) for row in random_rows]
        model = RandomForestClassifier(n_estimators=200, min_samples_leaf=2, random_state=20261220, n_jobs=1)
        model.fit(np.asarray(x_rows), np.asarray(y_rows))
        importance = {
            name: float(value) for name, value in zip(FEATURE_NAMES, model.feature_importances_, strict=True)
        }

    return {
        "trial_count": len(rows),
        "startup_retention_rate": rate("startup_retained"),
        "drive_head_retention_rate": rate("drive_head_retained"),
        "stop_evaluable_rate": rate("stop_evaluable"),
        "operationally_viable_rate": rate("operationally_viable"),
        "full_head_retention_rate": rate("full_head_retained"),
        "legacy_strict_success_rate": float(np.mean([bool(row["success"]) for row in rows])) if rows else 0.0,
        "random_forest_drive_head_feature_importance": importance,
        "case_summaries": case_summaries,
    }


def _fmt_percent(value: float | None) -> str:
    return "n/a" if value is None else f"{100.0 * value:.0f}%"


def combined_markdown(payloads: dict[str, dict[str, Any]]) -> str:
    lines = [
        "# Fixed-50 mm contact tolerance simulation",
        "",
        "2026-12-20",
        "",
        "This is a mechanism robustness screen for contact variation. Candidate-19 control settings are fixed inputs; control development and target-stop accuracy are outside scope.",
        "",
        "Primary outcome `drive head retained` means the head stayed attached through the stop command. `Operational` additionally requires enough attached post-stop data for stopping evaluation. These are screening outcomes, not product acceptance criteria.",
        "",
        "| surface/backend | trials | startup retained | drive head retained | operational | fully retained | legacy strict success |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for surface, payload in sorted(payloads.items()):
        summary = payload["summary"]
        lines.append(
            f"| {surface}/{payload['backend']} | {summary['trial_count']} | {_fmt_percent(summary['startup_retention_rate'])} | "
            f"{_fmt_percent(summary['drive_head_retention_rate'])} | {_fmt_percent(summary['operationally_viable_rate'])} | "
            f"{_fmt_percent(summary['full_head_retention_rate'])} | {_fmt_percent(summary['legacy_strict_success_rate'])} |"
        )
    geometry = mast_cap_geometry_tolerance_audit()
    lines.extend(["", "## Mast-cap first-contact geometry audit", "", "Analytical continuous-sphere first pitch contact angles for an illustrative ±0.2 mm cap/assembly tolerance. Positive top offset means the cap top moves outward toward the shell. This geometric audit does not replace the dynamic friction/compliance trials.", "", "| geometry case | first pitch contact angle |", "|---|---:|"])
    for row in geometry["rows"]:
        lines.append(f"| {row['case']} | {row['pitch_onset_deg']:.2f}° |")
    lines.append("")
    lines.append("Nominal operation tilt in the dynamic trials is far above these first-contact angles, so ±0.2 mm geometry variation changes when the cap first touches but is not expected to avoid mast-cap contact during driving.")
    lines.extend(["", "## One-at-a-time factor response", "", "| surface | factor case | drive head retained | operational | earliest detach | mean final planar error |", "|---|---|---:|---:|---:|---:|"])
    for surface, payload in sorted(payloads.items()):
        for row in payload["summary"]["case_summaries"]:
            if row["family"] != "one_at_a_time":
                continue
            detach = "none" if row["earliest_detach_time_s"] is None else f"{row['earliest_detach_time_s']:.2f} s"
            error = "n/a" if row["mean_final_position_error_mm"] is None else f"{row['mean_final_position_error_mm']:.1f} mm"
            lines.append(
                f"| {surface} | `{row['case_id']}` | {_fmt_percent(row['drive_head_retention_rate'])} | "
                f"{_fmt_percent(row['operationally_viable_rate'])} | {detach} | {error} |"
            )
    lines.extend(["", "## Reference and randomized cases", "", "`width` is tire contact half-width, `compression` is radial tire compression, and `tc` is the internal contact time constant. Rates are over forward/reverse and noise-seed replicates in that surface.", "", "| surface | case | rolling | wheel friction | width [mm] | tc [s] | compression [mm] | cap friction | drive head | operational | earliest detach |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for surface, payload in sorted(payloads.items()):
        for row in payload["summary"]["case_summaries"]:
            if row["family"] == "one_at_a_time":
                continue
            params = row["parameters"]
            detach = "none" if row["earliest_detach_time_s"] is None else f"{row['earliest_detach_time_s']:.2f} s"
            lines.append(
                f"| {surface} | `{row['case_id']}` | {params['rolling_friction']:.4f} | {params['wheel_friction']:.2f} | "
                f"{1000.0 * params['tire_contact_half_width_m']:.2f} | {params['contact_time_constant_s']:.3f} | "
                f"{1000.0 * params['tire_compression_m']:.2f} | {params['cap_interface_friction']:.2f} | "
                f"{_fmt_percent(row['drive_head_retention_rate'])} | {_fmt_percent(row['operationally_viable_rate'])} | {detach} |"
            )
    lines.extend(["", "## Failure timing", ""])
    for surface, payload in sorted(payloads.items()):
        rows = payload.get("trials", [])
        failed = [row for row in rows if not row["drive_head_retained"]]
        detach_times = [row["first_detach_time_s"] for row in failed if row["first_detach_time_s"] is not None]
        if not failed:
            lines.append(f"- {surface}: no drive-head-retention failures in the selected trials.")
            continue
        startup_failures = sum(not row["startup_retained"] for row in failed)
        if not detach_times:
            lines.append(f"- {surface}: {startup_failures}/{len(failed)} drive-head-retention failures already failed during startup.")
            continue
        under_two_seconds = sum(value < 2.0 for value in detach_times)
        lines.append(
            f"- {surface}: {startup_failures}/{len(failed)} drive-head-retention failures already failed during startup; "
            f"{under_two_seconds}/{len(detach_times)} failures with a detach time detached before 2.0 s."
        )
    lines.extend(["", "## Randomized factor importance", ""])
    for surface, payload in sorted(payloads.items()):
        importance = payload["summary"].get("random_forest_drive_head_feature_importance")
        if not importance:
            lines.append(f"- {surface}: not estimable because the randomized outcomes did not contain both classes.")
            continue
        ordered = sorted(importance.items(), key=lambda item: item[1], reverse=True)
        rendered = ", ".join(f"{name} {value:.2f}" for name, value in ordered)
        lines.append(f"- {surface}: {rendered}. This is an inferred screening sensitivity, not a causal measurement.")
    lines.extend([
        "",
        "## Cross-surface interpretation",
        "",
        "- Smooth nominal and high wheel-friction probes fully retained the head in both directions, so the CPU bead high-friction startup failures should not be read as physical acceptance failures.",
        "- The 1.8 mm tire contact half-width remains a mechanism risk in smooth contact: both directions detached around the stop command, one early enough to fail drive retention.",
        "- The 0.05 s internal contact time constant is the clearest cross-surface failure, detaching during startup even with smooth contact.",
        "- Maximum tire compression and the narrow-but-compressed `mc13` interaction case fully retained the head in smooth contact, making effective preload/contact-patch measurement the highest-value physical measurement.",
        "- Low mast-cap friction was secondary in these probes: drive retention survived, but one smooth low-friction trial detached shortly after the stop command.",
        "",
        "## Limits",
        "",
        "- Overall rates are screening fractions over deliberately extreme one-at-a-time and random cases, not tolerance-weighted production failure probabilities.",
        "- The contact ranges are uncertainty envelopes from prior sensitivity work, not measured production tolerances.",
        "- CPU bead results include discrete inner-surface artifacts; smooth MJX results are the higher-fidelity contact check but fewer trials fit the time budget.",
        "- Fixed-time stop accuracy is reported for context only because closed-loop control is owned separately.",
    ])
    return "\n".join(lines) + "\n"


def load_payload(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def combine_payloads(paths: list[Path], output_dir: Path) -> None:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for path in paths:
        payload = load_payload(path)
        if not payload.get("backend"):
            payload["backend"] = "mjx-cuda" if payload["surface"] == "smooth" else "mujoco-cpu"
        grouped.setdefault(payload["surface"], []).append(payload)
    payloads: dict[str, dict[str, Any]] = {}
    for surface, group in grouped.items():
        if len(group) == 1:
            single = dict(group[0])
            single_cases = [ToleranceCase(**case) for case in single["cases"]]
            single["summary"] = summarize_rows(single["trials"], single_cases)
            payloads[surface] = single
            continue
        cases = [case for payload in group for case in payload["cases"]]
        if len({case["case_id"] for case in cases}) != len(cases):
            raise ValueError(f"duplicate case ids among merged {surface} payloads")
        trials = [row for payload in group for row in payload["trials"]]
        merged = dict(group[0])
        merged["cases"] = cases
        merged["trials"] = trials
        merged["summary"] = summarize_rows(trials, [ToleranceCase(**case) for case in cases])
        merged["wall_time_s"] = float(sum(float(payload["wall_time_s"]) for payload in group))
        merged["merged_payload_count"] = len(group)
        merged["merged_protocols"] = [payload.get("protocol", {}) for payload in group]
        payloads[surface] = merged
    output_dir.mkdir(parents=True, exist_ok=True)
    combined = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "surfaces": payloads,
    }
    (output_dir / "fixed50_contact_tolerance_combined.json").write_text(json.dumps(combined, indent=2) + "\n")
    (output_dir / "fixed50_contact_tolerance_combined.md").write_text(combined_markdown(payloads))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--surface", choices=["beads", "smooth"], default="beads")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--random-cases", type=int, default=16)
    parser.add_argument("--replicates", type=int, default=2)
    parser.add_argument("--random-seed", type=int, default=20261220)
    parser.add_argument("--seed-offset", type=int, default=4000)
    parser.add_argument("--startup-time-s", type=float, default=10.0)
    parser.add_argument("--operation-duration-s", type=float, default=8.5)
    parser.add_argument("--drive-before-stop-s", type=float, default=3.5)
    parser.add_argument("--target-displacement-mm", type=float, default=30.0)
    parser.add_argument("--case-ids", nargs="*", default=None)
    parser.add_argument("--case-prefix", default="")
    parser.add_argument("--skip-oat", action="store_true")
    parser.add_argument("--combine", nargs="+", type=Path, default=None)
    args = parser.parse_args()

    if args.combine is not None:
        combine_payloads(args.combine, args.output_dir)
        print(f"combined report: {args.output_dir / 'fixed50_contact_tolerance_combined.md'}")
        return 0

    cases = build_cases(args.random_cases, args.random_seed, not args.skip_oat, args.case_prefix)
    if args.case_ids is not None:
        wanted = set(args.case_ids)
        cases = [case for case in cases if case.case_id in wanted]
        missing = wanted - {case.case_id for case in cases}
        if missing:
            raise ValueError(f"unknown case ids: {sorted(missing)}")
    specs = trial_specs_for_cases(cases, args)
    started = time.perf_counter()
    rows = run_trials_parallel(specs, args.jobs) if len(specs) > 1 else [run_trial(spec) for spec in specs]
    rows = [classify_row(row) for row in rows]
    summary = summarize_rows(rows, cases)
    payload = {
        "purpose": "fixed-50 mm mechanism robustness to tire and mast-cap contact variation",
        "surface": args.surface,
        "backend": "mjx-cuda" if args.surface == "smooth" else "mujoco-cpu",
        "protocol": {
            "control": "candidate-19 control-only; fixed mechanism half-track 25 mm",
            "startup_time_s": args.startup_time_s,
            "operation_duration_s": args.operation_duration_s,
            "drive_before_stop_s": args.drive_before_stop_s,
            "target_displacement_mm": args.target_displacement_mm,
            "replicates": args.replicates,
            "random_seed": args.random_seed,
            "seed_offset": args.seed_offset,
            "tolerance_ranges": TOLERANCE_RANGES,
            "case_prefix": args.case_prefix,
            "include_oat": not args.skip_oat,
            "case_ids": args.case_ids,
        },
        "wall_time_s": time.perf_counter() - started,
        "mast_cap_geometry_audit": mast_cap_geometry_tolerance_audit(),
        "cases": [asdict(case) for case in cases],
        "trials": rows,
        "summary": summary,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / f"fixed50_contact_tolerance_{args.surface}.json"
    output.write_text(json.dumps(payload, indent=2) + "\n")
    print(
        f"{args.surface}: drive-head {summary['drive_head_retention_rate']:.2f}, "
        f"operational {summary['operationally_viable_rate']:.2f}, trials {summary['trial_count']}"
    )
    print(f"summary: {output}")
    return 0 if all(row["finite"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
