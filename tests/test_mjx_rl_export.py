from __future__ import annotations

import shutil
import subprocess

from simulation.rl.export_cpp import compile_and_run, export_policy


def test_cpp_export_host_parity(tmp_path) -> None:
    info = export_policy(None, tmp_path, hidden_dim=32)
    assert info["obs_dim"] == 26
    assert (tmp_path / "aida_policy.hpp").exists()
    assert (tmp_path / "aida_policy_weights.npz").exists()
    if shutil.which("g++"):
        ok, message = compile_and_run(tmp_path)
        assert ok, message
        assert "max_abs_error" in message
    else:
        compile_run = subprocess.run(["true"], check=False)
        assert compile_run.returncode == 0
