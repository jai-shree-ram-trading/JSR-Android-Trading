"""Android PAPER bridge. Broker and live-order actions remain fail-closed."""
from __future__ import annotations
import json
from typing import Any

from python_core.icici_order_simulator import run_offline_order_simulation
from python_core.ohlc_execution import calculate_entry_fill, simulate_ohlc_exit
from android_bridge.android_runtime_probe import run_runtime_probe
from android_bridge.original_engine_gate import inspect_engine

BUILD_MODE = "PAPER_ONLY"
LIVE_CERTIFIED = False
BROKER_CONNECTED = False


def status() -> dict:
    engine = inspect_engine()
    return {
        "ok": True,
        "build_mode": BUILD_MODE,
        "live_certified": LIVE_CERTIFIED,
        "broker_connected": BROKER_CONNECTED,
        "broker_orders_submitted": 0,
        "original_engine_ready": engine["ready_to_run_original_paper_engine"],
        "capabilities": ["offline_order_simulation", "ohlc_entry_fill_model", "ohlc_exit_model", "android_runtime_probe", "original_engine_readiness_check"],
    }


def handle(request: dict[str, Any]) -> dict:
    if not isinstance(request, dict):
        raise ValueError("request must be a JSON object")
    action = request.get("action")
    if action == "status":
        return status()
    if action == "original_engine_preflight":
        return inspect_engine()
    if action == "android_runtime_probe":
        return {"mode": "PAPER_ONLY", "probe": run_runtime_probe().as_dict(), "broker_contacted": False}
    if action == "offline_order_simulation":
        return run_offline_order_simulation()
    if action == "entry_fill":
        allowed = {"mode", "side", "candle", "signal_time", "slippage_pct", "movement_pct", "previous_close", "day_open"}
        missing = sorted(allowed - request.keys())
        if missing:
            raise ValueError("missing entry_fill fields: " + ", ".join(missing))
        price, stamp = calculate_entry_fill(**{k: request[k] for k in allowed})
        return {"mode": "PAPER_ONLY", "fill_price": price, "fill_time": stamp, "broker_order_submitted": False}
    if action == "exit_simulation":
        allowed = {"candles", "side", "entry_price", "target_pct", "stop_pct", "trail_activation_pct", "trail_distance_pct", "slippage_pct", "squareoff_candle"}
        missing = sorted(allowed - request.keys())
        if missing:
            raise ValueError("missing exit_simulation fields: " + ", ".join(missing))
        result = simulate_ohlc_exit(**{k: request[k] for k in allowed})
        return {"mode": "PAPER_ONLY", "result": result, "broker_order_submitted": False}
    if action in {"place_order", "modify_order", "cancel_order", "square_off", "connect_broker", "live_trade"}:
        raise PermissionError("LIVE/BROKER actions are disabled in this Android port")
    raise ValueError(f"unsupported action: {action!r}")


def handle_json(line: str) -> str:
    try:
        return json.dumps({"success": True, "data": handle(json.loads(line))}, separators=(",", ":"), default=str)
    except Exception as exc:
        return json.dumps({"success": False, "error": str(exc), "live_certified": False}, separators=(",", ":"))
