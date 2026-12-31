#!/usr/bin/env python3
"""Inspect the bundled original engine's CLI contract without importing or executing it.

This is deliberately a static compatibility check, not a simulated trade or a claim
that the engine's PAPER lifecycle has run.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

ENGINE = Path("app/src/main/python/original_engine/BreezeTrading.py")
REQUIRED_FLAGS = {
    "--backtest",
    "--holding-days",
    "--live-shadow-historical",
    "--historical-interval",
    "--universe",
    "--auto-paper-market",
    "--auto-industry-paper-market",
}


def main() -> int:
    if not ENGINE.is_file():
        raise SystemExit(f"FAIL: original engine source missing: {ENGINE}")
    source = ENGINE.read_text(encoding="utf-8-sig")
    tree = ast.parse(source, filename=str(ENGINE))
    functions = {
        node.name for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    if "main" not in functions:
        raise SystemExit("FAIL: original engine has no main() entry point")

    flags: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                if arg.value.startswith("--"):
                    flags.add(arg.value)
        for kw in node.keywords:
            if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                if kw.value.value.startswith("--"):
                    flags.add(kw.value.value)

    missing = sorted(REQUIRED_FLAGS - flags)
    report = {
        "engine_source": str(ENGINE),
        "main_entrypoint_present": True,
        "required_bridge_flags_found": sorted(REQUIRED_FLAGS & flags),
        "missing_bridge_flags": missing,
        "validation": "PASS" if not missing else "FAIL",
        "execution_performed": False,
        "paper_trade_claimed": False,
        "live_execution_enabled": False,
    }
    print(json.dumps(report, indent=2))
    if missing:
        raise SystemExit("FAIL: Android bridge flags do not match original engine CLI")
    print("PASS: original engine CLI contract matches the Android bridge (static only)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
