from __future__ import annotations

import numpy as np
import pytest

from scripts.calibrate_pitch_encoder_fusion import calibrate


def test_calibration_recovers_displacement_coefficients(tmp_path) -> None:
    time_s = np.arange(0.0, 12.0, 0.005)
    start = np.searchsorted(time_s, 10.0)
    encoder_x = np.zeros_like(time_s)
    pitch = np.zeros_like(time_s)
    ramp = np.clip((time_s - 10.0) * 0.01, 0.0, 0.02)
    encoder_x[start:] = ramp[start:] * 0.5 + 0.0004 * np.sin(5.0 * time_s[start:])
    attitude_term = ramp * 0.8 + 0.0004 * np.cos(3.0 * time_s)
    pitch[start:] = -attitude_term[start:] / 0.075
    truth_x = 0.6 * encoder_x + 0.9 * (0.075 * pitch)
    truth_y = 0.001 * np.sin(2.0 * time_s)
    roll = -truth_y / 0.075
    path = tmp_path / "synthetic_trajectory.npz"
    np.savez(
        path,
        time_s=time_s,
        shell_xyz_m=np.column_stack([truth_x, truth_y, np.zeros_like(time_s)]),
        estimated_xy_m=np.column_stack([encoder_x, np.zeros_like(time_s)]),
        estimated_roll_pitch_rad=np.column_stack([roll, pitch]),
        head_detached=np.zeros(len(time_s), dtype=bool),
    )

    result = calibrate([path], operation_start_s=10.0, sphere_radius_m=0.075)

    assert result["encoder_coefficient"] == pytest.approx(0.6, abs=1e-8)
    assert result["pitch_coefficient"] == pytest.approx(0.9, abs=1e-8)
    assert result["mean_fused_position_rmse_mm"] == pytest.approx(0.0, abs=1e-8)
    assert result["mean_encoder_position_rmse_mm"] > 1.0
    assert result["roll_lateral_per_trajectory"][0]["roll_lateral_rmse_mm"] == pytest.approx(0.0)
