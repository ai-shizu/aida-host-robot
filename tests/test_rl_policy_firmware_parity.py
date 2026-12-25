from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import jax
import jax.numpy as jnp
import numpy as np
import pytest

from simulation.rl.env import ACTION_DIM, OBS_DIM, AidaRLEnv, EnvConfig
from simulation.rl.policy import deterministic_action

REPO_ROOT = Path(__file__).resolve().parents[1]
BODY_ROOT = REPO_ROOT / "firmware" / "body"
SIBLING_MJX_ROOT = Path(os.environ.get("AIDA_MJX_RL_ROOT", REPO_ROOT.parent / "aida-mjx-rl"))
SMOKE_HEADER_CANDIDATES = (
    REPO_ROOT / "results" / "mjx_rl" / "cloud_smoke" / "aida_policy.hpp",
    SIBLING_MJX_ROOT / "results" / "mjx_rl" / "cloud_smoke" / "aida_policy.hpp",
)
SMOKE_WEIGHTS_CANDIDATES = (
    REPO_ROOT / "results" / "mjx_rl" / "cloud_smoke" / "aida_policy_weights.npz",
    SIBLING_MJX_ROOT / "results" / "mjx_rl" / "cloud_smoke" / "aida_policy_weights.npz",
)

HARNESS_CPP = r'''
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>

#include "rl_policy_bridge.h"

int main() {
    using aida::body::rl::RlObservationInput;
    using aida::body::rl::buildRlObservation;
    using aida::body::rl::kActionDim;
    using aida::body::rl::kObsDim;

    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) {
            continue;
        }
        std::istringstream stream(line);
        float values[28] = {};
        for (float& value : values) {
            if (!(stream >> value)) {
                std::cerr << "bad input\n";
                return 2;
            }
        }
        RlObservationInput input;
        input.goal_x_m = values[0];
        input.goal_y_m = values[1];
        input.shell_x_m = values[2];
        input.shell_y_m = values[3];
        input.robot_yaw_rad = values[4];
        input.goal_yaw_rad = values[5];
        input.shell_vel_world_x_m_s = values[6];
        input.shell_vel_world_y_m_s = values[7];
        input.chassis_yaw_rate_rad_s = values[8];
        input.chassis_z_world_x = values[9];
        input.chassis_z_world_y = values[10];
        input.chassis_z_world_z = values[11];
        input.head_mast_offset_world_x_m = values[12];
        input.head_mast_offset_world_y_m = values[13];
        input.head_yaw_cmd_rad = values[14];
        input.head_yaw_rad = values[15];
        input.head_yaw_rate_rad_s = values[16];
        input.wheel_left_rad_s = values[17];
        input.wheel_right_rad_s = values[18];
        input.mast_yaw_joint_pos_rad = values[19];
        input.mast_yaw_joint_vel_rad_s = values[20];
        input.prev_action[0] = values[21];
        input.prev_action[1] = values[22];
        input.prev_action[2] = values[23];
        input.smoothed_yaw_action = values[24];
        input.magnet_normal_force_n = values[25];
        input.magnet_gap_m = values[26];
        input.target_cruise_speed_m_s = values[27];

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


def _yaw_from_matrix(matrix: np.ndarray) -> float:
    return float(np.arctan2(matrix[1, 0], matrix[0, 0]))


def _firmware_input(env: AidaRLEnv, state) -> np.ndarray:
    data = state.data
    qpos = np.asarray(data.qpos)
    qvel = np.asarray(data.qvel)
    chassis_r = np.asarray(data.xmat[env.bodies["chassis"]])
    head_r = np.asarray(data.xmat[env.bodies["head"]])
    mast_anchor, head_face, _lateral, gap, normal_force, _restoring = env.magnet_metrics(data, state.params)
    offset = np.asarray(head_face - mast_anchor)[:2]
    shell_pos = qpos[env.qposadr["shell_free"] : env.qposadr["shell_free"] + 2]
    shell_vel = qvel[env.qveladr["shell_free"] : env.qveladr["shell_free"] + 2]
    goal_pos = np.asarray(state.goal_pos)
    prev_action = np.asarray(state.prev_action)
    z_axis = chassis_r[:, 2]
    values = [
        goal_pos[0],
        goal_pos[1],
        shell_pos[0],
        shell_pos[1],
        _yaw_from_matrix(chassis_r),
        float(state.goal_yaw),
        shell_vel[0],
        shell_vel[1],
        qvel[env.qveladr["chassis_free"] + 5],
        z_axis[0],
        z_axis[1],
        z_axis[2],
        offset[0],
        offset[1],
        float(state.head_yaw_cmd),
        _yaw_from_matrix(head_r),
        qvel[env.qveladr["head_free"] + 5],
        qvel[env.qveladr["wheel_left_spin"]],
        qvel[env.qveladr["wheel_right_spin"]],
        qpos[env.qposadr["mast_yaw"]],
        qvel[env.qveladr["mast_yaw"]],
        prev_action[0],
        prev_action[1],
        prev_action[2],
        float(state.smoothed_action[2]),
        float(normal_force),
        float(gap),
        float(state.target_cruise_speed),
    ]
    return np.asarray(values, dtype=np.float32)


@pytest.fixture(scope="module")
def rl_states() -> list[tuple[AidaRLEnv, object, np.ndarray]]:
    env = AidaRLEnv(EnvConfig(max_episode_steps=30))
    cases: list[tuple[AidaRLEnv, object, np.ndarray]] = []
    actions = (
        jnp.zeros(ACTION_DIM, dtype=jnp.float32),
        jnp.asarray([0.35, -0.20, 0.55], dtype=jnp.float32),
    )
    for seed in (0, 1):
        state, _noisy_obs = env.reset(jax.random.key(seed))
        cases.append((env, state, _firmware_input(env, state)))
        for action in actions:
            state, _noisy_obs, _reward, _done, _info = env.step(state, action)
            cases.append((env, state, _firmware_input(env, state)))
    return cases


@pytest.fixture(scope="module")
def harnesses(tmp_path_factory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("rl_policy_parity")
    built = {
        "placeholder": _compile_harness(root, "placeholder_harness", BODY_ROOT / "rl_policy" / "aida_policy.hpp"),
    }
    smoke_header = _first_existing(SMOKE_HEADER_CANDIDATES)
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


def _zero_policy_params() -> dict[str, jax.Array]:
    return {
        "w1": jnp.zeros((OBS_DIM, 64), dtype=jnp.float32),
        "b1": jnp.zeros((64,), dtype=jnp.float32),
        "w2": jnp.zeros((64, 64), dtype=jnp.float32),
        "b2": jnp.zeros((64,), dtype=jnp.float32),
        "wa": jnp.zeros((64, ACTION_DIM), dtype=jnp.float32),
        "ba": jnp.zeros((ACTION_DIM,), dtype=jnp.float32),
        "wv": jnp.zeros((64, 1), dtype=jnp.float32),
        "bv": jnp.zeros((1,), dtype=jnp.float32),
    }


def _smoke_policy_params() -> dict[str, jax.Array]:
    weights_path = _first_existing(SMOKE_WEIGHTS_CANDIDATES)
    if weights_path is None:
        pytest.skip("cloud_smoke aida_policy_weights.npz is not available")
    with np.load(weights_path) as weights:
        return {key: jnp.asarray(weights[key]) for key in weights.files}


def _python_actions(params: dict[str, jax.Array], observations: np.ndarray) -> np.ndarray:
    return np.asarray(
        [np.asarray(deterministic_action(params, jnp.asarray(row, dtype=jnp.float32))) for row in observations],
        dtype=np.float32,
    )


def test_firmware_observation_matches_mjx_environment(rl_states, harnesses) -> None:
    inputs = [case_input for _env, _state, case_input in rl_states]
    result = _run_harness(harnesses["placeholder"], inputs)
    cpp_observations = result[:, :OBS_DIM]
    python_observations = np.asarray(
        [np.asarray(env.observation(state)) for env, state, _case_input in rl_states],
        dtype=np.float32,
    )
    np.testing.assert_allclose(cpp_observations, python_observations, rtol=0.0, atol=1e-5)
    np.testing.assert_allclose(cpp_observations[:, 25], python_observations[:, 25], rtol=0.0, atol=1e-7)


def test_placeholder_cpp_policy_matches_python_deterministic_action(rl_states, harnesses) -> None:
    inputs = [case_input for _env, _state, case_input in rl_states]
    result = _run_harness(harnesses["placeholder"], inputs)
    python_observations = np.asarray(
        [np.asarray(env.observation(state)) for env, state, _case_input in rl_states],
        dtype=np.float32,
    )
    expected = _python_actions(_zero_policy_params(), python_observations)
    np.testing.assert_allclose(result[:, OBS_DIM:], expected, rtol=0.0, atol=1e-5)


def test_smoke_cpp_policy_matches_python_deterministic_action(rl_states, harnesses) -> None:
    if "smoke" not in harnesses:
        pytest.skip("cloud_smoke aida_policy.hpp is not available")
    inputs = [case_input for _env, _state, case_input in rl_states]
    result = _run_harness(harnesses["smoke"], inputs)
    python_observations = np.asarray(
        [np.asarray(env.observation(state)) for env, state, _case_input in rl_states],
        dtype=np.float32,
    )
    expected = _python_actions(_smoke_policy_params(), python_observations)
    np.testing.assert_allclose(result[:, OBS_DIM:], expected, rtol=0.0, atol=1e-5)
