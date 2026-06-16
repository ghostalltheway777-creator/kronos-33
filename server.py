#!/usr/bin/env python3
"""
Kronos Server — headless entry til cloud-hosting (Linux).
Starter kun FastAPI. Cloudflare-tunnelen kører som separat
systemd-service, og der åbnes intet browser-vindue.
"""
import os

os.environ.setdefault("PYTHONUTF8", "1")

PORT = int(os.environ.get("KRONOS_PORT", "7890"))
os.environ["KRONOS_PORT"] = str(PORT)

from webui.app import run

if __name__ == "__main__":
    run(host="0.0.0.0", port=PORT)
