#!/usr/bin/env python3
"""Verify Android APK and Python modules stored in Chaquopy's app.imy archive."""
from __future__ import annotations
import sys
import zipfile
from pathlib import Path
from io import BytesIO

apk = Path(sys.argv[1])
if not apk.is_file() or apk.stat().st_size == 0:
    raise SystemExit(f"APK missing or empty: {apk}")

with zipfile.ZipFile(apk) as zf:
    names = zf.namelist()
    abi_entries = [n for n in names if n.startswith("lib/arm64-v8a/")]
    if not abi_entries:
        raise SystemExit("FAIL: APK has no arm64-v8a native libraries")
    if "AndroidManifest.xml" not in names:
        raise SystemExit("FAIL: Android manifest missing")
    app_archive = next((n for n in names if n == "assets/chaquopy/app.imy"), None)
    if not app_archive:
        raise SystemExit("FAIL: Chaquopy app.imy missing")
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
}
missing = [label for label, module in required.items() if not contains_module(module)]
if missing:
    print("Python archive entries (sample):")
    print("\n".join(py_names[:200]))
    raise SystemExit("FAIL: missing from Chaquopy app.imy: " + ", ".join(missing))

print(f"PASS: APK structural checks ({apk.stat().st_size:,} bytes)")
print(f"PASS: {len(abi_entries)} arm64-v8a native entries")
print("PASS: original engine, runtime probe, PAPER bridge, and manifest packaged")
print("LIMIT: this does not prove imports succeed on a physical Android device or that broker feeds work")
