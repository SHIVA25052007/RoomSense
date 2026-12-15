"""RoomSense development entry point."""

from __future__ import annotations

import os

from backend.app import create_app

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "0").strip().lower() in {"1", "true", "yes"}
    print("\n  RoomSense is starting")
    print(f"  Local:   http://127.0.0.1:{port}")
    print("  Phone:   use an HTTPS tunnel or your computer's LAN address")
    print("  Stop:    Ctrl+C\n")
    app.run(host="0.0.0.0", port=port, debug=debug)
