from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import jax
import jax.numpy as jnp
import numpy as np
import pytest

from simulation.rl.env import ACTION_DIM, OBS_DIM, AidaRLEnv, EnvConfig
from simulation.rl.policy import OBS_SCALES, deterministic_action

REPO_ROOT = Path(__file__).resolve().parents[1]
BODY_ROOT = REPO_ROOT / "firmware" / "body"
FIRMWARE_HEADER = BODY_ROOT / "rl_policy" / "aida_policy.hpp"
SIBLING_MJX_ROOT = Path(os.environ.get("AIDA_MJX_RL_ROOT", REPO_ROOT.parent / "aida-mjx-rl"))
SMOKE_HEADER_CANDIDATES = (
    REPO_ROOT / "results" / "mjx_rl" / "cloud_smoke" / "aida_policy.hpp",
    SIBLING_MJX_ROOT / "results" / "mjx_rl" / "cloud_smoke" / "aida_policy.hpp",
)
SMOKE_WEIGHTS_CANDIDATES = (
    REPO_ROOT / "results" / "mjx_rl" / "cloud_smoke" / "aida_policy_weights.npz",
    SIBLING_MJX_ROOT / "results" / "mjx_rl" / "cloud_smoke" / "aida_policy_weights.npz",
)

# Each input line is one environment state.  Column 0 marks reset.  For reset
# rows the harness zeroes odometry and does not integrate.  For step rows it
# integrates that row's wheel/gyro sample once before building the observation,
# matching both the MJX step convention and the firmware 10 ms update.
HARNESS_CPP = r'''
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>

#include "rl_policy_bridge.h"

int main() {
    using aida::body::rl::RlObservationInput;
    using aida::body::rl::RlOdometry;
    using aida::body::rl::buildRlObservation;
    using aida::body::rl::integrateRlOdometry;
    using aida::body::rl::kActionDim;
    using aida::body::rl::kObsDim;
    using aida::body::rl::resetRlOdometry;

    RlOdometry odometry;
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) {
            continue;
        }
        std::istringstream stream(line);
        // 20 legacy columns plus an optional 21st head-yaw command (default 0).
        float values[21] = {};
        for (int column = 0; column < 20; ++column) {
            if (!(stream >> values[column])) {
                std::cerr << "bad input\n";
                return 2;
            }
        }
        stream >> values[20];
        if (values[0] > 0.5f) {
            resetRlOdometry(odometry);
        } else {
            integrateRlOdometry(odometry, values[4], values[5], values[8], 0.01f);
        }

        RlObservationInput input;
        input.goal_x_m = values[1];
        input.goal_y_m = values[2];
        input.goal_yaw_rad = values[3];
        input.wheel_left_rad_s = values[4];
        input.wheel_right_rad_s = values[5];
        input.imu_gyro_x_rad_s = values[6];
        input.imu_gyro_y_rad_s = values[7];
        input.imu_gyro_z_rad_s = values[8];
        input.roll_rad = values[9];
        input.pitch_rad = values[10];
        input.imu_accel_x_m_s2 = values[11];
        input.imu_accel_y_m_s2 = values[12];
        input.imu_accel_z_m_s2 = values[13];
        input.modeled_yaw_servo_angle_rad = values[14];
        input.modeled_yaw_servo_rate_rad_s = values[15];
        input.prev_action[0] = values[16];
        input.prev_action[1] = values[17];
        input.prev_action[2] = values[18];
        input.target_cruise_speed_m_s = values[19];
        input.head_yaw_cmd_rad = values[20];
        input.odom_x_m = odometry.x_m;
        input.odom_y_m = odometry.y_m;
        input.odom_yaw_rad = odometry.yaw_rad;

        float obs[kObsDim] = {};
        float action[kActionDim] = {};
        buildRlObservation(input, obs);
        aida_policy_infer(obs, action);
        std::cout << std::setprecision(9);
        for (std::size_t index = 0; index < kObsDim; ++index) {
            if (index != 0) std::cout << ' ';
            std::cout << obs[index];
        }
        for (std::size_t index = 0; index < kActionDim; ++index) {
            std::cout << ' ' << action[index];
        }
        std::cout << '\n';
    }
    return 0;
}
'''


def _first_existing(candidates: tuple[Path, ...]) -> Path | None:
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _compile_harness(root: Path, name: str, policy_header: Path) -> Path:
    compiler = shutil.which("g++")
    if compiler is None:
        pytest.skip("g++ is required for firmware parity tests")
    include_dir = root / f"{name}_include"
    include_dir.mkdir(parents=True)
    shutil.copyfile(policy_header, include_dir / "aida_policy.hpp")
    source = root / f"{name}.cpp"
    source.write_text(HARNESS_CPP)
    binary = root / name
    command = [
        compiler,
        "-std=c++17",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic",
        "-I",
        str(include_dir),
        "-I",
        str(BODY_ROOT / "core"),
        "-I",
        str(BODY_ROOT / "rl_policy"),
        str(BODY_ROOT / "core" / "rl_policy_bridge.cpp"),
        str(source),
        "-o",
        str(binary),
    ]
    completed = subprocess.run(command, check=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    return binary


def _firmware_input(env: AidaRLEnv, state, reset_row: bool) -> np.ndarray:
    """Noise-free onboard quantities for one post-reset/post-step env state."""
    data = state.data
    qvel = np.asarray(data.qvel)
    chassis_r = np.asarray(data.xmat[env.bodies["chassis"]])
    z_axis = chassis_r[:, 2]
    roll = float(np.arctan2(z_axis[1], z_axis[2]))
    pitch = float(np.arctan2(-z_axis[0], np.sqrt(z_axis[1] * z_axis[1] + z_axis[2] * z_axis[2])))
    adr = env.qveladr["chassis_free"]
    gyro = qvel[adr + 3 : adr + 6]
    accel = np.asarray(state.measured_accel_body)
    prev_action = np.asarray(state.prev_action)
    values = [
        1.0 if reset_row else 0.0,
        float(state.goal_pos[0]),
        float(state.goal_pos[1]),
        float(state.goal_yaw),
        qvel[env.qveladr["wheel_left_spin"]],
        qvel[env.qveladr["wheel_right_spin"]],
        gyro[0],
        gyro[1],
        gyro[2],
        roll,
        pitch,
        accel[0],
        accel[1],
        accel[2],
        float(state.modeled_yaw_servo_angle),
        float((state.modeled_yaw_servo_angle - state.prev_modeled_yaw_servo_angle) / env.config.control_dt_s),
        prev_action[0],
        prev_action[1],
        prev_action[2],
        float(state.target_cruise_speed),
        float(state.head_yaw_cmd),
    ]
    return np.asarray(values, dtype=np.float32)


@pytest.fixture(scope="module")
def rl_states() -> list[tuple[AidaRLEnv, object, np.ndarray]]:
    env = AidaRLEnv(EnvConfig(max_episode_steps=30))
    cases: list[tuple[AidaRLEnv, object, np.ndarray]] = []
    actions = (
        jnp.zeros(ACTION_DIM, dtype=jnp.float32),
        jnp.asarray([0.35, -0.20, 0.55], dtype=jnp.float32),
        jnp.asarray([-0.15, 0.25, -0.45], dtype=jnp.float32),
    )
    for seed in (0, 1):
        state, _noisy_obs = env.reset(jax.random.key(seed))
        cases.append((env, state, _firmware_input(env, state, reset_row=True)))
        for action in actions:
            state, _noisy_obs, _reward, _done, _info = env.step(state, action)
            cases.append((env, state, _firmware_input(env, state, reset_row=False)))
    return cases


def _valid_smoke_header() -> Path | None:
    header = _first_existing(SMOKE_HEADER_CANDIDATES)
    if header is None:
        return None
    try:
        text = header.read_text()
        if "AIDA_POLICY_OBS_DIM = 26" not in text:
            return None
        # Same dimension is not enough: the pre-onboard oracle 26-slot export
        # also has OBS_DIM 26.  Require the current onboard scale layout.
        match = re.search(r"AIDA_POLICY_OBS_SCALE\[\d+\] = \{([^}]*)\}", text)
        if match is None:
            return None
        scales = np.fromstring(match.group(1).replace("f", ""), sep=",", dtype=np.float32)
        if scales.shape != (OBS_DIM,) or not np.allclose(scales, np.asarray(OBS_SCALES), rtol=0, atol=1e-6):
            return None
    except OSError:
        return None
    return header


@pytest.fixture(scope="module")
def harnesses(tmp_path_factory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("rl_policy_parity")
    built = {
        "firmware": _compile_harness(root, "firmware_harness", FIRMWARE_HEADER),
    }
    smoke_header = _valid_smoke_header()
    if smoke_header is not None:
        built["smoke"] = _compile_harness(root, "smoke_harness", smoke_header)
    return built


def _run_harness(binary: Path, inputs: list[np.ndarray]) -> np.ndarray:
    payload = "".join(" ".join(f"{float(value):.9e}" for value in row) + "\n" for row in inputs)
    completed = subprocess.run([str(binary)], input=payload, check=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    rows = [[float(value) for value in line.split()] for line in completed.stdout.splitlines() if line.strip()]
    result = np.asarray(rows, dtype=np.float32)
    assert result.shape == (len(inputs), OBS_DIM + ACTION_DIM)
    return result


def _firmware_policy_params() -> dict[str, jax.Array]:
    # The generated header carries the actor weights. The critic is unused at inference.
    arrays = {
        name.lower(): jnp.asarray(np.fromstring(values.replace("f", ""), sep=",", dtype=np.float32))
        for name, values in re.findall(r"AIDA_POLICY_(\w+)\[\d+\] = \{([^}]+)\}", FIRMWARE_HEADER.read_text())
    }
    hidden = arrays["b1"].size
    return {
        "w1": arrays["w1"].reshape(OBS_DIM, hidden),
        "b1": arrays["b1"],
        "w2": arrays["w2"].reshape(hidden, hidden),
        "b2": arrays["b2"],
        "wa": arrays["wa"].reshape(hidden, ACTION_DIM),
        "ba": arrays["ba"],
        "wv": jnp.zeros((hidden, 1), dtype=jnp.float32),
        "bv": jnp.zeros((1,), dtype=jnp.float32),
    }


def _smoke_policy_params() -> dict[str, jax.Array]:
    weights_path = _first_existing(SMOKE_WEIGHTS_CANDIDATES)
    if weights_path is None or _valid_smoke_header() is None:
        pytest.skip("26-dim cloud_smoke policy artifacts are not available")
    with np.load(weights_path) as weights:
        return {key: jnp.asarray(weights[key]) for key in weights.files}


def _python_actions(params: dict[str, jax.Array], observations: np.ndarray) -> np.ndarray:
    return np.asarray(
        [np.asarray(deterministic_action(params, jnp.asarray(row, dtype=jnp.float32))) for row in observations],
        dtype=np.float32,
    )


def test_firmware_observation_matches_mjx_environment(rl_states, harnesses) -> None:
    inputs = [case_input for _env, _state, case_input in rl_states]
    result = _run_harness(harnesses["firmware"], inputs)
    cpp_observations = result[:, :OBS_DIM]
    python_observations = np.asarray(
        [np.asarray(env.observation(state)) for env, state, _case_input in rl_states],
        dtype=np.float32,
    )
    np.testing.assert_allclose(cpp_observations, python_observations, rtol=0.0, atol=1e-5)
    # Explicitly guard the integrated odometry-dependent slots as well as the
    # complete vector: reset rows are zero-odometry and step rows integrate once.
    np.testing.assert_allclose(cpp_observations[:, 0:7], python_observations[:, 0:7], rtol=0.0, atol=1e-6)


def test_firmware_cpp_policy_matches_python_deterministic_action(rl_states, harnesses) -> None:
    inputs = [case_input for _env, _state, case_input in rl_states]
    result = _run_harness(harnesses["firmware"], inputs)
    python_observations = np.asarray(
        [np.asarray(env.observation(state)) for env, state, _case_input in rl_states],
        dtype=np.float32,
    )
    expected = _python_actions(_firmware_policy_params(), python_observations)
    np.testing.assert_allclose(result[:, OBS_DIM:], expected, rtol=0.0, atol=1e-5)


def test_smoke_cpp_policy_matches_python_deterministic_action(rl_states, harnesses) -> None:
    if "smoke" not in harnesses:
        pytest.skip("26-dim cloud_smoke aida_policy.hpp is not available")
    inputs = [case_input for _env, _state, case_input in rl_states]
    result = _run_harness(harnesses["smoke"], inputs)
    python_observations = np.asarray(
        [np.asarray(env.observation(state)) for env, state, _case_input in rl_states],
        dtype=np.float32,
    )
    expected = _python_actions(_smoke_policy_params(), python_observations)
    np.testing.assert_allclose(result[:, OBS_DIM:], expected, rtol=0.0, atol=1e-5)
