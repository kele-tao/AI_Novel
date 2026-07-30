"""
AI Novelist — entry point.

All real code lives under `app/`. This file just builds the Flask app and
runs the dev server. Override host/port via env vars if needed.
"""
import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    host = os.environ.get("AI_NOVEL_HOST", "0.0.0.0")
    port = int(os.environ.get("AI_NOVEL_PORT", "5000"))
    print("=" * 60)
    print(" AI Novelist v2.0 (refactored) — Writer's Atelier")
    print(f" Open http://127.0.0.1:{port} in your browser.")
    print("=" * 60)
    app.run(host=host, port=port, debug=False)
