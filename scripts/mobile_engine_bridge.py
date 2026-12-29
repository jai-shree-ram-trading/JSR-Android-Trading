""""Android-safe entry points for the original JSR engine.

Only allowlisted PAPER and HISTORICAL modes are exposed. No LIVE order path exists here.
The engine remains authoritative; this adapter only invokes its existing CLI entry points.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import date
from pathlib import Path

_ENGINE_DIR = Path(__file__).resolve().parent.parent / "original_engine"
_ENGINE_FILE = _ENGINE_DIR / "BreezeTrading.py"
_LOCK = threading.RLock()
_STATE = {
    "status": "IDLE",
    "mode": None,
    "started_at": None,
    "finished_at": None,
    "message": "Ready",
    "return_code": None,
}
_WORKER = None
_BLOCKED_LIVE_ARGS = {"--orders", "--auto-live-market", "--auto-industry-live-market", "--i-understand-live"}


def _iso_day(value: str) -> str:
    parsed = date.fromisoformat(str(value).strip())
    return parsed.isoformat()


def _run_allowlisted(mode: str, args: list[str]) -> dict:
    global _WORKER
    # Reject unsafe requests before touching engine files so this guard is
    # independently testable and remains effective even if packaging is broken.
    if any(x in _BLOCKED_LIVE_ARGS for x in args):
        raise RuntimeError("LIVE execution arguments are blocked by the Android bridge.")
    with _LOCK:
        if _WORKER is not None and _WORKER.is_alive():
            raise RuntimeError("Another JSR engine task is already running.")
        if not _ENGINE_FILE.is_file():
            raise RuntimeError("Original BreezeTrading.py is missing from the packaged engine.")
        _STATE.update(status="STARTING", mode=mode, started_at=time.time(),
                      finished_at=None, message="Starting original JSR engine", return_code=None)

        def worker():
            old_argv = list(sys.argv)
            old_cwd = os.getcwd()
            try:
                if str(_ENGINE_DIR) not in sys.path:
                    sys.path.insert(0, str(_ENGINE_DIR))
                os.chdir(str(_ENGINE_DIR))
                import BreezeTrading
                sys.argv = [str(_ENGINE_FILE)] + list(args)
                with _LOCK:
                    _STATE.update(status="RUNNING", message="Original JSR engine is running")
                BreezeTrading.main()
                with _LOCK:
                    _STATE.update(status="COMPLETED", message="Engine task completed", return_code=0)
            except BaseException as exc:
                with _LOCK:
                    _STATE.update(status="ERROR", message=f"{type(exc).__name__}: {exc}", return_code=1)
            finally:
                sys.argv = old_argv
                os.chdir(old_cwd)
                with _LOCK:
                    _STATE["finished_at"] = time.time()

        _WORKER = threading.Thread(target=worker, name="JSR-Original-Engine", daemon=True)
        _WORKER.start()
        return get_status()


def start_historical_replay(start: str, end: str, universe: str = "NSE50",
                            interval: str = "1minute") -> dict:
    start, end = _iso_day(start), _iso_day(end)
    if end < start:
        raise ValueError("End date cannot be before start date.")
    if universe not in {"NSE50", "NSE100", "NSE200", "NSE500", "NSE_ALL_EQ"}:
        raise ValueError("Unsupported NSE universe.")
    if interval not in {"1minute", "1second", "full", "hybrid"}:
        raise ValueError("Unsupported historical interval.")
    return _run_allowlisted("HISTORICAL_REPLAY", [
        "--live-shadow-historical", start, end,
        "--historical-interval", interval, "--universe", universe,
    ])


def start_historical_backtest(holding_days: int = 5) -> dict:
    holding_days = int(holding_days)
    if not 1 <= holding_days <= 365:
        raise ValueError("Holding days must be between 1 and 365.")
    return _run_allowlisted("HISTORICAL_BACKTEST", [
        "--backtest", "--holding-days", str(holding_days),
    ])


def start_live_market_paper(universe: str = "NSE50") -> dict:
    if universe not in {"NSE50", "NSE100", "NSE200", "NSE500", "NSE_ALL_EQ"}:
        raise ValueError("Unsupported NSE universe.")
    return _run_allowlisted("LIVE_MARKET_PAPER", [
        "--auto-paper-market", "--universe", universe,
    ])


def get_status() -> str:
    with _LOCK:
        return json.dumps(dict(_STATE), ensure_ascii=False)
