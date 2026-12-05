#!/usr/bin/env python3
"""Convert body firmware serial telemetry lines to CSV."""

from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

PAIR = re.compile(r"([A-Za-z_]+)=([^\s]+)")
ARRAY_KEYS = {"ref_v", "est_v", "duty", "target_w", "meas_w", "tilt"}
SCALAR_KEYS = ["state", "time_ms", "yaw_rate", "slip", "tof", "brake"]


def parse_line(line: str, time_s: float) -> dict[str, str] | None:
    pairs = dict(PAIR.findall(line))
    if "state" not in pairs:
        return None
    row = {"time_s": f"{time_s:.3f}"}
    for key in SCALAR_KEYS:
        row[key] = pairs.get(key, "")
    if row["time_ms"]:
        row["time_s"] = f"{float(row['time_ms']) * 0.001:.3f}"
    for key in sorted(ARRAY_KEYS):
        if key not in pairs:
            continue
        values = pairs[key].split(",")
        if key in {"ref_v", "est_v", "tilt"}:
            names = ["x", "y"] if key != "tilt" else ["pitch", "roll"]
        else:
            names = [str(index) for index in range(len(values))]
        for name, value in zip(names, values, strict=False):
            row[f"{key}_{name}"] = value
    return row


def parse_lines(lines: list[str], sample_period_s: float) -> list[dict[str, str]]:
    rows = []
    for line in lines:
        row = parse_line(line.strip(), len(rows) * sample_period_s)
        if row is not None:
            rows.append(row)
    return rows


def fieldnames(rows: list[dict[str, str]]) -> list[str]:
    names = ["time_s", *SCALAR_KEYS]
    for row in rows:
        for key in row:
            if key not in names:
                names.append(key)
    return names


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--sample-period-s", type=float, default=0.1)
    args = parser.parse_args()
    rows = parse_lines(args.input.read_text().splitlines(), args.sample_period_s)
    if not rows:
        raise SystemExit("no body telemetry lines found")
    names = fieldnames(rows)
    if args.output:
        handle = args.output.open("w", newline="")
        close = True
    else:
        handle = sys.stdout
        close = False
    try:
        writer = csv.DictWriter(handle, fieldnames=names)
        writer.writeheader()
        writer.writerows(rows)
    finally:
        if close:
            handle.close()


if __name__ == "__main__":
    main()
