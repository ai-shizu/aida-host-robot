from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from simulation.diff_drive_stability import StabilityParameters
from simulation.drive3d.config import DEFAULT_PARAMETERS
from simulation.drive_architectures import ActuatorGeometry, MagneticCoupling, production_plant_params
from simulation.model import (
    PRODUCTION_DIFF_TRACK_WIDTH_M,
    PRODUCTION_DIFF_WHEEL_RADIUS_M,
    PRODUCTION_DIFF_WHEEL_STAGGER_M,
    PRODUCTION_HEAD_MASS_G,
    PRODUCTION_HEAD_MASS_KG,
    PhysicalParameters,
)
from simulation.yaw_coupling import default_yaw_parameters

ROOT = Path(__file__).resolve().parents[1]


def test_simulation_head_mass_matches_production_cad_validation() -> None:
    validation = json.loads((ROOT / "cad" / "output" / "head_validation.json").read_text(encoding="utf-8"))
    cad_mass_g = validation["total_mass_estimate_g"]

    assert PRODUCTION_HEAD_MASS_G == pytest.approx(cad_mass_g)
    assert PhysicalParameters().payload_mass_kg == pytest.approx(PRODUCTION_HEAD_MASS_KG)
    assert StabilityParameters().head_mass_kg == pytest.approx(PRODUCTION_HEAD_MASS_KG)
    assert MagneticCoupling().head_mass_kg == pytest.approx(PRODUCTION_HEAD_MASS_KG)
    assert DEFAULT_PARAMETERS.head_mass_kg == pytest.approx(PRODUCTION_HEAD_MASS_KG)


def test_architecture_comparison_uses_production_diff_mass_properties() -> None:
    plant = production_plant_params()
    screening = StabilityParameters()

    assert plant.internal_mass_kg == pytest.approx(screening.internal_mass_kg)
    assert plant.com_offset_m == pytest.approx(screening.com_offset_m)
    assert plant.internal_inertia_kgm2 == pytest.approx(screening.internal_inertia_kgm2)


def test_differential_drive_wheel_radius_matches_production_purchase() -> None:
    assert PRODUCTION_DIFF_WHEEL_RADIUS_M == pytest.approx(0.016)
    assert StabilityParameters().wheel_radius_m == pytest.approx(PRODUCTION_DIFF_WHEEL_RADIUS_M)
    assert ActuatorGeometry().diff_wheel_radius_m == pytest.approx(PRODUCTION_DIFF_WHEEL_RADIUS_M)
    assert default_yaw_parameters().wheel_radius_m == pytest.approx(PRODUCTION_DIFF_WHEEL_RADIUS_M)
    assert ActuatorGeometry().diff_track_width_m == pytest.approx(PRODUCTION_DIFF_TRACK_WIDTH_M)
    assert default_yaw_parameters().track_width_m == pytest.approx(PRODUCTION_DIFF_TRACK_WIDTH_M)
    assert default_yaw_parameters().total_mass_kg == pytest.approx(
        0.22 + StabilityParameters().internal_mass_kg + PRODUCTION_HEAD_MASS_KG
    )


def test_differential_wheel_contact_geometry_matches_viewer_model() -> None:
    viewer = (ROOT / "viewer" / "mechanisms-model.js").read_text(encoding="utf-8")
    half_track_mm = float(re.search(r"halfTrack:\s*([0-9.]+)", viewer).group(1))
    stagger_mm = float(re.search(r"stagger:\s*([0-9.]+)", viewer).group(1))

    assert PRODUCTION_DIFF_TRACK_WIDTH_M == pytest.approx(half_track_mm / 500.0)
    assert PRODUCTION_DIFF_WHEEL_STAGGER_M == pytest.approx(stagger_mm / 1000.0)


def test_yaw_servo_angle_limit_matches_body_bringup_clamp() -> None:
    config = (ROOT / "firmware" / "body" / "esp32" / "bringup_config.h").read_text(encoding="utf-8")
    min_angle = float(re.search(r"kNeckServoMinAngleDeg\s*=\s*(-?[0-9.]+)f?", config).group(1))
    max_angle = float(re.search(r"kNeckServoMaxAngleDeg\s*=\s*(-?[0-9.]+)f?", config).group(1))

    assert min_angle == pytest.approx(-max_angle)
    assert StabilityParameters().yaw_servo_angle_limit_rad == pytest.approx(math.radians(max_angle))
