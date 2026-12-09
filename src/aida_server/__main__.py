"""`aida-server` / `python -m aida_server` エントリポイント。"""

from __future__ import annotations

import argparse
import os
import secrets

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="AIDA LLM facilitator + Jev server")
    parser.add_argument("--host", default=os.getenv("AIDA_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("AIDA_PORT", "8000")))
    parser.add_argument("--memory-path", default=None)
    parser.add_argument("--api-token", default=None)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()

    if args.memory_path is not None:
        os.environ["AIDA_MEMORY_PATH"] = args.memory_path

    configured_token = args.api_token or os.getenv("AIDA_API_TOKEN")
    api_token = configured_token or secrets.token_urlsafe(24)
    os.environ["AIDA_API_TOKEN"] = api_token
    if configured_token is None:
        print(f"AIDA API token (set AIDA_API_TOKEN to reuse): {api_token}", flush=True)

    if args.reload:
        uvicorn.run("aida_server.api:create_app", factory=True, host=args.host, port=args.port, reload=True)
        return

    from .api import create_app
    from .facilitator import FacilitatorService

    service = FacilitatorService(memory_path=args.memory_path)
    app = create_app(service, api_token=api_token)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
