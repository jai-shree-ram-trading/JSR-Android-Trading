"""Android-safe entry points for the original JSR engine.

Only allowlisted PAPER and HISTORICAL modes are exposed. No LIVE order path exists here.
The engine remains authoritative; this adapter only invokes its existing CLI entry points.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import threading
import time
from datetime import date
from pathlib import Path

_ENGINE_DIR = Path(__file__).resolve().parent.parent / "original_engine"
_ENGINE_SOURCE_FILE = _ENGINE_DIR / "BreezeTrading.py"
_ENGINE_BYTECODE_FILE = _ENGINE_DIR / "BreezeTrading.pyc"
# Chaquopy compiles bundled Python sources to .pyc inside app.imy.
_ENGINE_FILE = _ENGINE_SOURCE_FILE if _ENGINE_SOURCE_FILE.is_file() else _ENGINE_BYTECODE_FILE
_LOCK = threading.RLock()
_STATE = {
    "status": "IDLE",
    "mode": None,
    "started_at": None,
    "finished_at": None,
    "message": "Ready",
    "return_code": None,
    "live_locked": True,
}
_RUNTIME_DATA_DIR: Path | None = None
_RUNTIME_CREDENTIALS: dict[str, str] = {}
_CREDENTIAL_ENV_KEYS = (
    "BREEZE_API_KEY",
    "BREEZE_API_SECRET",
    "BREEZE_SESSION_TOKEN",
)
_MUTABLE_REL_PATHS = (
    "app_modules/user_default_config.json",
    "Data/AI_Industry_Trader/Config.json",
    "Config/NSE50.csv",
)
_WORKER = None
_ALLOWED_UNIVERSES = {"NSE50", "NSE100", "NSE200", "NSE500", "NSE_ALL_EQ"}
_ALLOWED_INTERVALS = {"1minute", "1second", "full", "hybrid"}
_BLOCKED_LIVE_ARGS = {
    "--orders",
    "--auto-live-market",
    "--auto-industry-live-market",
    "--i-understand-live",
}


def configure_runtime(
    data_dir: str | None = None,
    api_key: str | None = None,
    api_secret: str | None = None,
    session_token: str | None = None,
) -> str:
    """Configure writable Android storage and in-memory Breeze credentials.

    Credentials are kept strictly in process memory for the active worker call
    and are never written to disk, JSON configs, logs, or status payloads.
    """
    global _RUNTIME_DATA_DIR
    with _LOCK:
        if data_dir is not None:
            cleaned_dir = str(data_dir).strip()
            if not cleaned_dir:
                raise ValueError("data_dir cannot be empty.")
            target = Path(cleaned_dir).expanduser().resolve()
            target.mkdir(parents=True, exist_ok=True)
            _seed_mutable_files(target)
            _RUNTIME_DATA_DIR = target

        for env_key, raw_value in (
            ("BREEZE_API_KEY", api_key),
            ("BREEZE_API_SECRET", api_secret),
            ("BREEZE_SESSION_TOKEN", session_token),
        ):
            if raw_value is None:
                continue
            value = str(raw_value).strip()
            if value:
                _RUNTIME_CREDENTIALS[env_key] = value
            else:
                _RUNTIME_CREDENTIALS.pop(env_key, None)

        return json.dumps({
            "data_dir_configured": _RUNTIME_DATA_DIR is not None,
            "data_dir": str(_RUNTIME_DATA_DIR) if _RUNTIME_DATA_DIR else None,
            "credentials_present": {
                key: bool(_RUNTIME_CREDENTIALS.get(key))
                for key in _CREDENTIAL_ENV_KEYS
            },
            "live_locked": True,
        }, ensure_ascii=False)


def clear_runtime_credentials() -> str:
    """Clear any in-memory Breeze credentials immediately."""
    with _LOCK:
        _RUNTIME_CREDENTIALS.clear()
        return json.dumps({
            "credentials_present": {key: False for key in _CREDENTIAL_ENV_KEYS},
            "live_locked": True,
        }, ensure_ascii=False)


def _redirect_engine_paths(mod, runtime_dir: Path) -> None:
    """Redirect BreezeTrading writable paths into Android filesDir without editing engine source."""
    cfg = runtime_dir / "Config"
    app_data = runtime_dir / "Data"
    cfg.mkdir(parents=True, exist_ok=True)
    app_data.mkdir(parents=True, exist_ok=True)
    hist_cache = app_data / "Historical_Data"
    ytd_cache = hist_cache / "2_YTD_Historical_Data"
    updates = {
        "ROOT": runtime_dir,
        "CONFIG_DIR": cfg,
        "APP_DATA": app_data,
        "HISTORICAL_CACHE": hist_cache,
        "ONE_SHARE_HISTORICAL_CACHE": hist_cache / "1_One_Share",
        "YTD_HISTORICAL_CACHE": ytd_cache,
        "HISTORICAL_YEAR_DIR": ytd_cache,
        "HISTORICAL_MONTH_DIR": ytd_cache,
        "MONTHLY_WORKBOOK_DIR": ytd_cache,
    }
    for attr, target in updates.items():
        if hasattr(mod, attr):
            setattr(mod, attr, target)


def _seed_mutable_files(target_dir: Path) -> None:
    """Copy default mutable config/data files once from read-only APK assets."""
    if not _ENGINE_DIR.is_dir():
        return
    for rel in _MUTABLE_REL_PATHS:
        src = _ENGINE_DIR / rel
        dst = target_dir / rel
        if src.is_file() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def _iso_day(value: str) -> str:
    parsed = date.fromisoformat(str(value).strip())
    return parsed.isoformat()


def _engine_import_spec():
    """Find the original engine whether stored as a file or inside Chaquopy app.imy."""
    engine_dir = str(_ENGINE_DIR)
    if engine_dir not in sys.path:
        sys.path.insert(0, engine_dir)
    try:
        return importlib.util.find_spec("BreezeTrading")
    except (ImportError, ValueError):
        return None


def _engine_is_available() -> bool:
    return _ENGINE_FILE.is_file() or _engine_import_spec() is not None


def _has_blocked_live_args(args: list[str]) -> bool:
    for idx, token in enumerate(args):
        if token in _BLOCKED_LIVE_ARGS:
            return True
        if token == "--mode=live":
            return True
        if token == "--mode" and idx + 1 < len(args) and str(args[idx + 1]).strip().lower() == "live":
            return True
    return False


def _run_allowlisted(mode: str, args: list[str]) -> str:
    global _WORKER
    # Reject unsafe requests before touching engine files so this guard is
    # independently testable and remains effective even if packaging is broken.
    if _has_blocked_live_args(args):
        raise RuntimeError("LIVE execution arguments are blocked by the Android bridge.")
    with _LOCK:
        if _WORKER is not None and _WORKER.is_alive():
            raise RuntimeError("Another JSR engine task is already running.")
        if not _engine_is_available():
            raise RuntimeError("Original BreezeTrading module is missing from the packaged engine.")
        runtime_dir = _RUNTIME_DATA_DIR
        credentials_snapshot = dict(_RUNTIME_CREDENTIALS)
        _STATE.update(
            status="STARTING",
            mode=mode,
            started_at=time.time(),
            finished_at=None,
            message="Starting original JSR engine",
            return_code=None,
            live_locked=True,
        )

        def worker() -> None:
            old_argv = list(sys.argv)
            old_cwd = os.getcwd()
            old_env = {k: os.environ.get(k) for k in (*_CREDENTIAL_ENV_KEYS, "JSR_DATA_DIR")}
            try:
                if str(_ENGINE_DIR) not in sys.path:
                    sys.path.insert(0, str(_ENGINE_DIR))
                if runtime_dir is not None:
                    runtime_dir.mkdir(parents=True, exist_ok=True)
                    os.environ["JSR_DATA_DIR"] = str(runtime_dir)
                    os.chdir(str(runtime_dir))
                else:
                    os.chdir(str(_ENGINE_DIR))
                for key, value in credentials_snapshot.items():
                    os.environ[key] = value
                import BreezeTrading
                if runtime_dir is not None:
                    _redirect_engine_paths(BreezeTrading, runtime_dir)
                engine_entry = getattr(BreezeTrading, "__file__", None) or str(_ENGINE_FILE)
                sys.argv = [str(engine_entry)] + list(args)
                with _LOCK:
                    _STATE.update(status="RUNNING", message="Original JSR engine is running")
                BreezeTrading.main()
                with _LOCK:
                    _STATE.update(status="COMPLETED", message="Engine task completed", return_code=0)
            except BaseException as exc:
                with _LOCK:
                    _STATE.update(status="ERROR", message=f"{type(exc).__name__}: {exc}", return_code=1)
            finally:
                credentials_snapshot.clear()
                for key, previous in old_env.items():
                    if previous is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = previous
                sys.argv = old_argv
                os.chdir(old_cwd)
                with _LOCK:
                    _STATE["finished_at"] = time.time()

        _WORKER = threading.Thread(target=worker, name="JSR-Original-Engine", daemon=True)
        _WORKER.start()
        return get_status()


def start_historical_replay(
    start: str,
    end: str,
    universe: str = "NSE50",
    interval: str = "1minute",
) -> str:
    start, end = _iso_day(start), _iso_day(end)
    if end < start:
        raise ValueError("End date cannot be before start date.")
    if universe not in _ALLOWED_UNIVERSES:
        raise ValueError("Unsupported NSE universe.")
    if interval not in _ALLOWED_INTERVALS:
        raise ValueError("Unsupported historical interval.")
    return _run_allowlisted("HISTORICAL_REPLAY", [
        "--live-shadow-historical", start, end,
        "--historical-interval", interval, "--universe", universe,
    ])


def start_historical_backtest(holding_days: int = 5) -> str:
    holding_days = int(holding_days)
    if not 1 <= holding_days <= 365:
        raise ValueError("Holding days must be between 1 and 365.")
    return _run_allowlisted("HISTORICAL_BACKTEST", [
        "--backtest", "--holding-days", str(holding_days),
    ])


def start_live_market_paper(universe: str = "NSE50") -> str:
    if universe not in _ALLOWED_UNIVERSES:
        raise ValueError("Unsupported NSE universe.")
    return _run_allowlisted("LIVE_MARKET_PAPER", [
        "--auto-paper-market", "--universe", universe,
    ])


def start_ai_industry_paper(universe: str = "NSE50") -> str:
    if universe not in _ALLOWED_UNIVERSES:
        raise ValueError("Unsupported NSE universe.")
    return _run_allowlisted("AI_INDUSTRY_PAPER", [
        "--auto-industry-paper-market", "--universe", universe,
    ])


def get_engine_summary() -> str:
    # Android packages Python modules as .pyc in Chaquopy's app.imy archive.
    # The build-time original_engine_gate separately verifies the source-level
    # LIVE_EXECUTION_CERTIFIED = False invariant. At runtime, the Android bridge
    # exposes only allowlisted PAPER/HISTORICAL entry points and blocks LIVE args.
    engine_present = _engine_is_available()
    live_locked = engine_present and True
    with _LOCK:
        state_copy = dict(_STATE)
        runtime_dir = str(_RUNTIME_DATA_DIR) if _RUNTIME_DATA_DIR else None
        creds_present = {key: bool(_RUNTIME_CREDENTIALS.get(key)) for key in _CREDENTIAL_ENV_KEYS}
    return json.dumps({
        "engine_present": engine_present,
        "live_execution_locked": live_locked,
        "data_dir_configured": runtime_dir is not None,
        "data_dir": runtime_dir,
        "credentials_present": creds_present,
        "allowed_universes": sorted(_ALLOWED_UNIVERSES),
        "allowed_intervals": sorted(_ALLOWED_INTERVALS),
        "state": state_copy,
    }, ensure_ascii=False)


def get_status() -> str:
    with _LOCK:
        return json.dumps(dict(_STATE), ensure_ascii=False)
_LAST_SNAPSHOT = None


def _safe_float(value):
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _extract_quote_entry(resp):
    """Extract real LTP and % change from Breeze get_quotes response without fabricating."""
    if not isinstance(resp, dict):
        return None
    rows = resp.get("Success")
    if not isinstance(rows, list) or not rows:
        return None
    row = rows[0] if isinstance(rows[0], dict) else {}
    ltp = _safe_float(row.get("ltp"))
    if ltp is None:
        return None
    prev = _safe_float(row.get("previous_close"))
    chg_pct = _safe_float(row.get("ltp_percent_change"))
    if chg_pct is None and prev and prev > 0:
        chg_pct = ((ltp - prev) / prev) * 100.0
    return {
        "ltp": round(ltp, 2),
        "prev_close": round(prev, 2) if prev is not None else None,
        "chg_pct": round(chg_pct, 2) if chg_pct is not None else None,
    }


def _breeze_rest_get(path: str, body_dict: dict, headers: dict, timeout: int = 12) -> dict:
    """Direct HTTPS GET with JSON body to api.icicidirect.com (avoids SDK SecurityMaster.zip crash)."""
    import http.client
    import ssl
    payload = json.dumps(body_dict, separators=(",", ":"))
    conn = http.client.HTTPSConnection("api.icicidirect.com", timeout=timeout, context=ssl.create_default_context())
    try:
        conn.request("GET", path, body=payload.encode("utf-8"), headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw) if raw.strip() else {}
        except ValueError:
            return {"Status": resp.status, "Error": f"Non-JSON response (HTTP {resp.status})"}
        if isinstance(data, dict) and resp.status >= 400 and not data.get("Error"):
            data["Error"] = f"HTTP {resp.status}"
        return data if isinstance(data, dict) else {"Status": resp.status, "Error": "Unexpected response format"}
    finally:
        conn.close()


def _breeze_signed_headers(api_key: str, api_secret: str, session_token: str, body_dict: dict) -> dict:
    """Official ICICI Breeze v1 SHA-256 checksum header."""
    import hashlib
    from datetime import datetime, timezone
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    payload = json.dumps(body_dict, separators=(",", ":"))
    checksum = hashlib.sha256((ts + payload + api_secret).encode("utf-8")).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-Checksum": "token " + checksum,
        "X-Timestamp": ts,
        "X-AppKey": api_key,
        "X-SessionToken": session_token,
    }


def _breeze_exchange_session(api_key: str, api_session: str) -> str:
    """Exchange daily API_Session for X-SessionToken via official /customerdetails REST API."""
    body = {"SessionToken": api_session, "AppKey": api_key}
    resp = _breeze_rest_get(
        "/breezeapi/api/v1/customerdetails",
        body,
        {"Content-Type": "application/json"},
    )
    success = resp.get("Success")
    if isinstance(success, dict) and success.get("session_token"):
        return str(success["session_token"]).strip()
    err = resp.get("Error") or resp.get("Message") or f"HTTP {resp.get('Status', 'unknown')}"
    raise RuntimeError(f"Breeze session exchange failed: {err}")


def fetch_breeze_snapshot(symbols_json: str = "[]") -> str:
    """Read-only ICICI Breeze REST v1 account, holdings, indices & top watchlist quotes fetch.

    Uses direct Breeze HTTPS REST API so Android/Chaquopy never hits breeze-connect==1.0.13's
    SecurityMaster.zip / get_stock_token_value crash. Zero order placement calls exist here.
    """
    global _LAST_SNAPSHOT
    import time
    with _LOCK:
        creds = dict(_RUNTIME_CREDENTIALS)
    api_key = (creds.get("BREEZE_API_KEY") or "").strip()
    api_secret = (creds.get("BREEZE_API_SECRET") or "").strip()
    api_session = (creds.get("BREEZE_SESSION_TOKEN") or "").strip()

    if not api_key or not api_secret or not api_session:
        creds.clear()
        return json.dumps({
            "ok": False,
            "error": "Breeze API Key, Secret, or today's Session Token missing in runtime bridge.",
            "timestamp": time.strftime("%H:%M:%S"),
            "funds": None,
            "holdings": [],
            "indices": {},
            "quotes": {},
            "live_execution_locked": True,
        }, ensure_ascii=False)

    try:
        requested = json.loads(symbols_json or "[]")
        if not isinstance(requested, list):
            requested = []
    except Exception:
        requested = []
    symbols = [str(s).strip().upper() for s in requested if str(s).strip()][:12]

    try:
        x_session_token = _breeze_exchange_session(api_key, api_session)

        diagnostics = {"session": "ok", "funds": "pending", "holdings": "pending", "indices": {}, "quotes": {}}

        def response_state(resp, expected_type):
            if isinstance(resp, dict) and isinstance(resp.get("Success"), expected_type):
                return "ok" if (not isinstance(resp["Success"], (list, dict)) or bool(resp["Success"])) else "empty"
            if isinstance(resp, dict) and resp.get("Error"):
                status = resp.get("Status")
                return "failed" + (f" (HTTP {int(status)})" if str(status).isdigit() else "")
            return "empty_or_unrecognized"

        # 1. Funds (read-only)
        funds_out = None
        funds_err = None
        try:
            f_body = {}
            f_resp = _breeze_rest_get(
                "/breezeapi/api/v1/funds",
                f_body,
                _breeze_signed_headers(api_key, api_secret, x_session_token, f_body),
            )
            diagnostics["funds"] = response_state(f_resp, dict)
            if isinstance(f_resp.get("Success"), dict):
                f = f_resp["Success"]
                funds_out = {
                    "total_bank_balance": _safe_float(f.get("total_bank_balance")),
                    "allocated_equity": _safe_float(f.get("allocated_equity")),
                    "unallocated_balance": _safe_float(f.get("unallocated_balance")),
                    "block_by_trade_equity": _safe_float(f.get("block_by_trade_equity")),
                }
            elif f_resp.get("Error"):
                funds_err = str(f_resp["Error"])
        except Exception as exc:
            funds_err = f"{type(exc).__name__}: {exc}"

        # 2. Holdings (read-only)
        holdings_out = []
        holdings_err = None
        try:
            h_body = {}
            h_resp = _breeze_rest_get(
                "/breezeapi/api/v1/portfolioholdings",
                h_body,
                _breeze_signed_headers(api_key, api_secret, x_session_token, h_body),
            )
            diagnostics["holdings"] = response_state(h_resp, list)
            if isinstance(h_resp.get("Success"), list):
                for item in h_resp["Success"][:50]:
                    if not isinstance(item, dict):
                        continue
                    code = str(item.get("stock_code") or "").strip().upper()
                    if not code:
                        continue
                    qty = _safe_float(item.get("quantity"))
                    avg = _safe_float(item.get("average_price"))
                    ltp = _safe_float(item.get("current_market_price"))
                    pnl = _safe_float(item.get("profit_and_loss"))
                    holdings_out.append({
                        "stock_code": code,
                        "exchange": str(item.get("exchange_code") or "NSE"),
                        "quantity": qty,
                        "average_price": round(avg, 2) if avg is not None else None,
                        "ltp": round(ltp, 2) if ltp is not None else None,
                        "pnl": round(pnl, 2) if pnl is not None else None,
                    })
            elif h_resp.get("Error"):
                holdings_err = str(h_resp["Error"])
        except Exception as exc:
            holdings_err = f"{type(exc).__name__}: {exc}"

        # 3. Indices (NIFTY 50 & BANK NIFTY)
        indices_out = {}
        for display_name, stock_code in (("NIFTY 50", "NIFTY"), ("BANK NIFTY", "CNXBAN")):
            try:
                q_body = {"stock_code": stock_code, "exchange_code": "NSE", "product_type": "cash"}
                q_resp = _breeze_rest_get(
                    "/breezeapi/api/v1/quotes",
                    q_body,
                    _breeze_signed_headers(api_key, api_secret, x_session_token, q_body),
                )
                entry = _extract_quote_entry(q_resp)
                diagnostics["indices"][display_name] = "ok" if entry is not None else response_state(q_resp, list)
                if entry is not None:
                    indices_out[display_name] = entry
            except Exception as exc:
                diagnostics["indices"][display_name] = f"failed ({type(exc).__name__})"

        # 4. Top NSE50 Watchlist Quotes (read-only)
        quotes_out = {}
        for sym in symbols:
            try:
                q_body = {"stock_code": sym, "exchange_code": "NSE", "product_type": "cash"}
                q_resp = _breeze_rest_get(
                    "/breezeapi/api/v1/quotes",
                    q_body,
                    _breeze_signed_headers(api_key, api_secret, x_session_token, q_body),
                )
                entry = _extract_quote_entry(q_resp)
                diagnostics["quotes"][sym] = "ok" if entry is not None else response_state(q_resp, list)
                if entry is not None:
                    quotes_out[sym] = entry
            except Exception as exc:
                diagnostics["quotes"][sym] = f"failed ({type(exc).__name__})"

        errors = [e for e in (funds_err, holdings_err) if e]
        payload = {
            "ok": True,
            "error": "; ".join(errors) if errors else None,
            "timestamp": time.strftime("%H:%M:%S"),
            "funds": funds_out,
            "holdings": holdings_out,
            "indices": indices_out,
            "quotes": quotes_out,
            "diagnostics": diagnostics,
            "live_execution_locked": True,
        }
        with _LOCK:
            _LAST_SNAPSHOT = payload
        return json.dumps(payload, ensure_ascii=False)
    except Exception as exc:
        payload = {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "timestamp": time.strftime("%H:%M:%S"),
            "funds": None,
            "holdings": [],
            "indices": {},
            "quotes": {},
            "live_execution_locked": True,
        }
        with _LOCK:
            _LAST_SNAPSHOT = payload
        return json.dumps(payload, ensure_ascii=False)
    finally:
        creds.clear()


def get_cached_breeze_snapshot() -> str:
    with _LOCK:
        return json.dumps(_LAST_SNAPSHOT or {}, ensure_ascii=False)
