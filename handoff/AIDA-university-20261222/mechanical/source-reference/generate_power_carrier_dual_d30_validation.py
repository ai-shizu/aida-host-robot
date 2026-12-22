#!/usr/bin/env python3
"""Generate the validation-only asymmetric dual-D30 power-carrier CAD package."""

import sys
from dataclasses import replace

from generate_diff_drive_unit import (
    OUT,
    POWER_CARRIER_LAYOUT_DUAL_D30,
    P,
)
from generate_diff_drive_unit import main as generate_diff_drive_unit

VARIANT_OUTPUT_DIR = OUT / "power_carrier_dual_d30_validation"
VARIANT_RENDER_PREFIX = "aida_diff_drive_unit_dual_d30_validation"


def variant_params():
    return replace(
        P,
        power_carrier_layout=POWER_CARRIER_LAYOUT_DUAL_D30,
        power_carrier_width=59.5,
        power_carrier_x_center=0.75,
    )


def main():
    generate_diff_drive_unit(
        variant_params(),
        output_dir=VARIANT_OUTPUT_DIR,
        write_notes=False,
        render_prefix=VARIANT_RENDER_PREFIX,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
