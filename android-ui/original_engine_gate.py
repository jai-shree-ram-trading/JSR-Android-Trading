"""Read-only readiness report for the bundled original engine.

This module deliberately does not start the engine, authenticate with Breeze,
open sockets, or submit orders. It reports blockers so the UI cannot imply
that a PAPER monitor is running when the original strategy is not integrated.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path


def inspect_engine() -> dict:
    root = Path(__file__).resolve().parents[1] / "original_engine"
    source = root / "BreezeTrading.py"
    core = root / "core.py"
    modules = root / "app_modules"
    blockers: list[str] = []
    if not source.is_file() or not core.is_file() or not modules.is_dir():
        blockers.append("Original engine bundle is incomplete.")
    if os.name != "nt":
        blockers.append("Windows DPAPI and user32/kernel32 calls still need Android replacements.")
    try:
        sdk = importlib.util.find_spec("breeze_connect") is not None
    except (ImportError, ValueError):
        sdk = False
    if not sdk:
        blockers.append("Breeze SDK is not installed or verified in this Android runtime.")
    live_locked = False
    if source.is_file():
        text = source.read_text(encoding="utf-8", errors="ignore")
        live_locked = "LIVE_EXECUTION_CERTIFIED = False" in text
    if not live_locked:
        blockers.append("Could not confirm the original live-execution safety lock.")
    blockers.append("Original run_auto_paper_market lifecycle is not yet wired to the Android service.")
    return {
        "ready_to_run_original_paper_engine": False,
        "engine_bundle_present": source.is_file() and core.is_file() and modules.is_dir(),
        "breeze_sdk_available": sdk,
        "live_execution_locked": live_locked,
        "broker_contacted": False,
        "orders_submitted": False,
        "blockers": blockers,
    }
