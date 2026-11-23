"""
AI Novelist — web entry point.

    python main.py            # http://127.0.0.1:5000
    AI_NOVEL_MOCK=0 AI_NOVEL_API_KEY=sk-... python main.py   # real model

The web process also hosts the worker thread in the private deployment shape;
set AI_NOVEL_WORKER=0 to run a pure web process (SaaS shape, worker.py separate).
"""
from __future__ import annotations

import argparse
import os

from app import create_app
from app.config import settings


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Novelist server")
    parser.add_argument("--host", default=settings.host)
    parser.add_argument("--port", type=int, default=settings.port)
    parser.add_argument("--no-worker", action="store_true", help="run web only")
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    app = create_app(start_worker=not args.no_worker)
    print("=" * 66)
    print(" AI Novelist " + settings.version + " — 长篇小说创作工作台")
    print(" 模式: " + ("本地模拟模型（无需 API Key）" if settings.mock_mode else "真实模型 " + settings.llm_model))
    print(" 地址: http://127.0.0.1:" + str(args.port))
    print("=" * 66)
    app.run(host=args.host, port=args.port, debug=args.debug, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
