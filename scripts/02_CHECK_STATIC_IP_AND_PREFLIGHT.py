#!/usr/bin/env python3
"""Read-only Windows VPS preflight checker for JSR / ICICI Breeze.

Prints public IPv4 (to whitelist on ICICI Breeze portal), IST clock time,
available disk/RAM, Python version, and BreezeTrading.py status.
Never prints secrets and never places orders.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))


def fetch_public_ip() -> str:
    for url in ("https://api.ipify.org?format=json", "https://ipv4.icanhazip.com"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "JSR-VPS-Preflight/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = resp.read().decode("utf-8", errors="ignore").strip()
            if raw.startswith("{"):
                return str(json.loads(raw).get("ip", "")).strip()
            return raw
        except Exception:
            continue
    return "UNKNOWN"


def check_breeze_reachable() -> bool:
    try:
        req = urllib.request.Request(
            "https://api.icicidirect.com/apiuser/home",
            headers={"User-Agent": "JSR-VPS-Preflight/1.0"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False


def main() -> int:
    print("=" * 60)
    print("  JSR WINDOWS VPS PREFLIGHT CHECK (READ-ONLY)")
    print("=" * 60)
    print(f"OS             : {platform.platform()}")
    print(f"Python         : {sys.version.split()[0]}")
    print(f"UTC Time       : {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"IST Time       : {datetime.now(IST).strftime('%Y-%m-%d %H:%M:%S')}")

    ip = fetch_public_ip()
    print(f"Public IPv4    : {ip}")
    print("  -> Whitelist THIS exact IPv4 on https://api.icicidirect.com/apiuser/home")

    total, used, free = shutil.disk_usage(Path.cwd())
    print(f"Disk Free      : {free / (1024**3):.1f} GB / {total / (1024**3):.1f} GB")

    reachable = check_breeze_reachable()
    print(f"Breeze Host OK : {'YES' if reachable else 'NO (check firewall/internet)'}")

    env_present = {k: bool(os.environ.get(k)) for k in ("BREEZE_API_KEY", "BREEZE_API_SECRET", "BREEZE_SESSION_TOKEN")}
    print(f"Env Vars Set   : {env_present}")

    engine_file = Path("BreezeTrading.py")
    print(f"Engine Present : {'YES' if engine_file.is_file() else 'NO (copy BreezeTrading.py into this folder)'}")
    if engine_file.is_file():
        text = engine_file.read_text(encoding="utf-8", errors="ignore")
        locked = "LIVE_EXECUTION_CERTIFIED = False" in text
        print(f"Safety Lock    : {'LIVE_EXECUTION_CERTIFIED = False' if locked else 'CHECK MANUALLY'}")

    print("=" * 60)
    print("Preflight finished. No orders placed. No secrets printed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
