"""Recover Run #16's actor from its exact firmware export.

The firmware export contains the deterministic actor but not the critic or
exploration scale. The full Run #16 training checkpoint was not committed.
"""
from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path

import jax
import jax.numpy as jnp
import numpy as np

from .policy import OBS_SCALES, init_policy

SOURCE = Path(__file__).parent / "warmstart" / "run16_aida_policy.hpp"
SOURCE_SHA256 = "b9f8560743fac76722acc121018deb7d952a2c94bae265fd668de5e70dc29c65"
SOURCE_COMMIT = "44567e7b8b0d6280ab0af8046cf98070b0f215ab"


def load_run16_actor(path=SOURCE, seed: int = 0, hidden_dim: int = 64) -> dict:
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != SOURCE_SHA256:
        raise ValueError("Run #16 firmware policy checksum mismatch")
    if hidden_dim < 64:
        raise ValueError("Run #16 warm start requires hidden_dim >= 64")
    text = data.decode("utf-8")
    _, key = jax.random.split(jax.random.key(seed))
    params = init_policy(key, 26, 3, 64)

    def read(name):
        match = re.search(r"static const float AIDA_POLICY_" + name + r"\[(\d+)\] = \{([^}]*)\};", text)
        if not match:
            raise ValueError(f"Missing array {name}")
        values = np.asarray([float(v.strip().rstrip("f")) for v in match.group(2).split(",") if v.strip()], dtype=np.float32)
        if values.size != int(match.group(1)):
            raise ValueError(f"Invalid array size for {name}")
        return values

    if not np.array_equal(read("OBS_SCALE"), np.asarray(OBS_SCALES)):
        raise ValueError("Observation scaling differs from Run #16")
    for key_name in ("w1", "b1", "w2", "b2", "wa", "ba"):
        params[key_name] = jnp.asarray(read(key_name.upper()).reshape(params[key_name].shape))
    # More conservative exploration than the nearly saturated final Run #16 scale.
    params["logstd"] = jnp.full((3,), -0.8, dtype=jnp.float32)
    if hidden_dim == 64:
        return params

    # Function-preserving widening: embed the original 64 neurons and add new
    # neurons whose initial connections into the original computation and
    # action output are zero. The new critic uses the requested width.
    wide = init_policy(key, 26, 3, hidden_dim)
    for name in ("w1", "b1", "b2", "ba"):
        if name == "ba":
            wide[name] = params[name]
        else:
            idx = (slice(None), slice(0, 64)) if name == "w1" else (slice(0, 64),)
            wide[name] = wide[name].at[idx].set(params[name])
    wide["w2"] = wide["w2"].at[:64, :64].set(params["w2"]).at[64:, :64].set(0.0)
    wide["wa"] = wide["wa"].at[:64, :].set(params["wa"]).at[64:, :].set(0.0)
    wide["logstd"] = params["logstd"]
    return wide


def main():
    from .train import save_checkpoint

    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--hidden-dim", type=int, default=64)
    args = parser.parse_args()
    params = load_run16_actor(seed=args.seed, hidden_dim=args.hidden_dim)
    save_checkpoint(args.output, params, {
        "obs_dim": 26, "action_dim": 3, "hidden_dim": args.hidden_dim,
        "warm_start": "run16", "source_commit": SOURCE_COMMIT,
        "source_sha256": SOURCE_SHA256,
    })
    print(f"RUN16_WARM_START_OK source={SOURCE_COMMIT} output={args.output}")


if __name__ == "__main__":
    main()
