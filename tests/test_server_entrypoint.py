from __future__ import annotations

import sys

import pytest

from aida_server import __main__ as server_main


@pytest.fixture(autouse=True)
def clear_tls_env(monkeypatch):
    monkeypatch.delenv("AIDA_SSL_CERTFILE", raising=False)
    monkeypatch.delenv("AIDA_SSL_KEYFILE", raising=False)


def invoke_main(monkeypatch, argv: list[str]) -> list[tuple[tuple, dict]]:
    calls = []

    def fake_run(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(server_main.uvicorn, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["aida-server", *argv])
    monkeypatch.setenv("AIDA_API_TOKEN", "test-api-token")
    server_main.main()
    return calls


def test_tls_cli_arguments_pass_to_normal_uvicorn(monkeypatch):
    calls = invoke_main(monkeypatch, ["--ssl-certfile", "cert.pem", "--ssl-keyfile", "key.pem"])

    _, kwargs = calls[0]
    assert kwargs["ssl_certfile"] == "cert.pem"
    assert kwargs["ssl_keyfile"] == "key.pem"


def test_tls_env_arguments_pass_to_reload_uvicorn(monkeypatch):
    monkeypatch.setenv("AIDA_SSL_CERTFILE", "env-cert.pem")
    monkeypatch.setenv("AIDA_SSL_KEYFILE", "env-key.pem")

    calls = invoke_main(monkeypatch, ["--reload"])

    _, kwargs = calls[0]
    assert kwargs["reload"] is True
    assert kwargs["ssl_certfile"] == "env-cert.pem"
    assert kwargs["ssl_keyfile"] == "env-key.pem"


def test_tls_arguments_are_omitted_without_filepair(monkeypatch):
    calls = invoke_main(monkeypatch, [])

    _, kwargs = calls[0]
    assert "ssl_certfile" not in kwargs
    assert "ssl_keyfile" not in kwargs


@pytest.mark.parametrize(
    ("argv", "env_name"),
    [
        (["--ssl-certfile", "cert.pem"], None),
        (["--ssl-keyfile", "key.pem"], None),
        ([], "AIDA_SSL_CERTFILE"),
        ([], "AIDA_SSL_KEYFILE"),
    ],
)
def test_tls_certfile_and_keyfile_are_required_together(monkeypatch, capsys, argv, env_name):
    if env_name is not None:
        monkeypatch.setenv(env_name, "one-side.pem")

    with pytest.raises(SystemExit) as excinfo:
        invoke_main(monkeypatch, argv)

    assert excinfo.value.code == 2
    assert "--ssl-certfile and --ssl-keyfile must be set together" in capsys.readouterr().err
