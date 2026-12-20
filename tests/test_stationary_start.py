from __future__ import annotations

import mujoco
import numpy as np
import pytest

import simulation.drive3d.runtime as drive3d_runtime
from scripts.compare_stationary_start import stationary_metrics
from simulation.drive3d.config import DEFAULT_PARAMETERS
from simulation.drive3d.mjcf import generate_mjcf
from simulation.drive3d.runtime import Drive3DSimulator


def test_control_off_model_omits_wheel_velocity_actuators() -> None:
    enabled = DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2")
    disabled = DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2", wheel_motor_actuators_enabled=False)

    assert mujoco.MjModel.from_xml_string(generate_mjcf(enabled)).nu == 2
    assert mujoco.MjModel.from_xml_string(generate_mjcf(disabled)).nu == 0


def test_control_off_runtime_never_applies_firmware_motor_output(monkeypatch: pytest.MonkeyPatch) -> None:
    control_shapes = []

    class FakeBridge:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def __enter__(self) -> FakeBridge:
            return self

        def __exit__(self, *_args: object) -> None:
            pass

        def reset(self) -> None:
            pass

        def set_velocity(self, _x: float, _y: float) -> None:
            pass

        def set_velocity_yaw(self, _x: float, _y: float, _yaw_rate_dps: float) -> None:
            pass

        def update(self, *_args: object) -> np.ndarray:
            output = np.zeros(27, dtype=np.float32)
            output[4:6] = 1.0
            return output

    class RecordingSimulator(Drive3DSimulator):
        def step_physics(self, control: np.ndarray, *args: object, **kwargs: object) -> int:
            control_shapes.append(control.shape)
            return super().step_physics(control, *args, **kwargs)

    monkeypatch.setattr(drive3d_runtime, "BodyControllerBridge", FakeBridge)
    params = DEFAULT_PARAMETERS.with_overrides(
        drive_layout="differential2",
        traction_effectiveness=0.0,
        inner_bead_count=64,
        settle_time_s=0.0,
        wheel_motor_actuators_enabled=False,
    )
    RecordingSimulator(params, seed=0).run(0.02, velocity_command_xy=(1.0, 0.0))

    assert control_shapes
    assert all(shape == (0,) for shape in control_shapes)


def test_stationary_metrics_separate_motion_and_measurement_error() -> None:
    time_s = np.arange(5, dtype=float)
    shell_xyz = np.zeros((5, 3))
    shell_xyz[:, 0] = [0.0, 0.0, 0.0, 0.0005, 0.0010]
    shell_xyz[:, 1] = [0.0, 0.0, 0.0, -0.0005, -0.0010]
    estimated_xy = np.zeros((5, 2))
    estimated_xy[:, 0] = [0.0, 0.0, 0.0, 0.0007, 0.0015]
    estimated_xy[:, 1] = [0.0, 0.0, 0.0, -0.0004, -0.0008]
    arrays = {
        "time_s": time_s,
        "shell_xyz_m": shell_xyz,
        "estimated_xy_m": estimated_xy,
        "estimated_roll_pitch_rad": np.zeros((5, 2)),
        "roll_pitch_rad": np.zeros((5, 2)),
        "shell_velocity_xy_m_s": np.zeros((5, 2)),
        "head_detached": np.zeros(5, dtype=bool),
        "head_lateral_m": np.zeros(5),
        "motor_duty": np.zeros((5, 4)),
        "target_wheel_speed_rad_s": np.zeros((5, 4)),
        "command_normalized_xy": np.zeros((5, 2)),
    }

    metrics = stationary_metrics(arrays, 2.0)

    assert metrics["operation_final_xy_mm"] == pytest.approx(np.sqrt(2.0))
    assert metrics["final_encoder_xy_mm"] == pytest.approx(1.7)
    assert metrics["final_measurement_error_xy_mm"] == pytest.approx(np.sqrt(0.5**2 + 0.2**2))
    assert metrics["startup_net_displacement_mm"] == pytest.approx(0.0)
    assert metrics["head_retained"] is True

    detached_arrays = dict(arrays)
    detached_arrays["head_detached"] = np.array([False, False, False, False, True])
    detached_estimated_xy = estimated_xy.copy()
    detached_estimated_xy[-1] = [0.010, 0.010]
    detached_arrays["estimated_xy_m"] = detached_estimated_xy
    detached_metrics = stationary_metrics(detached_arrays, 2.0)
    assert detached_metrics["final_measurement_error_xy_mm"] == pytest.approx(np.sqrt(9.0**2 + 11.0**2))
    assert detached_metrics["max_measurement_error_xy_mm"] == pytest.approx(np.sqrt(0.2**2 + 0.1**2))
    assert detached_metrics["attached_final_measurement_error_xy_mm"] == pytest.approx(np.sqrt(0.2**2 + 0.1**2))

    early_detached_arrays = dict(arrays)
    early_detached_arrays["head_detached"] = np.array([False, True, True, True, True])
    early_detached_metrics = stationary_metrics(early_detached_arrays, 2.0)
    assert early_detached_metrics["max_measurement_error_xy_mm"] is None
    assert early_detached_metrics["max_abs_fusion_error_x_mm"] is None
    assert early_detached_metrics["max_abs_pitch_error_x_mm"] is None
    assert early_detached_metrics["max_abs_estimated_roll_error_deg"] is None
    assert early_detached_metrics["attached_final_measurement_error_xy_mm"] == pytest.approx(0.0)
