#!/usr/bin/env python3
"""Convert body firmware serial telemetry lines to CSV."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from simulation.drive3d.run_log import parse_telemetry_lines, telemetry_fieldnames  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--sample-period-s", type=float, default=0.1)
    args = parser.parse_args()
    rows = parse_telemetry_lines(args.input.read_text().splitlines(), args.sample_period_s)
    if not rows:
        raise SystemExit("no body telemetry lines found")
    names = telemetry_fieldnames(rows)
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
