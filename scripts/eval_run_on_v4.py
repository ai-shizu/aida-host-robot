#!/usr/bin/env python3
"""Evaluate an exported MJX RL policy on the v4 head-mass suite."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import pickle
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
RUN16_POLICY = ROOT / "simulation/rl/baselines/run16_aida_policy.hpp"
RUN16_BASELINE = ROOT / "simulation/rl/baselines/run16_head_mass_suite_v4_cpu_seed0.json"
RUN18_BRANCH = "aida/20261229-mjx-rl-run18-v3-warmstart"
RUN19_BRANCH = "aida/20261229-mjx-rl-run19-advanced"
ALIASES = {"run18": RUN18_BRANCH, "run19": RUN19_BRANCH}
EXPECTED_ACTION_DIM = 3
ARRAY_RE = re.compile(r"static\s+const\s+float\s+(AIDA_POLICY_[A-Z0-9_]+)\[(\d+)\]\s*=\s*\{([^}]*)\}", re.S)
CONST_RE = re.compile(r"constexpr\s+std::size_t\s+(AIDA_POLICY_[A-Z0-9_]+)\s*=\s*(\d+)\s*;")
FLOAT_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?f")


class PolicyResolutionError(RuntimeError):
    pass


@dataclass
class PolicyArtifact:
    params: dict[str, np.ndarray]
    obs_scale: np.ndarray
    source: str
    format: str
    raw_sha256: str

    @property
    def recurrent(self) -> bool:
        return "gru_wx" in self.params


@dataclass
class PolicySelection:
    artifact: PolicyArtifact
    label: str
    kind: str
    branch: str | None = None
    commit: str | None = None
    merge_base: str | None = None
    candidates: list[str] | None = None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_obs_scales() -> np.ndarray:
    from simulation.rl.policy import OBS_SCALES

    return np.asarray(OBS_SCALES, dtype=np.float32)


def reshape_flat(array: np.ndarray, shape: tuple[int, ...], source: str, key: str) -> np.ndarray:
    if int(array.size) != int(np.prod(shape)):
        raise PolicyResolutionError(f"{source}: {key} has {array.size} values, cannot reshape to {shape}")
    return array.reshape(shape)


def parse_hpp(data: bytes, source: str) -> PolicyArtifact:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PolicyResolutionError(f"{source}: policy header is not valid UTF-8") from exc
    constants = {name.removeprefix("AIDA_POLICY_").lower(): int(value) for name, value in CONST_RE.findall(text)}
    flat: dict[str, np.ndarray] = {}
    for name, declared, body in ARRAY_RE.findall(text):
        key = name.removeprefix("AIDA_POLICY_").lower()
        values = np.asarray([float(token[:-1]) for token in FLOAT_RE.findall(body)], dtype=np.float32)
        if values.size != int(declared):
            raise PolicyResolutionError(f"{source}: {name} declares {declared} values but contains {values.size}")
        flat[key] = values
    required = {"obs_scale", "w1", "b1", "w2", "b2", "wa", "ba"}
    missing = sorted(required - set(flat))
    if missing:
        raise PolicyResolutionError(f"{source}: missing policy arrays {missing}")
    obs_dim = constants.get("obs_dim", int(flat["obs_scale"].size))
    hidden_dim = constants.get("hidden_dim", int(flat["b1"].size))
    action_dim = constants.get("action_dim", int(flat["ba"].size))
    params = {
        "w1": reshape_flat(flat["w1"], (obs_dim, hidden_dim), source, "w1"),
        "b1": reshape_flat(flat["b1"], (hidden_dim,), source, "b1"),
        "w2": reshape_flat(flat["w2"], (hidden_dim, hidden_dim), source, "w2"),
        "b2": reshape_flat(flat["b2"], (hidden_dim,), source, "b2"),
        "wa": reshape_flat(flat["wa"], (hidden_dim, action_dim), source, "wa"),
        "ba": reshape_flat(flat["ba"], (action_dim,), source, "ba"),
    }
    gru_keys = ("gru_wx", "gru_wh", "gru_b", "gru_out")
    if any(key in flat for key in gru_keys):
        missing_gru = [key for key in gru_keys if key not in flat]
        if missing_gru:
            raise PolicyResolutionError(f"{source}: incomplete GRU arrays {missing_gru}")
        if flat["gru_b"].size % 3:
            raise PolicyResolutionError(f"{source}: invalid GRU bias length")
        units = flat["gru_b"].size // 3
        params.update(
            {
                "gru_wx": reshape_flat(flat["gru_wx"], (obs_dim, 3 * units), source, "gru_wx"),
                "gru_wh": reshape_flat(flat["gru_wh"], (units, 3 * units), source, "gru_wh"),
                "gru_b": reshape_flat(flat["gru_b"], (3 * units,), source, "gru_b"),
                "gru_out": reshape_flat(flat["gru_out"], (units, action_dim), source, "gru_out"),
            }
        )
    return validate_artifact(PolicyArtifact(params, flat["obs_scale"], source, "hpp", sha256_bytes(data)))


def load_npz_bytes(data: bytes, source: str) -> PolicyArtifact:
    try:
        archive = np.load(io.BytesIO(data), allow_pickle=False)
    except Exception as exc:
        raise PolicyResolutionError(f"{source}: invalid npz: {exc}") from exc
    raw: dict[str, np.ndarray] = {}
    prefixed = any(key.startswith("params/") for key in archive.files)
    for key in archive.files:
        if key == "metadata_json":
            continue
        value = archive[key]
        if not isinstance(value, np.ndarray) or not np.issubdtype(value.dtype, np.number):
            continue
        if key.startswith("params/"):
            raw[key.removeprefix("params/")] = value
        elif not prefixed:
            raw[key] = value
        elif key == "obs_scale":
            raw[key] = value
    if not raw:
        raise PolicyResolutionError(f"{source}: npz contains no flat params or params/<key> arrays")
    obs_scale = np.asarray(raw.pop("obs_scale", canonical_obs_scales()), dtype=np.float32)
    artifact = PolicyArtifact(raw, obs_scale, source, "npz", sha256_bytes(data))
    return validate_artifact(artifact)


def load_pkl_bytes(data: bytes, source: str) -> PolicyArtifact:
    try:
        payload = pickle.loads(data)
    except Exception as exc:
        raise PolicyResolutionError(f"{source}: invalid pickle checkpoint: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("params"), dict):
        raise PolicyResolutionError(f"{source}: pickle checkpoint must contain a params dictionary")
    try:
        params = {str(k): np.asarray(v) for k, v in payload["params"].items() if np.issubdtype(np.asarray(v).dtype, np.number)}
    except (TypeError, ValueError) as exc:
        raise PolicyResolutionError(f"{source}: invalid numeric parameter array in pickle checkpoint") from exc
    artifact = PolicyArtifact(params, canonical_obs_scales(), source, "pkl", sha256_bytes(data))
    return validate_artifact(artifact)


def validate_artifact(artifact: PolicyArtifact) -> PolicyArtifact:
    params = {}
    for key, value in artifact.params.items():
        try:
            array = np.asarray(value, dtype=np.float32)
        except (TypeError, ValueError) as exc:
            raise PolicyResolutionError(f"{artifact.source}: {key} is not a numeric array") from exc
        if not np.all(np.isfinite(array)):
            raise PolicyResolutionError(f"{artifact.source}: non-finite values in {key}")
        params[key] = array
    required = ("w1", "b1", "w2", "b2", "wa", "ba")
    missing = [key for key in required if key not in params]
    if missing:
        raise PolicyResolutionError(f"{artifact.source}: missing required arrays {missing}")
    scale = np.asarray(artifact.obs_scale, dtype=np.float32)
    expected_scale = canonical_obs_scales()
    if scale.shape != expected_scale.shape or not np.all(np.isfinite(scale)) or np.any(scale <= 0):
        raise PolicyResolutionError(f"{artifact.source}: invalid observation scale shape or values")
    if not np.allclose(scale, expected_scale, rtol=1e-5, atol=1e-6):
        raise PolicyResolutionError(f"{artifact.source}: observation scales differ from the v4 evaluator scales")
    obs_dim = expected_scale.size
    w1 = params["w1"]
    if w1.ndim != 2 or w1.shape[0] != obs_dim:
        raise PolicyResolutionError(f"{artifact.source}: w1 must have shape ({obs_dim}, hidden), got {w1.shape}")
    hidden_dim = w1.shape[1]
    if hidden_dim < 1:
        raise PolicyResolutionError(f"{artifact.source}: hidden dimension must be positive")
    expected_shapes = {
        "b1": (hidden_dim,),
        "w2": (hidden_dim, hidden_dim),
        "b2": (hidden_dim,),
        "wa": (hidden_dim, EXPECTED_ACTION_DIM),
        "ba": (EXPECTED_ACTION_DIM,),
    }
    for key, shape in expected_shapes.items():
        if params[key].shape != shape:
            raise PolicyResolutionError(f"{artifact.source}: {key} must have shape {shape}, got {params[key].shape}")
    optional_shapes = {
        "logstd": (EXPECTED_ACTION_DIM,),
        "vw1": (obs_dim, hidden_dim),
        "vb1": (hidden_dim,),
        "vw2": (hidden_dim, hidden_dim),
        "vb2": (hidden_dim,),
        "wv": (hidden_dim, 1),
        "bv": (1,),
    }
    for key, shape in optional_shapes.items():
        if key in params and params[key].shape != shape:
            raise PolicyResolutionError(f"{artifact.source}: {key} must have shape {shape}, got {params[key].shape}")
    gru_keys = ("gru_wx", "gru_wh", "gru_b", "gru_out")
    present = [key in params for key in gru_keys]
    if any(present):
        if not all(present):
            raise PolicyResolutionError(f"{artifact.source}: incomplete GRU arrays; need all of {list(gru_keys)}")
        if params["gru_wh"].ndim != 2:
            raise PolicyResolutionError(f"{artifact.source}: gru_wh must be a matrix, got {params['gru_wh'].shape}")
        units = params["gru_wh"].shape[0]
        if units < 1:
            raise PolicyResolutionError(f"{artifact.source}: GRU units must be positive")
        gru_shapes = {
            "gru_wx": (obs_dim, 3 * units),
            "gru_wh": (units, 3 * units),
            "gru_b": (3 * units,),
            "gru_out": (units, EXPECTED_ACTION_DIM),
        }
        for key, shape in gru_shapes.items():
            if params[key].shape != shape:
                raise PolicyResolutionError(f"{artifact.source}: {key} must have shape {shape}, got {params[key].shape}")
        if "vgru_out" in params and params["vgru_out"].shape != (units, 1):
            raise PolicyResolutionError(f"{artifact.source}: vgru_out must have shape {(units, 1)}, got {params['vgru_out'].shape}")
        if "vw1" in params and "vgru_out" not in params:
            params["vgru_out"] = np.zeros((units, 1), dtype=np.float32)
    if "wv" not in params:
        params["wv"] = np.zeros((hidden_dim, 1), dtype=np.float32)
    if "bv" not in params:
        params["bv"] = np.zeros((1,), dtype=np.float32)
    artifact.params = params
    artifact.obs_scale = scale
    return artifact


def load_policy_bytes(data: bytes, source: str, fmt: str) -> PolicyArtifact:
    if fmt == "hpp":
        return parse_hpp(data, source)
    if fmt == "npz":
        return load_npz_bytes(data, source)
    if fmt == "pkl":
        return load_pkl_bytes(data, source)
    raise PolicyResolutionError(f"{source}: unsupported policy format {fmt}")


def format_for_path(path: str | Path) -> str | None:
    suffix = Path(path).suffix.lower()
    if suffix == ".hpp":
        return "hpp"
    if suffix == ".npz":
        return "npz"
    if suffix == ".pkl":
        return "pkl"
    return None


def action_equal(left: PolicyArtifact, right: PolicyArtifact, rtol: float = 1e-5, atol: float = 2e-6) -> bool:
    keys = {"w1", "b1", "w2", "b2", "wa", "ba", "gru_wx", "gru_wh", "gru_b", "gru_out"}
    for key in sorted(keys):
        in_left = key in left.params
        in_right = key in right.params
        if in_left != in_right:
            return False
        if in_left:
            a = left.params[key]
            b = right.params[key]
            if a.shape != b.shape or not np.allclose(a, b, rtol=rtol, atol=atol):
                return False
    return True


def policy_fingerprint(artifact: PolicyArtifact) -> str:
    digest = hashlib.sha256()
    action_keys = {"w1", "b1", "w2", "b2", "wa", "ba", "gru_wx", "gru_wh", "gru_b", "gru_out"}
    for key in sorted(action_keys & set(artifact.params)):
        value = np.ascontiguousarray(np.round(artifact.params[key].astype(np.float32), decimals=6))
        digest.update(key.encode())
        digest.update(str(value.shape).encode())
        digest.update(value.tobytes())
    return digest.hexdigest()


def artifact_rank(path: str, fmt: str) -> tuple[int, int, str]:
    parts = {part.lower() for part in Path(path).parts}
    selected = 0 if "selected_export" in parts else 1
    fmt_rank = {"npz": 0, "hpp": 1, "pkl": 2}[fmt]
    return selected, fmt_rank, path


def ignored_artifact_path(path: str) -> bool:
    parts = [part.lower() for part in Path(path).parts]
    return any("smoke" in part or "run16" in part or "baseline" in part or "warmstart" in part for part in parts)


def is_policy_artifact_path(path: str) -> bool:
    name = Path(path).name.lower()
    suffix = Path(path).suffix.lower()
    if suffix == ".hpp":
        return "policy" in name
    if suffix == ".npz":
        return "policy" in name or name.startswith("checkpoint")
    if suffix == ".pkl":
        return name == "checkpoint.pkl"
    return False


def scoped_policy_paths(paths: list[str]) -> list[str]:
    paths = [path for path in paths if is_policy_artifact_path(path) and not ignored_artifact_path(path)]
    selected = [path for path in paths if "selected_export" in {part.lower() for part in Path(path).parts}]
    if selected:
        firmware = [path for path in paths if path == "firmware/body/rl_policy/aida_policy.hpp"]
        return selected + firmware
    return paths


def choose_unique_artifact(artifacts: list[PolicyArtifact], descriptions: list[str]) -> PolicyArtifact:
    if not artifacts:
        raise PolicyResolutionError("no policy artifacts were available")
    representative = artifacts[0]
    different = [artifact.source for artifact in artifacts[1:] if not action_equal(representative, artifact)]
    if different:
        choices = "\n".join(f"- {source}" for source in descriptions)
        raise PolicyResolutionError(
            "ambiguous different policy artifacts were found; use --path to select one explicitly:\n" + choices
        )
    return representative


def load_local_file(path: Path) -> PolicyArtifact:
    fmt = format_for_path(path)
    if fmt is None:
        raise PolicyResolutionError(f"{path}: unsupported extension; expected .hpp, .npz, or .pkl")
    return load_policy_bytes(path.read_bytes(), str(path), fmt)


def discover_local_directory(path: Path) -> PolicySelection:
    candidates = []
    for child in sorted(path.rglob("*")):
        if not child.is_file():
            continue
        rel = child.relative_to(path).as_posix()
        if not is_policy_artifact_path(rel) or ignored_artifact_path(rel):
            continue
        fmt = format_for_path(child)
        candidates.append((str(child), fmt))
    scoped = scoped_policy_paths([item[0] for item in candidates])
    candidates = [item for item in candidates if item[0] in set(scoped)]
    data_candidates = [item for item in candidates if item[1] != "pkl"]
    if data_candidates:
        candidates = data_candidates
    if not candidates:
        raise PolicyResolutionError(f"{path}: no exported policy artifact found")
    candidates.sort(key=lambda item: artifact_rank(item[0], item[1]))
    artifacts = [load_policy_bytes(Path(file).read_bytes(), file, fmt) for file, fmt in candidates]
    artifact = choose_unique_artifact(artifacts, [file for file, _fmt in candidates])
    return PolicySelection(artifact, path.name or str(path), "local-path", candidates=[file for file, _fmt in candidates])


def resolve_local_path(path: Path) -> PolicySelection:
    path = path.expanduser()
    if not path.exists():
        raise PolicyResolutionError(f"local policy path does not exist: {path}")
    if path.is_dir():
        return discover_local_directory(path)
    artifact = load_local_file(path)
    return PolicySelection(artifact, path.stem, "local-path", candidates=[str(path)])


def git_output(args: list[str]) -> str:
    run = subprocess.run(["git", *args], cwd=ROOT, check=False, capture_output=True, text=True)
    if run.returncode != 0:
        raise PolicyResolutionError(f"git {' '.join(args)} failed: {run.stderr.strip()}")
    return run.stdout


def valid_branch_name(branch: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", branch)) and ".." not in branch and not branch.endswith("/")


def resolve_branch(branch: str, allow_remote_pickle: bool = False) -> PolicySelection:
    branch = ALIASES.get(branch, branch)
    if branch.startswith("origin/"):
        branch = branch.removeprefix("origin/")
    if not valid_branch_name(branch):
        raise PolicyResolutionError(f"invalid or unsafe branch name: {branch!r}")
    refspec = f"refs/heads/{branch}:refs/remotes/origin/{branch}"
    fetch = subprocess.run(["git", "fetch", "origin", refspec], cwd=ROOT, check=False, capture_output=True, text=True)
    if fetch.returncode != 0:
        raise PolicyResolutionError(f"git fetch origin {branch} failed: {fetch.stderr.strip()}")
    commit = git_output(["rev-parse", f"refs/remotes/origin/{branch}"]).strip()
    merge_base = git_output(["merge-base", "HEAD", commit]).strip()
    diff_text = git_output(["diff", "--name-only", "--diff-filter=AM", merge_base, commit, "--"])
    changed = [line.strip() for line in diff_text.splitlines() if line.strip()]
    candidates = scoped_policy_paths(changed)
    if not candidates:
        raise PolicyResolutionError(
            f"origin/{branch} has no new or changed exported policy relative to merge-base {merge_base}. "
            "The inherited firmware policy, Run #16 warmstart artifacts, baselines, and smoke artifacts are not eligible. "
            "Wait for the run branch to commit its cloud results or pass --path explicitly."
        )
    candidates.sort(key=lambda path: artifact_rank(path, format_for_path(path) or "pkl"))
    data_candidates = [path for path in candidates if format_for_path(path) != "pkl"]
    pickle_candidates = [path for path in candidates if format_for_path(path) == "pkl"]
    loadable = data_candidates or (pickle_candidates if allow_remote_pickle else [])
    if not loadable:
        raise PolicyResolutionError(
            f"origin/{branch} only exposes remote pickle checkpoints ({', '.join(pickle_candidates)}). "
            "Remote pickle is not auto-unpickled; pass --allow-remote-pickle only if you trust the branch, "
            "or use a data-only .npz/.hpp export."
        )
    artifacts = []
    for path in loadable:
        data = subprocess.run(["git", "show", f"{commit}:{path}"], cwd=ROOT, check=False, capture_output=True)
        if data.returncode != 0:
            raise PolicyResolutionError(f"git show {commit}:{path} failed: {data.stderr.decode(errors='replace').strip()}")
        artifacts.append(load_policy_bytes(data.stdout, f"origin/{branch}:{path}", format_for_path(path)))
    artifact = choose_unique_artifact(artifacts, [f"origin/{branch}:{path}" for path in loadable])
    label = next((alias for alias, value in ALIASES.items() if value == branch), branch.rsplit("/", 1)[-1])
    return PolicySelection(
        artifact,
        label,
        "branch",
        branch=branch,
        commit=commit,
        merge_base=merge_base,
        candidates=[f"origin/{branch}:{path}" for path in loadable],
    )


def load_run16_policy() -> PolicyArtifact:
    artifact = load_local_file(RUN16_POLICY)
    expected = "b9f8560743fac76722acc121018deb7d952a2c94bae265fd668de5e70dc29c65"
    if artifact.raw_sha256 != expected:
        raise PolicyResolutionError(f"frozen Run #16 baseline hash mismatch: {artifact.raw_sha256} != {expected}")
    return artifact


def resolve_policy(target: str | None, path_override: str | None, allow_remote_pickle: bool) -> PolicySelection:
    if path_override:
        return resolve_local_path(Path(path_override))
    if not target:
        raise PolicyResolutionError("provide a run branch, alias, or local policy path")
    if target == "run16":
        artifact = load_run16_policy()
        return PolicySelection(artifact, "run16", "run16-baseline", candidates=[str(RUN16_POLICY)])
    local = Path(target).expanduser()
    if local.exists():
        return resolve_local_path(local)
    if Path(target).suffix.lower() in {".hpp", ".npz", ".pkl"}:
        raise PolicyResolutionError(f"local policy path does not exist: {target}")
    return resolve_branch(target, allow_remote_pickle)


def stored_baseline_suite() -> tuple[dict, dict] | None:
    payload = json.loads(RUN16_BASELINE.read_text())
    conditions = payload.get("provenance", {}).get("conditions", {})
    suite = payload.get("suite")
    if isinstance(suite, dict) and isinstance(conditions, dict):
        return suite, conditions
    return None


def current_conditions(smoke: bool, seed: int, max_steps: int | None, backend: str) -> dict:
    return {"smoke": bool(smoke), "seed": int(seed), "max_steps": max_steps, "backend": backend}


def conditions_match(stored: dict, current: dict) -> bool:
    return (
        bool(stored.get("smoke")) == bool(current["smoke"])
        and int(stored.get("seed", -1)) == int(current["seed"])
        and stored.get("max_steps") == current["max_steps"]
        and str(stored.get("backend")) == str(current["backend"])
    )


def evaluation_code_fingerprint() -> str:
    digest = hashlib.sha256()
    for name in ("simulation/rl/evaluate.py", "simulation/rl/policy.py", "simulation/rl/env.py", "simulation/rl/mjcf.py"):
        digest.update(name.encode())
        digest.update((ROOT / name).read_bytes())
    return digest.hexdigest()


def cache_file(cache_dir: Path, conditions: dict, code_hash: str) -> Path:
    key = json.dumps({"conditions": conditions, "code": code_hash}, sort_keys=True)
    return cache_dir / f"run16_{hashlib.sha256(key.encode()).hexdigest()[:20]}.json"


def evaluate_params(artifact: PolicyArtifact, output: Path, smoke: bool, seed: int, max_steps: int | None, label: str) -> dict:
    import jax
    import jax.numpy as jnp
    from simulation.rl.evaluate import run_head_mass_suite

    params = jax.tree.map(lambda value: jnp.asarray(value, dtype=jnp.float32), artifact.params)
    return run_head_mass_suite(
        None,
        output,
        smoke=smoke,
        seed=seed,
        max_steps=max_steps,
        params_override=params,
        policy_label=label,
    )


def baseline_suite_for_conditions(
    baseline_artifact: PolicyArtifact,
    output_root: Path,
    smoke: bool,
    seed: int,
    max_steps: int | None,
    backend: str,
    refresh: bool,
) -> tuple[dict, str]:
    conditions = current_conditions(smoke, seed, max_steps, backend)
    if not refresh:
        stored = stored_baseline_suite()
        # A stored baseline from before the 2026-12-30 e-stop frame fix has no
        # corrected (non-emergency-stop) accuracy fields; re-evaluate instead.
        if (
            stored
            and conditions_match(stored[1], conditions)
            and all("non_emergency_mean_stop_position_error_m" in case for case in stored[0].get("cases", []))
        ):
            return stored[0], "stored full CPU Run #16 baseline with provenance"
    code_hash = evaluation_code_fingerprint()
    cache_dir = output_root / "baseline_cache"
    path = cache_file(cache_dir, conditions, code_hash)
    if not refresh and path.exists():
        payload = json.loads(path.read_text())
        if payload.get("conditions") == conditions and payload.get("code_fingerprint") == code_hash:
            return payload["suite"], f"cached matching Run #16 evaluation ({path})"
    suite = evaluate_params(baseline_artifact, cache_dir / "last_run", smoke, seed, max_steps, "run16-baseline")
    cache_dir.mkdir(parents=True, exist_ok=True)
    payload = {"conditions": conditions, "code_fingerprint": code_hash, "suite": suite}
    path.write_text(json.dumps(payload, indent=2, allow_nan=True) + "\n")
    return suite, "fresh Run #16 evaluation under identical conditions"


def fmt_float(value: float, digits: int = 3) -> str:
    return f"{float(value):.{digits}f}"


def comparison_markdown(
    candidate_suite: dict,
    baseline_suite: dict,
    selection: PolicySelection,
    conditions: dict,
    smoke: bool,
    baseline_source: str,
    reused_candidate: bool,
) -> str:
    baseline_by_mass = {round(float(case["head_mass_g"]), 2): case for case in baseline_suite["cases"]}
    mode = "SMOKE" if smoke else "full"
    lines = [
        "# v4 head-mass policy comparison",
        "",
        f"**{mode} evaluation**" + (". Smoke results are not release evidence." if smoke else ""),
        "",
        f"- candidate: `{selection.label}` ({selection.kind})",
        f"- candidate source: `{selection.artifact.source}`",
        f"- baseline: frozen Run #16 policy, {baseline_source}",
        f"- conditions: seed {conditions['seed']}, JAX backend `{conditions['backend']}`, max_steps `{conditions['max_steps'] or 'default'}`",
    ]
    if selection.branch:
        lines.append(f"- branch resolution: `origin/{selection.branch}` at `{selection.commit}`, merge-base `{selection.merge_base}`")
    if reused_candidate:
        lines.append("- candidate evaluation: reused the identical Run #16 evaluation because policy and conditions match")
    lines += [
        "",
        "Stop and heading use the corrected metric: means over the 12 non-emergency-stop scenarios "
        "(after the 2026-12-30 emergency-stop goal-frame fix). The legacy all-14-scenario means are listed below for continuity.",
        "",
        "| Case | Head mass (g) | Detached candidate / Run #16 | E-stop detached candidate / Run #16 | Stop error m, 12 non-e-stop, candidate / Run #16 (Δ) | Heading error deg, 12 non-e-stop, candidate / Run #16 (Δ) | Success, 12 non-e-stop, candidate / Run #16 | Worst stop m (scenario) candidate / Run #16 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for case in candidate_suite["cases"]:
        mass = round(float(case["head_mass_g"]), 2)
        baseline = baseline_by_mass.get(mass)
        if baseline is None:
            continue
        e_count = int(case.get("emergency_stop_count", baseline.get("emergency_stop_count", 2)))
        stop_delta = float(case["non_emergency_mean_stop_position_error_m"]) - float(baseline["non_emergency_mean_stop_position_error_m"])
        heading_delta = float(case["non_emergency_mean_abs_heading_error_deg"]) - float(baseline["non_emergency_mean_abs_heading_error_deg"])
        n_acc = int(case.get("non_emergency_scenario_count", 12))
        lines.append(
            f"| {case['case']} | {float(case['head_mass_g']):.2f} | "
            f"{case['detachment_count']}/{case['scenario_count']} / {baseline['detachment_count']}/{baseline['scenario_count']} | "
            f"{case['emergency_stop_detached_count']}/{e_count} / {baseline['emergency_stop_detached_count']}/{e_count} | "
            f"{fmt_float(case['non_emergency_mean_stop_position_error_m'])} / {fmt_float(baseline['non_emergency_mean_stop_position_error_m'])} ({stop_delta:+.3f}) | "
            f"{fmt_float(case['non_emergency_mean_abs_heading_error_deg'], 1)} / {fmt_float(baseline['non_emergency_mean_abs_heading_error_deg'], 1)} ({heading_delta:+.1f}) | "
            f"{case['non_emergency_success_count']}/{n_acc} / {baseline['non_emergency_success_count']}/{int(baseline.get('non_emergency_scenario_count', n_acc))} | "
            f"{fmt_float(case['non_emergency_worst_stop_position_error_m'])} ({case['non_emergency_worst_stop_scenario']}) / "
            f"{fmt_float(baseline['non_emergency_worst_stop_position_error_m'])} ({baseline['non_emergency_worst_stop_scenario']}) |"
        )
    lines += [
        "",
        "Legacy all-scenario means (including the 2 emergency-stop scenarios; continuity only, not used for the gate):",
        "",
        "| Case | Head mass (g) | Legacy stop error m, all scenarios, candidate / Run #16 | Legacy heading error deg, all scenarios, candidate / Run #16 |",
        "|---|---:|---:|---:|",
    ]
    for case in candidate_suite["cases"]:
        baseline = baseline_by_mass.get(round(float(case["head_mass_g"]), 2))
        if baseline is None:
            continue
        lines.append(
            f"| {case['case']} | {float(case['head_mass_g']):.2f} | "
            f"{fmt_float(case['mean_stop_position_error_m'])} / {fmt_float(baseline['mean_stop_position_error_m'])} | "
            f"{fmt_float(case['mean_abs_heading_error_deg'], 1)} / {fmt_float(baseline['mean_abs_heading_error_deg'], 1)} |"
        )
    lines.append("")
    return "\n".join(lines)


def sanitize_label(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("_") or "policy"


def write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, allow_nan=True, default=str) + "\n")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", help="run branch name, run16/run18/run19 alias, or local policy path")
    parser.add_argument("--path", help="explicit local .hpp/.npz/.pkl file or export directory; overrides target")
    parser.add_argument("--output-root", default="results/eval_run_on_v4", help="directory for evaluation outputs")
    parser.add_argument("--smoke", action="store_true", help="short five-scenario evaluation, explicitly labeled")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--refresh-baseline", action="store_true", help="rerun Run #16 instead of using stored or cached baseline results")
    parser.add_argument("--allow-remote-pickle", action="store_true", help="trust and unpickle remote branch checkpoint.pkl files")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.max_steps is not None and args.max_steps < 1:
        raise SystemExit("error: --max-steps must be positive")
    if not os.environ.get("JAX_PLATFORMS"):
        os.environ["JAX_PLATFORMS"] = "cpu"
    try:
        selection = resolve_policy(args.target, args.path, args.allow_remote_pickle)
        import jax

        backend = jax.default_backend()
        output_root = Path(args.output_root)
        if not output_root.is_absolute():
            output_root = ROOT / output_root
        run_dir = output_root / f"{sanitize_label(selection.label)}_{'smoke' if args.smoke else 'full'}"
        baseline_artifact = load_run16_policy()
        baseline_suite, baseline_source = baseline_suite_for_conditions(
            baseline_artifact,
            output_root,
            args.smoke,
            args.seed,
            args.max_steps,
            backend,
            args.refresh_baseline,
        )
        reused_candidate = action_equal(selection.artifact, baseline_artifact)
        if reused_candidate:
            candidate_suite = baseline_suite
        else:
            candidate_suite = evaluate_params(
                selection.artifact,
                run_dir / "candidate_suite",
                args.smoke,
                args.seed,
                args.max_steps,
                selection.label,
            )
        conditions = current_conditions(args.smoke, args.seed, args.max_steps, backend)
        markdown = comparison_markdown(
            candidate_suite,
            baseline_suite,
            selection,
            conditions,
            args.smoke,
            baseline_source,
            reused_candidate,
        )
        run_dir.mkdir(parents=True, exist_ok=True)
        write_json(run_dir / "candidate_head_mass_suite.json", candidate_suite)
        write_json(run_dir / "run16_head_mass_suite.json", baseline_suite)
        write_json(
            run_dir / "resolution.json",
            {
                "label": selection.label,
                "kind": selection.kind,
                "branch": selection.branch,
                "commit": selection.commit,
                "merge_base": selection.merge_base,
                "candidates": selection.candidates,
                "selected_source": selection.artifact.source,
                "selected_format": selection.artifact.format,
                "selected_raw_sha256": selection.artifact.raw_sha256,
                "selected_policy_fingerprint": policy_fingerprint(selection.artifact),
                "run16_policy_fingerprint": policy_fingerprint(baseline_artifact),
                "recurrent": selection.artifact.recurrent,
                "conditions": conditions,
                "baseline_source": baseline_source,
                "candidate_reused_baseline_evaluation": reused_candidate,
                "smoke": bool(args.smoke),
            },
        )
        (run_dir / "comparison.md").write_text(markdown)
        print(markdown, end="")
        print(f"\nOutputs saved under `{run_dir}`.\n")
        return 0
    except (PolicyResolutionError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
