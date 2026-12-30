from __future__ import annotations

import io
import json
import math
import os
import pickle
import subprocess
from copy import deepcopy

import jax
import jax.numpy as jnp
import numpy as np
import pytest

import scripts.eval_run_on_v4 as eval_run
from scripts.eval_run_on_v4 import (
    PolicyArtifact,
    PolicyResolutionError,
    PolicySelection,
    action_equal,
    choose_unique_artifact,
    comparison_markdown,
    load_npz_bytes,
    load_pkl_bytes,
    load_run16_policy,
    parse_hpp,
    resolve_local_path,
    scoped_policy_paths,
    validate_artifact,
)
from simulation.rl.env import AidaRLEnv, EnvConfig
from simulation.rl.evaluate import evaluate_scenario, scenario_specs
from simulation.rl.policy import OBS_SCALES, advance_recurrent, pack_recurrent, policy_mean_value


def valid_params(hidden: int = 2, units: int | None = None) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(7)
    params = {
        "w1": rng.normal(0.0, 0.05, size=(26, hidden)).astype(np.float32),
        "b1": rng.normal(0.0, 0.01, size=(hidden,)).astype(np.float32),
        "w2": rng.normal(0.0, 0.05, size=(hidden, hidden)).astype(np.float32),
        "b2": rng.normal(0.0, 0.01, size=(hidden,)).astype(np.float32),
        "wa": rng.normal(0.0, 0.05, size=(hidden, 3)).astype(np.float32),
        "ba": rng.normal(0.0, 0.01, size=(3,)).astype(np.float32),
    }
    if units is not None:
        params.update(
            {
                "gru_wx": rng.normal(0.0, 0.05, size=(26, 3 * units)).astype(np.float32),
                "gru_wh": rng.normal(0.0, 0.05, size=(units, 3 * units)).astype(np.float32),
                "gru_b": rng.normal(0.0, 0.01, size=(3 * units,)).astype(np.float32),
                "gru_out": rng.normal(0.0, 0.05, size=(units, 3)).astype(np.float32),
            }
        )
    return params


def npz_bytes(payload: dict[str, np.ndarray]) -> bytes:
    buffer = io.BytesIO()
    np.savez(buffer, **payload)
    return buffer.getvalue()


def artifact_from(params: dict[str, np.ndarray], source: str = "test") -> PolicyArtifact:
    return validate_artifact(PolicyArtifact(dict(params), np.asarray(OBS_SCALES, dtype=np.float32), source, "npz", "0" * 64))


def test_frozen_run16_baseline_header_and_provenance() -> None:
    artifact = load_run16_policy()
    assert artifact.raw_sha256 == "b9f8560743fac76722acc121018deb7d952a2c94bae265fd668de5e70dc29c65"
    assert artifact.params["w1"].shape == (26, 64)
    assert artifact.params["wa"].shape == (64, 3)
    assert np.all(np.isfinite(artifact.params["w1"]))
    payload = json.loads(open("simulation/rl/baselines/run16_head_mass_suite_v4_cpu_seed0.json").read())
    provenance = payload["provenance"]
    assert provenance["policy_sha256"] == artifact.raw_sha256
    assert provenance["conditions"] == {"smoke": False, "seed": 0, "backend": "cpu", "max_steps": None, "scenarios_per_case": 14}
    assert len(payload["suite"]["cases"]) == 6
    assert any(case["case"] == "pla_v4_60g" and case["head_mass_g"] == pytest.approx(59.67) for case in payload["suite"]["cases"])


def test_npz_flat_and_training_checkpoint_formats_round_trip() -> None:
    params = valid_params()
    flat = dict(params)
    flat["obs_scale"] = np.asarray(OBS_SCALES, dtype=np.float32)
    exported = load_npz_bytes(npz_bytes(flat), "flat.npz")
    assert action_equal(exported, artifact_from(params))

    prefixed = {f"params/{key}": value for key, value in params.items()}
    checkpoint = load_npz_bytes(npz_bytes(prefixed), "checkpoint.npz")
    assert action_equal(checkpoint, artifact_from(params))


def test_npz_rejects_bad_scale_shape_and_nonfinite_values() -> None:
    params = valid_params()
    bad_scale = dict(params)
    bad_scale["obs_scale"] = np.ones(25, dtype=np.float32)
    with pytest.raises(PolicyResolutionError):
        load_npz_bytes(npz_bytes(bad_scale), "bad-scale.npz")

    wrong_scale = dict(params)
    wrong_scale["obs_scale"] = np.ones(26, dtype=np.float32)
    with pytest.raises(PolicyResolutionError):
        load_npz_bytes(npz_bytes(wrong_scale), "wrong-scale.npz")

    nonfinite = dict(params)
    nonfinite["w1"] = nonfinite["w1"].copy()
    nonfinite["w1"][0, 0] = np.inf
    with pytest.raises(PolicyResolutionError):
        load_npz_bytes(npz_bytes(nonfinite), "nonfinite.npz")


def cpp_array(name: str, array: np.ndarray) -> str:
    flat = np.asarray(array, dtype=np.float32).reshape(-1)
    values = ", ".join(f"{float(value):.9g}f" for value in flat)
    return f"static const float {name}[{flat.size}] = {{{values}}};\n"


def test_hpp_parser_reconstructs_recurrent_policy_shapes() -> None:
    params = valid_params(hidden=2, units=2)
    header = (
        "constexpr std::size_t AIDA_POLICY_OBS_DIM = 26;\n"
        "constexpr std::size_t AIDA_POLICY_HIDDEN_DIM = 2;\n"
        "constexpr std::size_t AIDA_POLICY_ACTION_DIM = 3;\n"
        + cpp_array("AIDA_POLICY_OBS_SCALE", np.asarray(OBS_SCALES, dtype=np.float32))
        + "".join(cpp_array(f"AIDA_POLICY_{key.upper()}", value) for key, value in params.items())
    )
    artifact = parse_hpp(header.encode(), "synthetic.hpp")
    assert artifact.recurrent
    assert artifact.params["gru_wx"].shape == (26, 6)
    assert artifact.params["gru_wh"].shape == (2, 6)
    assert action_equal(artifact, artifact_from(params))


def test_run19_gru_parity_vectors() -> None:
    fixture = json.loads(open("tests/fixtures/run19_gru_parity_vectors.json").read())
    assert fixture["provenance"]["source_commit"] == "8947767bf42012a783a00a637ce0b2d32a0ef411"
    params = {key: jnp.asarray(np.asarray(value, dtype=np.float32)) for key, value in fixture["params"].items()}
    observations = np.asarray(fixture["observations"], dtype=np.float32)
    memory = jnp.zeros((fixture["shapes"]["gru_units"],), dtype=jnp.float32)
    for index, expected in enumerate(fixture["steps"]):
        packed = pack_recurrent(params, jnp.asarray(observations[index]), memory)
        mean, value, _hidden = policy_mean_value(params, packed)
        done = jnp.asarray(index == len(fixture["steps"]) - 1)
        next_obs = jnp.asarray(observations[min(index + 1, len(observations) - 1)])
        advanced = advance_recurrent(params, packed, next_obs, done)
        np.testing.assert_allclose(np.asarray(packed), expected["packed_obs"], rtol=0, atol=2e-6)
        np.testing.assert_allclose(np.asarray(mean), expected["mean"], rtol=0, atol=2e-6)
        assert float(value) == pytest.approx(expected["value"], abs=2e-6)
        np.testing.assert_allclose(np.asarray(advanced[26:]), expected["advanced_memory"], rtol=0, atol=2e-6)
        memory = advanced[26:]


def test_evaluate_scenario_accepts_residual_gru_policy() -> None:
    artifact = artifact_from(valid_params(hidden=2, units=2))
    params = jax.tree.map(lambda value: jnp.asarray(value, dtype=jnp.float32), artifact.params)
    env = AidaRLEnv(EnvConfig(max_episode_steps=10, terminate_on_success=False))
    spec = next(item for item in scenario_specs() if item["key"] == "drive_000")
    result = evaluate_scenario(env, params, spec, seed=3, max_steps=2, step_jit=jax.jit(env.step))
    assert math.isfinite(result["stop_position_error_m"])
    assert math.isfinite(result["heading_error_deg"])
    assert result["scenario"] == "drive_000"


def test_policy_path_scoping_prefers_selected_export_and_ignores_ineligible_artifacts() -> None:
    paths = [
        "results/mjx_rl/run19/seed_0/train/checkpoint.npz",
        "results/mjx_rl/run19/seed_1/train/checkpoint.pkl",
        "results/mjx_rl/run19/selected_export/aida_policy_weights.npz",
        "results/mjx_rl/run19/run16_baseline/checkpoint.npz",
        "results/mjx_rl/cloud_smoke/aida_policy_weights.npz",
        "simulation/rl/warmstart/run16_aida_policy.hpp",
        "firmware/body/rl_policy/aida_policy.hpp",
    ]
    assert scoped_policy_paths(paths) == [
        "results/mjx_rl/run19/selected_export/aida_policy_weights.npz",
        "firmware/body/rl_policy/aida_policy.hpp",
    ]
    without_selected = [path for path in paths if "selected_export" not in path]
    assert scoped_policy_paths(without_selected) == [
        "results/mjx_rl/run19/seed_0/train/checkpoint.npz",
        "results/mjx_rl/run19/seed_1/train/checkpoint.pkl",
        "firmware/body/rl_policy/aida_policy.hpp",
    ]


def test_ambiguous_different_policies_fail_and_duplicate_policies_pass() -> None:
    first = artifact_from(valid_params(), "first")
    second_params = valid_params()
    second_params["w1"] = second_params["w1"] + 1e-3
    second = artifact_from(second_params, "second")
    with pytest.raises(PolicyResolutionError, match="ambiguous different policy artifacts"):
        choose_unique_artifact([first, second], ["first", "second"])
    duplicate = artifact_from(valid_params(), "duplicate")
    assert choose_unique_artifact([first, duplicate], ["first", "duplicate"]).source == "first"


def test_local_directory_prefers_selected_export_over_seed_checkpoints(tmp_path) -> None:
    selected = valid_params()
    selected_dir = tmp_path / "selected_export"
    seed_dir = tmp_path / "seed_0" / "train"
    selected_dir.mkdir(parents=True)
    seed_dir.mkdir(parents=True)
    flat = dict(selected)
    flat["obs_scale"] = np.asarray(OBS_SCALES, dtype=np.float32)
    np.savez(selected_dir / "aida_policy_weights.npz", **flat)
    different = valid_params()
    different["w1"] = different["w1"] + 1e-2
    np.savez(seed_dir / "checkpoint.npz", **{f"params/{key}": value for key, value in different.items()})
    selection = resolve_local_path(tmp_path)
    assert selection.artifact.source.endswith("selected_export/aida_policy_weights.npz")
    assert action_equal(selection.artifact, artifact_from(selected))


def test_trusted_local_pickle_checkpoint_loads(tmp_path) -> None:
    params = valid_params()
    path = tmp_path / "checkpoint.pkl"
    path.write_bytes(pickle.dumps({"params": params, "metadata": {"test": True}}))
    artifact = load_pkl_bytes(path.read_bytes(), str(path))
    assert action_equal(artifact, artifact_from(params))


def git_in(repo, *args: str) -> str:
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="test",
        GIT_AUTHOR_EMAIL="test@example.com",
        GIT_COMMITTER_NAME="test",
        GIT_COMMITTER_EMAIL="test@example.com",
    )
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


def test_branch_resolution_reads_npz_and_rejects_different_firmware_policy(tmp_path, monkeypatch) -> None:
    origin = tmp_path / "origin.git"
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "--bare", str(origin)], check=True, capture_output=True)
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    (repo / "README.md").write_text("base\n")
    git_in(repo, "add", "README.md")
    git_in(repo, "commit", "-m", "base")
    git_in(repo, "remote", "add", "origin", str(origin))
    git_in(repo, "push", "-u", "origin", "main")

    params = valid_params()
    flat = dict(params)
    flat["obs_scale"] = np.asarray(OBS_SCALES, dtype=np.float32)
    git_in(repo, "checkout", "-b", "runx")
    export_dir = repo / "results/mjx_rl/cloud"
    export_dir.mkdir(parents=True)
    np.savez(export_dir / "aida_policy_weights.npz", **flat)
    git_in(repo, "add", "results/mjx_rl/cloud/aida_policy_weights.npz")
    git_in(repo, "commit", "-m", "add exported policy")
    git_in(repo, "push", "origin", "runx")
    git_in(repo, "checkout", "main")

    monkeypatch.setattr(eval_run, "ROOT", repo)
    selection = eval_run.resolve_branch("runx", allow_remote_pickle=False)
    assert selection.artifact.format == "npz"
    assert selection.artifact.source == "origin/runx:results/mjx_rl/cloud/aida_policy_weights.npz"
    assert action_equal(selection.artifact, artifact_from(params))

    git_in(repo, "checkout", "runx")
    firmware_dir = repo / "firmware/body/rl_policy"
    firmware_dir.mkdir(parents=True)
    firmware_dir.joinpath("aida_policy.hpp").write_bytes(eval_run.RUN16_POLICY.read_bytes())
    git_in(repo, "add", "firmware/body/rl_policy/aida_policy.hpp")
    git_in(repo, "commit", "-m", "change firmware policy")
    git_in(repo, "push", "origin", "runx")
    git_in(repo, "checkout", "main")
    with pytest.raises(PolicyResolutionError, match="ambiguous different policy artifacts"):
        eval_run.resolve_branch("runx", allow_remote_pickle=False)


def test_branch_resolution_does_not_unpickle_remote_checkpoint_without_explicit_opt_in(tmp_path, monkeypatch) -> None:
    origin = tmp_path / "origin.git"
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "--bare", str(origin)], check=True, capture_output=True)
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    (repo / "README.md").write_text("base\n")
    git_in(repo, "add", "README.md")
    git_in(repo, "commit", "-m", "base")
    git_in(repo, "remote", "add", "origin", str(origin))
    git_in(repo, "push", "-u", "origin", "main")

    params = valid_params()
    git_in(repo, "checkout", "-b", "runp")
    checkpoint_dir = repo / "results/mjx_rl/cloud/train"
    checkpoint_dir.mkdir(parents=True)
    checkpoint_dir.joinpath("checkpoint.pkl").write_bytes(pickle.dumps({"params": params, "metadata": {}}))
    git_in(repo, "add", "results/mjx_rl/cloud/train/checkpoint.pkl")
    git_in(repo, "commit", "-m", "add pickle checkpoint")
    git_in(repo, "push", "origin", "runp")
    git_in(repo, "checkout", "main")

    monkeypatch.setattr(eval_run, "ROOT", repo)
    with pytest.raises(PolicyResolutionError, match="Remote pickle is not auto-unpickled"):
        eval_run.resolve_branch("runp", allow_remote_pickle=False)
    selection = eval_run.resolve_branch("runp", allow_remote_pickle=True)
    assert selection.artifact.format == "pkl"
    assert action_equal(selection.artifact, artifact_from(params))


def test_comparison_markdown_is_explicitly_labeled_and_paired_with_run16() -> None:
    baseline = json.loads(open("simulation/rl/baselines/run16_head_mass_suite_v4_cpu_seed0.json").read())["suite"]
    candidate = deepcopy(baseline)
    candidate["cases"][0]["detachment_count"] = 1
    artifact = artifact_from(valid_params())
    selection = PolicySelection(artifact, "candidate", "local-path", candidates=["candidate.npz"])
    markdown = comparison_markdown(
        candidate,
        baseline,
        selection,
        {"smoke": True, "seed": 0, "max_steps": None, "backend": "cpu"},
        True,
        "test baseline",
        False,
    )
    assert "**SMOKE evaluation**" in markdown
    assert "release evidence" in markdown
    assert "| design_lw_pla_46g | 46.16 | 1/5 / 0/5 |" not in markdown
    assert "| design_lw_pla_46g | 46.16 | 1/14 / 0/14 |" in markdown
    assert "0/2 / 0/2" in markdown
    assert "12 non-e-stop" in markdown
    assert "0.172 / 0.172 (+0.000)" in markdown  # corrected 12-scenario stop mean, 46.16 g
    assert "Legacy all-scenario means" in markdown
