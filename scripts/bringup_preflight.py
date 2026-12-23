#!/usr/bin/env python3
"""Offline pre-flight tools for the 2027-01-18 no-ToF AIDA hardware bring-up."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.body_serial_bridge import BodyStatus, parse_body_status  # noqa: E402

CONFIGURATION_NOTE = (
    "1/18 production configuration: two-wheel differential body, HS-5065MG neck servo, "
    "XIAO ESP32S3 Sense head, no ToF sensors, and no LCD/display"
)
NO_TOF_STARTUP_LINE = "tof safety disabled (1/18 no-ToF mode)"
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
MESSAGE_RE = re.compile(r"\b(error|warn|warning)(?=\s|:)", re.IGNORECASE)
STATUS_START_RE = re.compile(r"\btime_ms=")
BRINGUP_MARKERS = ("BRINGUP_RESULT", "BRINGUP_CAL", "BRINGUP_SAMPLE", "BRINGUP_PIN")


class InputError(ValueError):
    """A CLI input file or argument is invalid."""


@dataclass(frozen=True)
class SourceRef:
    path: str
    line: int

    def display(self) -> str:
        return f"{self.path}:{self.line}"


@dataclass(frozen=True)
class BringupResultRecord:
    source: SourceRef
    raw: str
    node: str
    test: str
    index: int
    wiring: str
    measured_sign: str
    configured_sign: str
    direction: str
    calibration_key: str
    calibration_value: str
    detail: str


@dataclass(frozen=True)
class CalibrationHintRecord:
    source: SourceRef
    raw: str
    node: str
    test: str
    key: str
    value: str
    evidence: str


@dataclass(frozen=True)
class SampleRecord:
    source: SourceRef
    raw: str
    fields: dict[str, str]


@dataclass(frozen=True)
class PinRecord:
    source: SourceRef
    raw: str
    fields: dict[str, str]
    positional: tuple[str, ...]


@dataclass(frozen=True)
class StatusRecord:
    source: SourceRef
    raw: str
    status: BodyStatus


@dataclass(frozen=True)
class MessageRecord:
    source: SourceRef
    severity: str
    text: str


@dataclass
class LogCorpus:
    inputs: list[str]
    input_line_count: int = 0
    results: list[BringupResultRecord] | None = None
    calibration_hints: list[CalibrationHintRecord] | None = None
    samples: list[SampleRecord] | None = None
    pins: list[PinRecord] | None = None
    statuses: list[StatusRecord] | None = None
    messages: list[MessageRecord] | None = None
    no_tof_startup_seen: bool = False

    def __post_init__(self) -> None:
        self.results = [] if self.results is None else self.results
        self.calibration_hints = [] if self.calibration_hints is None else self.calibration_hints
        self.samples = [] if self.samples is None else self.samples
        self.pins = [] if self.pins is None else self.pins
        self.statuses = [] if self.statuses is None else self.statuses
        self.messages = [] if self.messages is None else self.messages


@dataclass(frozen=True)
class CheckSpec:
    check_id: str
    label: str
    kind: str
    node: str = ""
    test: str = ""
    index: int | None = None
    status_field: str = ""
    expected_value: bool | None = None
    note: str = ""


@dataclass(frozen=True)
class CheckEvaluation:
    check_id: str
    label: str
    status: str
    evidence: str
    notes: tuple[str, ...]


@dataclass(frozen=True)
class AnalysisReport:
    configuration: str
    inputs: tuple[str, ...]
    input_line_count: int
    checks: tuple[CheckEvaluation, ...]
    direction_mismatches: tuple[dict[str, Any], ...]
    calibration_candidates: tuple[dict[str, Any], ...]
    production_status_count: int
    latest_status: dict[str, Any] | None
    latest_status_source: str | None
    samples: tuple[dict[str, Any], ...]
    pins: tuple[dict[str, Any], ...]
    errors: tuple[dict[str, Any], ...]
    warnings: tuple[dict[str, Any], ...]
    extra_results: tuple[dict[str, Any], ...]
    not_applicable_seen: dict[str, int]
    no_tof_startup_seen: bool
    strict: bool

    def summary_counts(self) -> dict[str, int]:
        counts = {"PASS": 0, "FAIL": 0, "OBSERVE": 0, "MISSING": 0, "NOT_APPLICABLE": 0}
        for check in self.checks:
            counts[check.status] += 1
        return counts

    def has_fail(self) -> bool:
        return any(check.status == "FAIL" for check in self.checks)

    def has_missing(self) -> bool:
        return any(check.status == "MISSING" for check in self.checks)


BRINGUP_CHECK_SPECS = (
    CheckSpec("body.motor.left", "body motor left", "bringup", node="body", test="motor", index=0),
    CheckSpec("body.motor.right", "body motor right", "bringup", node="body", test="motor", index=1),
    CheckSpec("body.encoder.left", "body encoder left", "bringup", node="body", test="encoder", index=0),
    CheckSpec("body.encoder.right", "body encoder right", "bringup", node="body", test="encoder", index=1),
    CheckSpec("body.imu", "body IMU", "bringup", node="body", test="imu", index=-1),
    CheckSpec(
        "body.neck_servo",
        "body neck servo",
        "bringup",
        node="body",
        test="neck_servo",
        index=-1,
        note="servo wiring and direction always require visual confirmation",
    ),
    CheckSpec("head.camera", "head camera", "bringup", node="head_camera", test="camera", index=-1),
    CheckSpec("head.espnow", "head ESP-NOW", "bringup", node="head_camera", test="espnow", index=-1),
)

STATUS_CHECK_SPECS = (
    CheckSpec(
        "production.status.tof_disabled",
        "production STATUS tof_en=0",
        "status",
        status_field="tof_enabled",
        expected_value=False,
    ),
    CheckSpec(
        "production.status.servo_ready",
        "production STATUS servo_ready=1",
        "status",
        status_field="servo_ready",
        expected_value=True,
    ),
    CheckSpec(
        "production.status.bound_clear",
        "production STATUS bound=0",
        "status",
        status_field="bound_latched",
        expected_value=False,
    ),
)

NOT_APPLICABLE_SPECS = (
    CheckSpec(
        "body.tof",
        "ToF sensors",
        "not_applicable",
        note="not fitted in the 1/18 no-ToF production configuration",
    ),
    CheckSpec(
        "head.display",
        "LCD/display head",
        "not_applicable",
        note="not fitted in the 1/18 XIAO-only production head",
    ),
)


def strip_ansi(line: str) -> str:
    return ANSI_ESCAPE_RE.sub("", line)


def marker_slice(line: str, marker: str) -> str | None:
    index = line.find(marker)
    if index < 0:
        return None
    return line[index:].strip()


def parse_key_value_tokens(text: str) -> tuple[dict[str, str], list[str]]:
    fields: dict[str, str] = {}
    positional: list[str] = []
    for token in text.split():
        key, separator, value = token.partition("=")
        if separator:
            fields[key] = value
        else:
            positional.append(token)
    return fields, positional


def parse_bringup_result(text: str, source: SourceRef, raw: str) -> BringupResultRecord | None:
    fields, _ = parse_key_value_tokens(text)
    required = (
        "node",
        "test",
        "index",
        "wiring",
        "measured_sign",
        "configured_sign",
        "direction",
        "calibration_key",
        "calibration_value",
        "detail",
    )
    if any(key not in fields for key in required):
        return None
    try:
        index = int(fields["index"])
    except ValueError:
        return None
    return BringupResultRecord(
        source=source,
        raw=raw,
        node=fields["node"],
        test=fields["test"],
        index=index,
        wiring=fields["wiring"],
        measured_sign=fields["measured_sign"],
        configured_sign=fields["configured_sign"],
        direction=fields["direction"],
        calibration_key=fields["calibration_key"],
        calibration_value=fields["calibration_value"],
        detail=fields["detail"],
    )


def parse_calibration_hint(text: str, source: SourceRef, raw: str) -> CalibrationHintRecord | None:
    fields, _ = parse_key_value_tokens(text)
    required = ("node", "test", "key", "value", "evidence")
    if any(key not in fields for key in required):
        return None
    return CalibrationHintRecord(
        source=source,
        raw=raw,
        node=fields["node"],
        test=fields["test"],
        key=fields["key"],
        value=fields["value"],
        evidence=fields["evidence"],
    )


def parse_log_text(path: Path, text: str, corpus: LogCorpus) -> None:
    for line_number, original in enumerate(text.splitlines(), start=1):
        corpus.input_line_count += 1
        line = strip_ansi(original).strip()
        if not line or line.startswith("#"):
            continue
        source = SourceRef(str(path), line_number)
        handled = False
        for marker in BRINGUP_MARKERS:
            sliced = marker_slice(line, marker)
            if sliced is None:
                continue
            payload = sliced[len(marker) :].strip()
            if marker == "BRINGUP_RESULT":
                record = parse_bringup_result(payload, source, sliced)
                if record is not None:
                    corpus.results.append(record)
                    handled = True
            elif marker == "BRINGUP_CAL":
                record = parse_calibration_hint(payload, source, sliced)
                if record is not None:
                    corpus.calibration_hints.append(record)
                    handled = True
            elif marker == "BRINGUP_SAMPLE":
                fields, _ = parse_key_value_tokens(payload)
                if fields:
                    corpus.samples.append(SampleRecord(source=source, raw=sliced, fields=fields))
                    handled = True
            elif marker == "BRINGUP_PIN":
                fields, positional = parse_key_value_tokens(payload)
                if fields or positional:
                    corpus.pins.append(
                        PinRecord(source=source, raw=sliced, fields=fields, positional=tuple(positional))
                    )
                    handled = True
            if handled:
                break
        if handled:
            continue

        status_match = STATUS_START_RE.search(line)
        if status_match is not None:
            status_text = line[status_match.start() :]
            status = parse_body_status(status_text)
            if status is not None:
                corpus.statuses.append(StatusRecord(source=source, raw=status_text.strip(), status=status))
                continue

        if NO_TOF_STARTUP_LINE in line:
            corpus.no_tof_startup_seen = True

        message_match = MESSAGE_RE.search(line)
        if message_match is not None:
            severity = message_match.group(1).lower()
            if severity == "warn":
                severity = "warning"
            corpus.messages.append(
                MessageRecord(source=source, severity=severity, text=line[message_match.start() :].strip())
            )


def load_logs(paths: list[Path]) -> LogCorpus:
    if not paths:
        raise InputError("at least one log file is required")
    corpus = LogCorpus(inputs=[str(path) for path in paths])
    for path in paths:
        if not path.exists():
            raise InputError(f"log file does not exist: {path}")
        if not path.is_file():
            raise InputError(f"log path is not a file: {path}")
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            raise InputError(f"cannot read log file {path}: {error}") from error
        parse_log_text(path, text, corpus)
    return corpus


def result_reference(record: BringupResultRecord) -> dict[str, Any]:
    return {
        "node": record.node,
        "test": record.test,
        "index": record.index,
        "wiring": record.wiring,
        "measured_sign": record.measured_sign,
        "configured_sign": record.configured_sign,
        "direction": record.direction,
        "calibration_key": record.calibration_key,
        "calibration_value": record.calibration_value,
        "detail": record.detail,
        "source": record.source.display(),
        "raw": record.raw,
    }


def classify_bringup_record(record: BringupResultRecord) -> str:
    if record.wiring == "fail" or record.direction == "mismatch":
        return "FAIL"
    if record.wiring == "observe" or record.direction == "observe":
        return "OBSERVE"
    if record.wiring == "ok" and record.direction in {"match", "na"}:
        return "PASS"
    return "OBSERVE"


def evaluate_bringup(spec: CheckSpec, records: list[BringupResultRecord]) -> CheckEvaluation:
    matches = [
        record
        for record in records
        if record.node == spec.node and record.test == spec.test and record.index == spec.index
    ]
    if not matches:
        return CheckEvaluation(spec.check_id, spec.label, "MISSING", "", ("no matching BRINGUP_RESULT line",))
    latest = matches[-1]
    status = classify_bringup_record(latest)
    notes = []
    if len(matches) > 1:
        notes.append(f"{len(matches)} observations found; latest line is authoritative for this report")
    if spec.note:
        notes.append(spec.note)
    if latest.direction == "mismatch":
        notes.append(
            f"direction mismatch: {latest.calibration_key} suggested value {latest.calibration_value}"
        )
    if latest.wiring == "observe" or latest.direction == "observe":
        notes.append("firmware explicitly reports observe; do not treat this as a completed visual inspection")
    return CheckEvaluation(
        spec.check_id,
        spec.label,
        status,
        f"{latest.source.display()}: {latest.raw}",
        tuple(notes),
    )


def evaluate_status_checks(corpus: LogCorpus) -> list[CheckEvaluation]:
    evaluations = []
    latest = corpus.statuses[-1] if corpus.statuses else None
    for spec in STATUS_CHECK_SPECS:
        if latest is None:
            evaluations.append(
                CheckEvaluation(spec.check_id, spec.label, "MISSING", "", ("no production STATUS telemetry line",))
            )
            continue
        value = getattr(latest.status, spec.status_field)
        if value is None:
            evaluations.append(
                CheckEvaluation(
                    spec.check_id,
                    spec.label,
                    "MISSING",
                    f"{latest.source.display()}: {latest.raw}",
                    ("latest STATUS line does not contain this field",),
                )
            )
            continue
        status = "PASS" if value is spec.expected_value else "FAIL"
        notes = [f"{len(corpus.statuses)} STATUS observations; latest line is used"]
        if spec.status_field == "tof_enabled" and corpus.no_tof_startup_seen:
            notes.append("no-ToF startup line seen; STATUS remains the authoritative check")
        if value is not spec.expected_value:
            expected_text = "1" if spec.expected_value else "0"
            actual_text = "1" if value else "0"
            notes.append(f"expected {spec.status_field}={expected_text}, observed {actual_text}")
        evaluations.append(
            CheckEvaluation(
                spec.check_id,
                spec.label,
                status,
                f"{latest.source.display()}: {latest.raw}",
                tuple(notes),
            )
        )
    return evaluations


def evaluate_not_applicable(corpus: LogCorpus) -> tuple[list[CheckEvaluation], dict[str, int]]:
    tof_count = sum(1 for record in corpus.results if record.test == "tof")
    display_count = sum(
        1 for record in corpus.results if record.test == "display" or record.node == "head_display"
    )
    counts = {"tof": tof_count, "display": display_count}
    evaluations = []
    for spec in NOT_APPLICABLE_SPECS:
        count = tof_count if spec.check_id == "body.tof" else display_count
        notes = [spec.note]
        if count:
            notes.append(f"{count} result lines were parsed but are excluded rather than treated as failures")
        else:
            notes.append("no result lines are expected for this configuration")
        evaluations.append(CheckEvaluation(spec.check_id, spec.label, "NOT_APPLICABLE", "", tuple(notes)))
    return evaluations, counts


def deduplicate_calibration_hints(corpus: LogCorpus) -> tuple[dict[str, Any], ...]:
    seen = set()
    candidates = []
    for hint in corpus.calibration_hints:
        key = (hint.node, hint.test, hint.key, hint.value, hint.evidence)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(
            {
                "node": hint.node,
                "test": hint.test,
                "key": hint.key,
                "value": hint.value,
                "evidence": hint.evidence,
                "source": hint.source.display(),
                "adopted": False,
                "note": "candidate only; this tool does not claim the value was adopted",
            }
        )
    return tuple(candidates)


def build_analysis_report(corpus: LogCorpus, *, strict: bool) -> AnalysisReport:
    checks = [evaluate_bringup(spec, corpus.results) for spec in BRINGUP_CHECK_SPECS]
    checks.extend(evaluate_status_checks(corpus))
    not_applicable, not_applicable_seen = evaluate_not_applicable(corpus)
    checks.extend(not_applicable)

    mismatches = tuple(
        {
            "node": record.node,
            "test": record.test,
            "index": record.index,
            "calibration_key": record.calibration_key,
            "suggested_value": record.calibration_value,
            "source": record.source.display(),
            "raw": record.raw,
        }
        for record in corpus.results
        if record.direction == "mismatch"
    )
    expected_sources = {
        (spec.node, spec.test, spec.index)
        for spec in BRINGUP_CHECK_SPECS
    }
    extras = tuple(
        result_reference(record)
        for record in corpus.results
        if (record.node, record.test, record.index) not in expected_sources
        and record.test not in {"tof", "display"}
        and record.node != "head_display"
    )
    latest = corpus.statuses[-1] if corpus.statuses else None
    messages_error = tuple(
        {"text": message.text, "source": message.source.display()}
        for message in corpus.messages
        if message.severity == "error"
    )
    messages_warning = tuple(
        {"text": message.text, "source": message.source.display()}
        for message in corpus.messages
        if message.severity == "warning"
    )
    return AnalysisReport(
        configuration=CONFIGURATION_NOTE,
        inputs=tuple(corpus.inputs),
        input_line_count=corpus.input_line_count,
        checks=tuple(checks),
        direction_mismatches=mismatches,
        calibration_candidates=deduplicate_calibration_hints(corpus),
        production_status_count=len(corpus.statuses),
        latest_status=asdict(latest.status) if latest is not None else None,
        latest_status_source=latest.source.display() if latest is not None else None,
        samples=tuple(
            {"fields": sample.fields, "source": sample.source.display(), "raw": sample.raw}
            for sample in corpus.samples
        ),
        pins=tuple(
            {
                "fields": pin.fields,
                "positional": list(pin.positional),
                "source": pin.source.display(),
                "raw": pin.raw,
            }
            for pin in corpus.pins
        ),
        errors=messages_error,
        warnings=messages_warning,
        extra_results=extras,
        not_applicable_seen=not_applicable_seen,
        no_tof_startup_seen=corpus.no_tof_startup_seen,
        strict=strict,
    )


def analysis_exit_code(report: AnalysisReport) -> int:
    if report.has_fail():
        return 1
    if report.strict and report.has_missing():
        return 1
    return 0


def render_analysis_text(report: AnalysisReport) -> str:
    counts = report.summary_counts()
    lines = [
        "AIDA bring-up pre-flight analysis",
        f"Configuration: {report.configuration}",
        f"Inputs: {', '.join(report.inputs)}",
        f"Input lines: {report.input_line_count}; STATUS observations: {report.production_status_count}",
        "",
        "Checklist:",
    ]
    for check in report.checks:
        lines.append(f"[{check.status}] {check.check_id}: {check.label}")
        if check.evidence:
            lines.append(f"  evidence: {check.evidence}")
        for note in check.notes:
            lines.append(f"  note: {note}")
    lines.extend(
        [
            "",
            "Summary: "
            + " ".join(f"{key}={value}" for key, value in counts.items()),
        ]
    )
    if report.direction_mismatches:
        lines.append("")
        lines.append("Direction mismatches:")
        lines.append("  all observations are listed; the latest matching result determines check status")
        for mismatch in report.direction_mismatches:
            lines.append(
                "  "
                f"{mismatch['node']}/{mismatch['test']}[{mismatch['index']}]: "
                f"{mismatch['calibration_key']} suggested {mismatch['suggested_value']} "
                f"at {mismatch['source']}"
            )
    if report.calibration_candidates:
        lines.append("")
        lines.append("Calibration candidates (not adopted):")
        for candidate in report.calibration_candidates:
            lines.append(
                "  "
                f"{candidate['node']}/{candidate['test']} {candidate['key']}={candidate['value']} "
                f"({candidate['evidence']}, {candidate['source']})"
            )
    if report.extra_results:
        lines.append("")
        lines.append("Additional results outside the expected 1/18 checklist (informational only):")
        for result in report.extra_results:
            lines.append(
                "  "
                f"{result['node']}/{result['test']}[{result['index']}]: "
                f"wiring={result['wiring']} direction={result['direction']} at {result['source']}"
            )
    if report.errors:
        lines.append("")
        lines.append("Error lines requiring operator review:")
        for error in report.errors:
            lines.append(f"  {error['source']}: {error['text']}")
    if report.warnings:
        lines.append("")
        lines.append("Warning lines:")
        for warning in report.warnings:
            lines.append(f"  {warning['source']}: {warning['text']}")
    lines.append("")
    exit_code = analysis_exit_code(report)
    if exit_code:
        reasons = []
        if report.has_fail():
            reasons.append("FAIL checks present")
        if report.strict and report.has_missing():
            reasons.append("strict mode treats MISSING as failing")
        lines.append(f"Overall: FAIL ({'; '.join(reasons)}); exit code 1")
    else:
        lines.append("Overall: no FAIL checks; exit code 0")
        if report.has_missing() and not report.strict:
            lines.append("Missing checks are reported but do not affect the exit code without --strict")
    lines.append("Unmeasured items are never reported as PASS.")
    return "\n".join(lines) + "\n"


def markdown_escape(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", "<br>")


def render_analysis_markdown(report: AnalysisReport) -> str:
    counts = report.summary_counts()
    lines = [
        "# AIDA bring-up pre-flight analysis",
        "",
        f"Configuration: {report.configuration}",
        "",
        "## Inputs",
        "",
    ]
    lines.extend(f"- `{path}`" for path in report.inputs)
    lines.extend(
        [
            "",
            "## Checklist",
            "",
            "| Check | Status | Evidence | Notes |",
            "| --- | --- | --- | --- |",
        ]
    )
    for check in report.checks:
        lines.append(
            "| "
            + " | ".join(
                (
                    markdown_escape(f"{check.check_id}: {check.label}"),
                    markdown_escape(check.status),
                    markdown_escape(check.evidence),
                    markdown_escape("; ".join(check.notes)),
                )
            )
            + " |"
        )
    lines.extend(["", "## Summary", ""])
    lines.extend(f"- {key}: {value}" for key, value in counts.items())
    lines.append(f"- Exit code: {analysis_exit_code(report)}")
    if report.direction_mismatches:
        lines.extend(["", "## Direction mismatches", ""])
        for mismatch in report.direction_mismatches:
            lines.append(
                f"- `{mismatch['calibration_key']}` suggested `{mismatch['suggested_value']}` "
                f"for {mismatch['node']}/{mismatch['test']}[{mismatch['index']}] at `{mismatch['source']}`"
            )
    if report.calibration_candidates:
        lines.extend(["", "## Calibration candidates", "", "These candidates are records only. They are not adopted values.", ""])
        for candidate in report.calibration_candidates:
            lines.append(
                f"- `{candidate['key']}={candidate['value']}` from {candidate['node']}/{candidate['test']} "
                f"at `{candidate['source']}`"
            )
    if report.extra_results:
        lines.extend(["", "## Additional results", "", "These results are outside the expected 1/18 checklist and are informational only.", ""])
        for result in report.extra_results:
            lines.append(
                f"- {result['node']}/{result['test']}[{result['index']}]: "
                f"wiring={result['wiring']} direction={result['direction']} at `{result['source']}`"
            )
    if report.errors:
        lines.extend(["", "## Error lines", ""])
        lines.extend(f"- `{error['source']}` {error['text']}" for error in report.errors)
    if report.warnings:
        lines.extend(["", "## Warning lines", ""])
        lines.extend(f"- `{warning['source']}` {warning['text']}" for warning in report.warnings)
    lines.extend(["", "Unmeasured items are never reported as PASS.", ""])
    return "\n".join(lines)


def write_markdown(path: Path, content: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as error:
        raise InputError(f"cannot write markdown file {path}: {error}") from error


@dataclass(frozen=True)
class ServoConstants:
    center_pulse_us: int = 1500
    zero_offset_pulse_us: int = 0
    pulse_us_per_degree: float = 10.0
    direction_sign: int = 1
    min_pulse_us: int = 500
    max_pulse_us: int = 2400
    min_angle_deg: float = -60.0
    max_angle_deg: float = 60.0


@dataclass(frozen=True)
class ServoObservation:
    commanded_deg: float
    measured_deg: float


@dataclass(frozen=True)
class ServoResidual:
    commanded_deg: float
    measured_deg: float
    fitted_deg: float | None
    residual_deg: float | None
    inconsistent: bool


@dataclass(frozen=True)
class ServoTrimReport:
    constants_in_effect: ServoConstants
    observations: tuple[ServoObservation, ...]
    fit_intercept_deg: float
    fit_slope: float | None
    center_error_deg: float
    direction_sign_suggested: int
    direction_flipped: bool
    direction_evidence: str
    zero_offset_pulse_us_suggested: int
    pulse_us_per_degree_suggested: float
    scale_estimated: bool
    residuals: tuple[ServoResidual, ...]
    inconsistent_indices: tuple[int, ...]
    pulse_checks: dict[str, int]
    pulse_range_ok: bool
    warnings: tuple[str, ...]
    assumptions: tuple[str, ...]
    residual_warn_deg: float


CONSTANT_KEYS = {
    "center_pulse_us": ("center_pulse_us", "kNeckServoCenterPulseUs"),
    "zero_offset_pulse_us": ("zero_offset_pulse_us", "kNeckServoZeroOffsetPulseUs"),
    "pulse_us_per_degree": ("pulse_us_per_degree", "kNeckServoPulseUsPerDegree"),
    "direction_sign": ("direction_sign", "kNeckServoDirectionSign"),
    "min_pulse_us": ("min_pulse_us", "kNeckServoMinPulseUs"),
    "max_pulse_us": ("max_pulse_us", "kNeckServoMaxPulseUs"),
    "min_angle_deg": ("min_angle_deg", "kNeckServoMinAngleDeg"),
    "max_angle_deg": ("max_angle_deg", "kNeckServoMaxAngleDeg"),
}


def finite_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise InputError(f"{field} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise InputError(f"{field} must be a number") from None
    if not math.isfinite(number):
        raise InputError(f"{field} must be finite")
    return number


def parse_servo_constants(value: object) -> ServoConstants:
    if value is None:
        return ServoConstants()
    if not isinstance(value, dict):
        raise InputError("constants must be an object")
    values: dict[str, Any] = {}
    for field_name, aliases in CONSTANT_KEYS.items():
        found = None
        for alias in aliases:
            if alias in value:
                found = value[alias]
                break
        if found is None:
            continue
        number = finite_number(found, f"constants.{field_name}")
        if field_name in {"center_pulse_us", "zero_offset_pulse_us", "min_pulse_us", "max_pulse_us"}:
            if not number.is_integer():
                raise InputError(f"constants.{field_name} must be an integer")
            values[field_name] = int(number)
        elif field_name == "direction_sign":
            if number not in {-1.0, 1.0}:
                raise InputError("constants.direction_sign must be +1 or -1")
            values[field_name] = int(number)
        else:
            values[field_name] = number
    constants = ServoConstants(**values)
    if constants.pulse_us_per_degree <= 0:
        raise InputError("constants.pulse_us_per_degree must be positive")
    if constants.min_pulse_us >= constants.max_pulse_us:
        raise InputError("constants.min_pulse_us must be below max_pulse_us")
    if constants.min_angle_deg >= constants.max_angle_deg:
        raise InputError("constants.min_angle_deg must be below max_angle_deg")
    return constants


def parse_observation(value: object, index: int) -> ServoObservation:
    if not isinstance(value, dict):
        raise InputError(f"observations[{index}] must be an object")
    if "commanded_deg" not in value or "measured_deg" not in value:
        raise InputError(f"observations[{index}] requires commanded_deg and measured_deg")
    commanded = finite_number(value["commanded_deg"], f"observations[{index}].commanded_deg")
    measured = finite_number(value["measured_deg"], f"observations[{index}].measured_deg")
    if abs(commanded) > 60.0:
        raise InputError(f"observations[{index}].commanded_deg is outside the ±60 deg servo range")
    return ServoObservation(commanded_deg=commanded, measured_deg=measured)


def parse_servo_json(path: Path) -> tuple[ServoConstants, list[ServoObservation]]:
    try:
        root = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise InputError(f"cannot parse JSON input {path}: {error}") from error
    if isinstance(root, list):
        constants_value = None
        observations_value = root
    elif isinstance(root, dict):
        constants_value = root.get("constants", root.get("constants_in_effect"))
        observations_value = root.get("observations")
    else:
        raise InputError("JSON input must be an observation list or an object with observations")
    if not isinstance(observations_value, list):
        raise InputError("JSON input requires an observations list")
    constants = parse_servo_constants(constants_value)
    observations = [parse_observation(value, index) for index, value in enumerate(observations_value)]
    return constants, observations


def parse_servo_csv(path: Path) -> tuple[ServoConstants, list[ServoObservation]]:
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
    except OSError as error:
        raise InputError(f"cannot read CSV input {path}: {error}") from error
    if not rows:
        raise InputError("CSV input has no observations")
    normalized_rows = [
        {(key.strip() if key else ""): value for key, value in row.items()}
        for row in rows
    ]
    constant_values: dict[str, object] = {}
    for field_name, aliases in CONSTANT_KEYS.items():
        seen: set[str] = set()
        for row in normalized_rows:
            for alias in aliases:
                value = row.get(alias)
                if value not in {None, ""}:
                    seen.add(str(value).strip())
        if len(seen) > 1:
            raise InputError(f"CSV constant column for {field_name} has conflicting values")
        if seen:
            constant_values[field_name] = next(iter(seen))
    constants = parse_servo_constants(constant_values if constant_values else None)
    observations = [parse_observation(row, index) for index, row in enumerate(normalized_rows)]
    return constants, observations


def load_servo_observations(path: Path) -> tuple[ServoConstants, list[ServoObservation]]:
    if not path.exists() or not path.is_file():
        raise InputError(f"observation file does not exist: {path}")
    suffix = path.suffix.lower()
    if suffix == ".json":
        constants, observations = parse_servo_json(path)
    elif suffix == ".csv":
        constants, observations = parse_servo_csv(path)
    else:
        raise InputError("observation input must use .json or .csv")
    if not observations:
        raise InputError("at least one observation is required")
    if not any(observation.commanded_deg == 0.0 for observation in observations):
        raise InputError("at least one SERVO 0 observation (commanded_deg=0) is required")
    return constants, observations


def round_half_away_from_zero(value: float) -> int:
    return int(math.floor(value + 0.5)) if value >= 0 else int(math.ceil(value - 0.5))


def firmware_servo_pulse(angle_deg: float, constants: ServoConstants, *, zero_offset: int, scale: float, direction: int) -> int:
    clamped = min(max(angle_deg, constants.min_angle_deg), constants.max_angle_deg)
    pulse = constants.center_pulse_us + zero_offset + (1 if direction >= 0 else -1) * clamped * scale
    return round_half_away_from_zero(pulse)


def least_squares(observations: tuple[ServoObservation, ...]) -> tuple[float, float | None]:
    x_values = [observation.commanded_deg for observation in observations]
    y_values = [observation.measured_deg for observation in observations]
    x_mean = sum(x_values) / len(x_values)
    y_mean = sum(y_values) / len(y_values)
    denominator = sum((x - x_mean) ** 2 for x in x_values)
    if denominator <= 1e-12:
        zero_values = [observation.measured_deg for observation in observations if observation.commanded_deg == 0.0]
        return sum(zero_values) / len(zero_values), None
    slope = sum(
        (x - x_mean) * (y - y_mean) for x, y in zip(x_values, y_values, strict=True)
    ) / denominator
    intercept = y_mean - slope * x_mean
    return intercept, slope


def compute_servo_trim(
    constants: ServoConstants,
    observations: list[ServoObservation],
    *,
    residual_warn_deg: float = 3.0,
) -> ServoTrimReport:
    if residual_warn_deg <= 0 or not math.isfinite(residual_warn_deg):
        raise InputError("residual warning threshold must be positive")
    observation_tuple = tuple(observations)
    intercept, slope = least_squares(observation_tuple)
    zero_values = [item.measured_deg for item in observation_tuple if item.commanded_deg == 0.0]
    zero_center = sum(zero_values) / len(zero_values)

    warnings = []
    assumptions = []
    direction_flipped = False
    direction_evidence = "inconclusive"
    if slope is not None and abs(slope) > 1e-6:
        direction_flipped = slope < 0.0
        direction_evidence = f"least-squares slope {slope:.4f} deg/deg"
    else:
        agree = 0
        oppose = 0
        for item in observation_tuple:
            if item.commanded_deg == 0.0:
                continue
            movement_sign = (item.measured_deg - zero_center) * item.commanded_deg
            if movement_sign > 1e-6:
                agree += 1
            elif movement_sign < -1e-6:
                oppose += 1
        if oppose > agree:
            direction_flipped = True
            direction_evidence = f"{oppose} opposite-direction observations versus {agree} agreeing"
        elif agree > oppose:
            direction_evidence = f"{agree} agreeing observations versus {oppose} opposite"
        elif agree or oppose:
            warnings.append("direction evidence is inconsistent across observations")
    suggested_direction = -constants.direction_sign if direction_flipped else constants.direction_sign
    if direction_flipped:
        warnings.append(
            f"measured angles move opposite to commanded angles; flip kNeckServoDirectionSign "
            f"from {constants.direction_sign:+d} to {suggested_direction:+d}"
        )

    commanded_signs = {1 if item.commanded_deg > 0 else -1 for item in observation_tuple if item.commanded_deg != 0.0}
    scale_estimated = commanded_signs == {1, -1} and slope is not None and abs(slope) > 1e-6
    if scale_estimated:
        suggested_scale = constants.pulse_us_per_degree / abs(slope)
    else:
        suggested_scale = constants.pulse_us_per_degree
        assumptions.append(
            "kNeckServoPulseUsPerDegree is unchanged because both positive and negative angle observations "
            "with a nonzero least-squares slope are not available"
        )
    center_error = zero_center
    suggested_offset = round_half_away_from_zero(
        constants.zero_offset_pulse_us - center_error * suggested_direction * suggested_scale
    )
    if slope is None:
        assumptions.append(
            "zero offset assumes the direction sign and pulse-per-degree scale in effect were correct; "
            "there is not enough angle variation to verify them"
        )

    residuals = []
    inconsistent_indices = []
    for index, item in enumerate(observation_tuple):
        fitted = None
        residual = None
        inconsistent = False
        if slope is not None:
            fitted = intercept + slope * item.commanded_deg
            residual = item.measured_deg - fitted
            inconsistent = abs(residual) > residual_warn_deg
            if inconsistent:
                inconsistent_indices.append(index)
        residuals.append(
            ServoResidual(
                commanded_deg=item.commanded_deg,
                measured_deg=item.measured_deg,
                fitted_deg=fitted,
                residual_deg=residual,
                inconsistent=inconsistent,
            )
        )
    if inconsistent_indices:
        warnings.append(
            "observations exceed the residual threshold at indices "
            + ",".join(str(index) for index in inconsistent_indices)
        )

    by_command: dict[float, list[float]] = {}
    for item in observation_tuple:
        by_command.setdefault(item.commanded_deg, []).append(item.measured_deg)
    duplicate_spreads = {
        command: max(values) - min(values)
        for command, values in by_command.items()
        if len(values) > 1 and max(values) - min(values) > residual_warn_deg
    }
    for command, spread in sorted(duplicate_spreads.items()):
        warnings.append(f"duplicate commanded_deg {command:g} observations differ by {spread:.2f} deg")

    pulse_checks = {
        "at_minus_60_deg": firmware_servo_pulse(
            -60.0, constants, zero_offset=suggested_offset, scale=suggested_scale, direction=suggested_direction
        ),
        "at_zero": firmware_servo_pulse(
            0.0, constants, zero_offset=suggested_offset, scale=suggested_scale, direction=suggested_direction
        ),
        "at_plus_60_deg": firmware_servo_pulse(
            60.0, constants, zero_offset=suggested_offset, scale=suggested_scale, direction=suggested_direction
        ),
    }
    pulse_range_ok = all(
        constants.min_pulse_us <= pulse <= constants.max_pulse_us for pulse in pulse_checks.values()
    )
    if not pulse_range_ok:
        warnings.append(
            f"suggested pulses leave the {constants.min_pulse_us}..{constants.max_pulse_us} us range: {pulse_checks}"
        )

    return ServoTrimReport(
        constants_in_effect=constants,
        observations=observation_tuple,
        fit_intercept_deg=intercept,
        fit_slope=slope,
        center_error_deg=center_error,
        direction_sign_suggested=suggested_direction,
        direction_flipped=direction_flipped,
        direction_evidence=direction_evidence,
        zero_offset_pulse_us_suggested=suggested_offset,
        pulse_us_per_degree_suggested=suggested_scale,
        scale_estimated=scale_estimated,
        residuals=tuple(residuals),
        inconsistent_indices=tuple(inconsistent_indices),
        pulse_checks=pulse_checks,
        pulse_range_ok=pulse_range_ok,
        warnings=tuple(warnings),
        assumptions=tuple(assumptions),
        residual_warn_deg=residual_warn_deg,
    )


def signed_int_text(value: int) -> str:
    return f"{value:+d}"


def render_servo_trim_text(report: ServoTrimReport) -> str:
    lines = [
        "HS-5065MG neck servo trim calculation",
        "Sign convention: measured_deg is positive when the face rotates in positive robot yaw, "
        "counterclockwise as seen from above. measured_deg=0 is the face center.",
        "These are suggested constants only. They are not adopted by this tool.",
        "",
        f"Observations: {len(report.observations)}",
        f"SERVO 0 center error: {report.center_error_deg:.3f} deg",
        f"Fit intercept: {report.fit_intercept_deg:.3f} deg",
    ]
    if report.fit_slope is None:
        lines.append("Fit slope: unavailable")
    else:
        lines.append(f"Fit slope: {report.fit_slope:.4f} deg/deg")
    lines.append(f"Direction evidence: {report.direction_evidence}")
    lines.extend(
        [
            "",
            "Suggested constants:",
            f"  kNeckServoDirectionSign = {signed_int_text(report.direction_sign_suggested)}"
            + ("  (flipped)" if report.direction_flipped else "  (unchanged)"),
            f"  kNeckServoZeroOffsetPulseUs = {report.zero_offset_pulse_us_suggested}",
            f"  kNeckServoPulseUsPerDegree = {report.pulse_us_per_degree_suggested:.3f}"
            + ("  (least-squares estimate)" if report.scale_estimated else "  (unchanged)"),
            "",
            "Pulse check with suggested constants:",
        ]
    )
    for name, pulse in report.pulse_checks.items():
        lines.append(f"  {name}: {pulse} us")
    lines.append(f"  allowed range: {report.constants_in_effect.min_pulse_us}..{report.constants_in_effect.max_pulse_us} us")
    lines.append(f"  pulse range: {'ok' if report.pulse_range_ok else 'warning'}")
    lines.append("")
    lines.append("Residuals:")
    for index, residual in enumerate(report.residuals):
        if residual.residual_deg is None:
            residual_text = "n/a"
            fitted_text = "n/a"
        else:
            residual_text = f"{residual.residual_deg:+.3f}"
            fitted_text = f"{residual.fitted_deg:.3f}"
        flag = " INCONSISTENT" if residual.inconsistent else ""
        lines.append(
            f"  [{index}] commanded={residual.commanded_deg:+.2f} measured={residual.measured_deg:+.2f} "
            f"fitted={fitted_text} residual={residual_text} deg{flag}"
        )
    if report.assumptions:
        lines.append("")
        lines.append("Assumptions and insufficient data:")
        lines.extend(f"  {item}" for item in report.assumptions)
    if report.warnings:
        lines.append("")
        lines.append("Warnings:")
        lines.extend(f"  {item}" for item in report.warnings)
    return "\n".join(lines) + "\n"


def servo_trim_json(report: ServoTrimReport) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "sign_convention": (
            "measured_deg positive means positive robot yaw, counterclockwise as seen from above; "
            "zero is face center"
        ),
        "constants_in_effect": {
            "kNeckServoCenterPulseUs": report.constants_in_effect.center_pulse_us,
            "kNeckServoZeroOffsetPulseUs": report.constants_in_effect.zero_offset_pulse_us,
            "kNeckServoPulseUsPerDegree": report.constants_in_effect.pulse_us_per_degree,
            "kNeckServoDirectionSign": report.constants_in_effect.direction_sign,
            "kNeckServoMinPulseUs": report.constants_in_effect.min_pulse_us,
            "kNeckServoMaxPulseUs": report.constants_in_effect.max_pulse_us,
            "kNeckServoMinAngleDeg": report.constants_in_effect.min_angle_deg,
            "kNeckServoMaxAngleDeg": report.constants_in_effect.max_angle_deg,
        },
        "suggested_constants": {
            "kNeckServoDirectionSign": report.direction_sign_suggested,
            "kNeckServoZeroOffsetPulseUs": report.zero_offset_pulse_us_suggested,
            "kNeckServoPulseUsPerDegree": report.pulse_us_per_degree_suggested,
        },
        "fit": {
            "intercept_deg": report.fit_intercept_deg,
            "center_error_deg": report.center_error_deg,
            "slope_deg_per_deg": report.fit_slope,
            "scale_estimated": report.scale_estimated,
        },
        "direction_flipped": report.direction_flipped,
        "direction_evidence": report.direction_evidence,
        "observations": [asdict(item) for item in report.observations],
        "residuals": [asdict(item) for item in report.residuals],
        "inconsistent_indices": list(report.inconsistent_indices),
        "residual_warn_deg": report.residual_warn_deg,
        "pulse_checks": report.pulse_checks,
        "pulse_range_ok": report.pulse_range_ok,
        "warnings": list(report.warnings),
        "assumptions": list(report.assumptions),
        "adopted": False,
    }


@dataclass(frozen=True)
class ChecklistItem:
    text: str
    commands: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChecklistSection:
    title: str
    items: tuple[ChecklistItem, ...]


CHECKLIST_SECTIONS = (
    ChecklistSection(
        "安全準備",
        (
            ChecklistItem("球殻を外し、初回のモーター確認では駆動輪を床または机から浮かせる。"),
            ChecklistItem("オペレータが `STOP` / `ESTOP` をすぐ出せる配置にし、異常時は USB cable を抜く。"),
            ChecklistItem("USB cable が本体を引っ張らないことを確認する。"),
        ),
    ),
    ChecklistSection(
        "部品受入と電源",
        (
            ChecklistItem("保護回路付き 18650 cell の型番、外観、膨らみ、端子状態を確認し、充電状態を記録する。"),
            ChecklistItem("9538 の 5V rail を無負荷と軽負荷で実測する。"),
            ChecklistItem("9642 は負荷を接続する前に 6.0V へ調整し、無負荷と軽負荷で実測する。"),
            ChecklistItem("5V rail、6.0V rail、logic、motor、servo の GND が共通であることを確認する。"),
            ChecklistItem("逆接続保護と fuse の実装位置、極性、通電状態を確認する。"),
        ),
    ),
    ChecklistSection(
        "本体 bring-up firmware",
        (
            ChecklistItem(
                "body へ `esp32-s3-bringup` を書き込み、シリアル monitor を開く。",
                (
                    "cd firmware/body",
                    "pio run -e esp32-s3-bringup -t upload --upload-port /dev/ttyACM0",
                    "pio device monitor -e esp32-s3-bringup --port /dev/ttyACM0 -b 115200",
                ),
            ),
            ChecklistItem("`PINS`、`MOTOR left 0.20 800`、`MOTOR right 0.20 800` を実行し、1輪ずつ回転方向を肉眼記録する。"),
            ChecklistItem("`ENCODER left 2000`、`ENCODER right 2000`、`IMU 1500` を実行し、`BRINGUP_RESULT` / `BRINGUP_CAL` を保存する。"),
            ChecklistItem("DRV8833 nFAULT と pack voltage ADC の状態を production `STATUS` の `drv_fault` / `pack_mv` で確認する。"),
        ),
    ),
    ChecklistSection(
        "首振りサーボ",
        (
            ChecklistItem("`SERVO 0 700`、`SERVO +20 700`、`SERVO -20 700`、`SERVO +60 700`、`SERVO -60 700` を実行する。"),
            ChecklistItem("中点ずれ、正方向、電源降下、異音、サーボ horn の干渉を肉眼と耳で確認する。"),
            ChecklistItem("commanded/measured angle を JSON または CSV へ記録し、`servo-trim` で候補値を計算する。候補値は採用済み値ではない。"),
        ),
    ),
    ChecklistSection(
        "ヘッド bring-up firmware",
        (
            ChecklistItem(
                "XIAO ESP32S3 Sense へ `xiao_camera_bringup` を書き込む。ESP-NOW key は `secrets.env` に入れ、commit しない。",
                (
                    "cd firmware/head",
                    "pio run -e xiao_camera_bringup -t upload --upload-port /dev/ttyACM1",
                    "pio device monitor -e xiao_camera_bringup --port /dev/ttyACM1 -b 115200",
                ),
            ),
            ChecklistItem("`CAMERA` で OV camera detect と QVGA JPEG capture を確認し、画像の向きを肉眼確認する。"),
            ChecklistItem("`ESPNOW 4000` を実行し、`tx_accepted`、`rx_valid`、MAC、channel を記録する。body responder 未実装なら未完了として残す。"),
        ),
    ),
    ChecklistSection(
        "production no-ToF firmware",
        (
            ChecklistItem(
                "bring-up が済んだら body へ `esp32-s3-devkitc-1-diff-notof` を書き込む。",
                (
                    "cd firmware/body",
                    "pio run -e esp32-s3-devkitc-1-diff-notof -t upload --upload-port /dev/ttyACM0",
                    "pio device monitor -e esp32-s3-devkitc-1-diff-notof --port /dev/ttyACM0 -b 115200",
                ),
            ),
            ChecklistItem("起動行 `tof safety disabled (1/18 no-ToF mode)` を確認する。"),
            ChecklistItem("`STATUS` で `tof_en=0`、`servo_ready=1`、`bound=0`、`servo_deg`、`pack_mv`、`drv_fault` を確認する。"),
        ),
    ),
    ChecklistSection(
        "yaw coupling と走行範囲",
        (
            ChecklistItem(
                "`YAWBENCH` を実行し、telemetry を保存する。",
                (
                    "python scripts/capture_yaw_bench.py --port /dev/ttyACM0 --output measurements/yawbench-$(date +%Y%m%d-%H%M%S).log",
                ),
            ),
            ChecklistItem("実測から `yaw_rate_to_wheel_delta` を決めた場合だけ定数を更新し、sync script と host test を再実行する。"),
            ChecklistItem("卓上で software travel bound の原点、0.15 m latch、`RESET` 後の再原点化を確認する。"),
            ChecklistItem("卓の寸法に合う半径と operator の `ESTOP` / `RESET` 手順を runbook へ記録する。"),
        ),
    ),
    ChecklistSection(
        "ログ解析と live demo",
        (
            ChecklistItem(
                "保存した body/head/production log を解析する。",
                (
                    "python scripts/bringup_preflight.py analyze body.log head.log status.log --strict --markdown measurements/preflight.md",
                ),
            ),
            ChecklistItem(
                "周囲が安全なことを確認して live demo runner を実行する。",
                (
                    "python scripts/aida_demo_runner.py --mode live --port /dev/ttyACM0 --baud 115200",
                ),
            ),
            ChecklistItem("dry-run/mock と同じコマンド順、telemetry、bound latch recovery を実機で比較する。"),
        ),
    ),
)


def render_checklist_text() -> str:
    lines = [
        "AIDA hardware arrival and pre-flight checklist",
        CONFIGURATION_NOTE,
        "All items are manual operator steps. Printing this checklist does not claim any item was done.",
        "",
    ]
    for section in CHECKLIST_SECTIONS:
        lines.append(section.title)
        for item in section.items:
            lines.append(f"  [ ] MANUAL {item.text}")
            for command in item.commands:
                lines.append(f"      $ {command}")
        lines.append("")
    return "\n".join(lines)


def render_checklist_markdown() -> str:
    lines = [
        "# AIDA hardware arrival and pre-flight checklist",
        "",
        CONFIGURATION_NOTE,
        "",
        "All items are manual operator steps. This checklist does not claim any item was done.",
        "",
    ]
    for section in CHECKLIST_SECTIONS:
        lines.extend([f"## {section.title}", ""])
        for item in section.items:
            lines.append(f"- [ ] **MANUAL** {item.text}")
            if item.commands:
                lines.append("")
                lines.append("  ```sh")
                lines.extend(f"  {command}" for command in item.commands)
                lines.append("  ```")
                lines.append("")
        lines.append("")
    return "\n".join(lines)


def run_capture(args: argparse.Namespace) -> int:
    if args.duration_s <= 0:
        raise InputError("capture duration must be positive")
    try:
        import serial
    except ImportError as error:
        raise InputError("pyserial is required for capture; analyze, servo-trim, and checklist do not require it") from error
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with serial.Serial(args.port, args.baud, timeout=0.05) as port, args.output.open("wb") as log:
            for command in args.send or []:
                data = command.encode("utf-8")
                if not data.endswith(b"\n"):
                    data += b"\n"
                port.write(data)
            deadline = time.monotonic() + args.duration_s
            byte_count = 0
            while time.monotonic() < deadline:
                waiting = getattr(port, "in_waiting", 0)
                chunk = port.read(waiting if waiting else 1)
                if chunk:
                    log.write(chunk)
                    byte_count += len(chunk)
            log.flush()
    except OSError as error:
        raise InputError(f"capture failed: {error}") from error
    print(f"captured {byte_count} bytes from {args.port} to {args.output}")
    if not args.send:
        print("read-only capture: no commands were sent")
    return 0


def run_analyze(args: argparse.Namespace) -> int:
    corpus = load_logs(args.logs)
    report = build_analysis_report(corpus, strict=args.strict)
    if args.markdown is not None:
        input_paths = {path.expanduser().resolve() for path in args.logs}
        markdown_path = args.markdown.expanduser().resolve()
        if markdown_path in input_paths:
            raise InputError("--markdown must not overwrite an input log")
        write_markdown(markdown_path, render_analysis_markdown(report))
    if args.json:
        payload = asdict(report)
        payload["summary"] = report.summary_counts()
        payload["exit_code"] = analysis_exit_code(report)
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(render_analysis_text(report), end="")
    return analysis_exit_code(report)


def run_servo_trim(args: argparse.Namespace) -> int:
    constants, observations = load_servo_observations(args.input)
    report = compute_servo_trim(constants, observations, residual_warn_deg=args.residual_warn_deg)
    if args.json:
        print(json.dumps(servo_trim_json(report), ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(render_servo_trim_text(report), end="")
    return 0


def run_checklist(args: argparse.Namespace) -> int:
    if args.markdown is not None:
        write_markdown(args.markdown, render_checklist_markdown())
    print(render_checklist_text(), end="")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze = subparsers.add_parser("analyze", help="analyze captured serial logs offline")
    analyze.add_argument("logs", type=Path, nargs="+", help="body, head, or production serial log files")
    analyze.add_argument("--json", action="store_true", help="print machine-readable JSON")
    analyze.add_argument("--markdown", type=Path, help="also write a Markdown report")
    analyze.add_argument("--strict", action="store_true", help="treat MISSING checks as exit-code failures")
    analyze.set_defaults(handler=run_analyze)

    trim = subparsers.add_parser("servo-trim", help="calculate neck servo trim constants from bench observations")
    trim.add_argument("input", type=Path, help="JSON or CSV observations")
    trim.add_argument("--json", action="store_true", help="print machine-readable JSON")
    trim.add_argument("--residual-warn-deg", type=float, default=3.0)
    trim.set_defaults(handler=run_servo_trim)

    checklist = subparsers.add_parser("checklist", help="print the manual hardware arrival checklist")
    checklist.add_argument("--markdown", type=Path, help="also write the checklist as Markdown")
    checklist.set_defaults(handler=run_checklist)

    capture = subparsers.add_parser("capture", help="capture serial output without sending commands by default")
    capture.add_argument("--port", required=True, help="serial port such as /dev/ttyACM0")
    capture.add_argument("--output", type=Path, required=True, help="output log path")
    capture.add_argument("--baud", type=int, default=115200)
    capture.add_argument("--duration-s", type=float, default=10.0)
    capture.add_argument(
        "--send",
        action="append",
        help="explicit command to send once at capture start; may be repeated; newline is added if absent",
    )
    capture.set_defaults(handler=run_capture)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except InputError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
