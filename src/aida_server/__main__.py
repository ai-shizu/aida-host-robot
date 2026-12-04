"""`aida-server` / `python -m aida_server` エントリポイント。"""

from __future__ import annotations

import argparse
import os

import uvicorn

from .api import create_app
from .facilitator import FacilitatorService


def main() -> None:
    parser = argparse.ArgumentParser(description="AIDA LLM facilitator + Jev server")
    parser.add_argument("--host", default=os.getenv("AIDA_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("AIDA_PORT", "8000")))
    parser.add_argument("--memory-path", default=os.getenv("AIDA_MEMORY_PATH", ""))
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()

    service = FacilitatorService(memory_path=args.memory_path or None)
    app = create_app(service)
    uvicorn.run(app, host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
