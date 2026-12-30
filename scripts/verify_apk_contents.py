#!/usr/bin/env python3
"""Verify Android APK and Python modules stored in Chaquopy's app.imy archive."""
from __future__ import annotations

import sys
import zipfile
from io import BytesIO
from pathlib import Path

apk = Path(sys.argv[1])
if not apk.is_file() or apk.stat().st_size == 0:
    raise SystemExit(f"APK missing or empty: {apk}")

with zipfile.ZipFile(apk) as zf:
    names = zf.namelist()
    arm64_entries = [n for n in names if n.startswith("lib/arm64-v8a/")]
    x86_64_entries = [n for n in names if n.startswith("lib/x86_64/")]
    if not arm64_entries:
        raise SystemExit("FAIL: APK has no arm64-v8a native libraries")
    if "AndroidManifest.xml" not in names:
        raise SystemExit("FAIL: Android manifest missing")
    app_archive = next((n for n in names if n == "assets/chaquopy/app.imy"), None)
    if not app_archive:
        raise SystemExit("FAIL: Chaquopy app.imy missing")
    required_assets = [
        "assets/strategy_main_config.json",
        "assets/strategy_ai_industry_config.json",
        "assets/nse50_symbols.json",
    ]
    missing_assets = [a for a in required_assets if a not in names]
    if missing_assets:
        raise SystemExit("FAIL: missing APK assets: " + ", ".join(missing_assets))
    has_icon = any("jsr_ram_lalla" in n for n in names)
    payload = zf.read(app_archive)

try:
    with zipfile.ZipFile(BytesIO(payload)) as pyzip:
        py_names = pyzip.namelist()
except zipfile.BadZipFile:
    raise SystemExit("FAIL: Chaquopy app.imy is not a readable ZIP archive; inspect Chaquopy packaging format")


def contains_module(module: str) -> bool:
    candidates = {module, module[:-3] + ".pyc"}
    return any(n in candidates or any(n.endswith("/" + candidate) for candidate in candidates) for n in py_names)


required = {
    "original BreezeTrading.py": "BreezeTrading.py",
    "Android runtime probe": "android_runtime_probe.py",
    "PAPER bridge": "paper_bridge.py",
    "Mobile engine bridge": "mobile_engine_bridge.py",
    "Config bridge": "config_bridge.py",
}
missing = [label for label, module in required.items() if not contains_module(module)]
if missing:
    print("Python archive entries (sample):")
    print("\n".join(py_names[:200]))
    raise SystemExit("FAIL: missing from Chaquopy app.imy: " + ", ".join(missing))

print(f"PASS: APK structural checks ({apk.stat().st_size:,} bytes)")
print(f"PASS: {len(arm64_entries)} arm64-v8a native entries, {len(x86_64_entries)} x86_64 native entries")
print(f"PASS: Shri Ram launcher icon asset present: {has_icon}")
print("PASS: original engine, runtime probe, PAPER bridge, mobile engine bridge, config bridge, assets, and manifest packaged")
print("LIMIT: this does not prove imports succeed on a physical Android device or that broker feeds work")
