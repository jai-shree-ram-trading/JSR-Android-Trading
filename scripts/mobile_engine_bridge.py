"""Android-safe entry points for the original JSR engine.

Only allowlisted PAPER and HISTORICAL modes are exposed. No LIVE order path exists here.
The engine remains authoritative; this adapter only invokes its existing CLI entry points.
"""
from __future__ import annotations

import concurrent.futures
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
_CANCEL_EVENT = threading.Event()
_ALLOWED_UNIVERSES = {"NSE50", "NSE100", "NSE200", "NSE500", "NSE_ALL_EQ"}
_ALLOWED_INTERVALS = {"1minute", "1second", "full", "hybrid"}
_BLOCKED_LIVE_ARGS = {
    "--orders",
    "--auto-live-market",
    "--auto-industry-live-market",
    "--i-understand-live",
}

# Cached exchanged X-SessionToken keyed by (api_key, api_session) so every fast quote poll
# skips the /customerdetails TLS round-trip.
_SESSION_CACHE: dict[str, str | None] = {
    "api_key": None,
    "api_session": None,
    "x_session_token": None,
}
_LAST_SNAPSHOT = None
_LAST_FUNDS = None
_LAST_HOLDINGS: list = []
_LAST_INDICES: dict = {}
_LAST_QUOTES: dict = {}
_LAST_FULL_FETCH_TS = 0.0

# Verified NSE symbol -> ICICI Breeze stock_code map (for /quotes REST v1)
_NSE_TO_BREEZE: dict[str, str] = {
    "ADANIENT": "ADAENT",
    "ADANIPORTS": "ADAPOR",
    "APOLLOHOSP": "APOHOS",
    "ASIANPAINT": "ASIPAI",
    "AXISBANK": "AXIBAN",
    "BAJAJ-AUTO": "BAAUTO",
    "BAJAJFINSV": "BAFINS",
    "BAJFINANCE": "BAJFIN",
    "BEL": "BHAELE",
    "BHARTIARTL": "BHAAIR",
    "BPCL": "BHAPET",
    "BRITANNIA": "BRIIND",
    "CIPLA": "CIPLA",
    "COALINDIA": "COAIND",
    "DRREDDY": "DRREDD",
    "EICHERMOT": "EICMOT",
    "ETERNAL": "ZOMATO",
    "GRASIM": "GRASIM",
    "HCLTECH": "HCLTEC",
    "HDFCBANK": "HDFBAN",
    "HDFCLIFE": "HDFLIF",
    "HEROMOTOCO": "HERMOT",
    "HINDALCO": "HINDAL",
    "HINDUNILVR": "HINUNI",
    "ICICIBANK": "ICIBAN",
    "INDUSINDBK": "INDIND",
    "INFY": "INFTEC",
    "ITC": "ITC",
    "JIOFIN": "JIOFIN",
    "JSWSTEEL": "JSWSTE",
    "KOTAKBANK": "KOTMAH",
    "LT": "LARTOU",
    "LTIM": "LTIM",
    "M&M": "MAHMAH",
    "MARUTI": "MARUTI",
    "NESTLEIND": "NESIND",
    "NTPC": "NTPC",
    "ONGC": "ONGC",
    "POWERGRID": "POWGRI",
    "RELIANCE": "RELIND",
    "SBILIFE": "SBILIF",
    "SBIN": "STABAN",
    "SHRIRAMFIN": "SHRTRA",
    "SUNPHARMA": "SUNPHA",
    "TATACONSUM": "TATGLO",
    "TATAMOTORS": "TATMOT",
    "TATASTEEL": "TATSTE",
    "TCS": "TCS",
    "TECHM": "TECMAH",
    "TITAN": "TITIND",
    "TRENT": "TRENT",
    "ULTRATECH": "ULTCEM",
    "ULTRACEMCO": "ULTCEM",
    "WIPRO": "WIPRO",
    "ZOMATO": "ZOMATO",
}


def _to_breeze_code(nse_symbol: str) -> str:
    sym = str(nse_symbol).strip().upper()
    if not sym:
        return sym
    return _NSE_TO_BREEZE.get(sym, sym)


def configure_runtime(
    data_dir: str | None = None,
    api_key: str | None = None,
    api_secret: str | None = None,
    session_token: str | None = None,
) -> str:
    """Configure writable Android storage and in-memory Breeze credentials."""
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

        creds_changed = False
        for env_key, raw_value in (
            ("BREEZE_API_KEY", api_key),
            ("BREEZE_API_SECRET", api_secret),
            ("BREEZE_SESSION_TOKEN", session_token),
        ):
            if raw_value is None:
                continue
            value = str(raw_value).strip()
            if _RUNTIME_CREDENTIALS.get(env_key) != (value or None):
                creds_changed = True
            if value:
                _RUNTIME_CREDENTIALS[env_key] = value
            else:
                _RUNTIME_CREDENTIALS.pop(env_key, None)

        if creds_changed:
            _SESSION_CACHE["api_key"] = None
            _SESSION_CACHE["api_session"] = None
            _SESSION_CACHE["x_session_token"] = None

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
        _SESSION_CACHE["api_key"] = None
        _SESSION_CACHE["api_session"] = None
        _SESSION_CACHE["x_session_token"] = None
        return json.dumps({
            "credentials_present": {key: False for key in _CREDENTIAL_ENV_KEYS},
            "live_locked": True,
        }, ensure_ascii=False)


def stop_engine_task() -> str:
    """Clear stuck/running engine task state so user can cleanly restart PAPER mode."""
    global _WORKER
    with _LOCK:
        _CANCEL_EVENT.set()
        was_alive = _WORKER is not None and _WORKER.is_alive()
        _WORKER = None
        _STATE.update(
            status="STOPPED",
            finished_at=time.time(),
            message="Stopped by user (safe reset for next run)." if was_alive else "Engine state reset to IDLE.",
            return_code=None,
            live_locked=True,
        )
        return json.dumps(dict(_STATE), ensure_ascii=False)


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
    if _has_blocked_live_args(args):
        raise RuntimeError("LIVE execution arguments are blocked by the Android bridge.")
    with _LOCK:
        if _WORKER is not None and _WORKER.is_alive():
            # Return clear state payload instead of throwing unhandled error on double-tap
            return json.dumps({
                "status": "ALREADY_RUNNING",
                "mode": _STATE.get("mode"),
                "started_at": _STATE.get("started_at"),
                "finished_at": _STATE.get("finished_at"),
                "message": "Engine task is already running. Tap STOP / RESET to restart.",
                "return_code": None,
                "live_locked": True,
            }, ensure_ascii=False)
        if not _engine_is_available():
            raise RuntimeError("Original BreezeTrading module is missing from the packaged engine.")
        _CANCEL_EVENT.clear()
        runtime_dir = _RUNTIME_DATA_DIR
        credentials_snapshot = dict(_RUNTIME_CREDENTIALS)
        _STATE.update(
            status="STARTING",
            mode=mode,
            started_at=time.time(),
            finished_at=None,
            message=f"Starting original JSR engine ({mode})…",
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
                    if not _CANCEL_EVENT.is_set():
                        _STATE.update(status="RUNNING", message=f"Running {mode} (PAPER only)")
                BreezeTrading.main()
                with _LOCK:
                    if not _CANCEL_EVENT.is_set():
                        _STATE.update(status="COMPLETED", message="Engine task completed", return_code=0)
            except BaseException as exc:
                with _LOCK:
                    if not _CANCEL_EVENT.is_set():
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


def _breeze_rest_get(path: str, body_dict: dict, headers: dict, timeout: int = 6) -> dict:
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


def _breeze_exchange_session(api_key: str, api_session: str, force_refresh: bool = False) -> str:
    """Exchange daily API_Session for X-SessionToken with in-memory session caching."""
    with _LOCK:
        if (
            not force_refresh
            and _SESSION_CACHE.get("api_key") == api_key
            and _SESSION_CACHE.get("api_session") == api_session
            and _SESSION_CACHE.get("x_session_token")
        ):
            return str(_SESSION_CACHE["x_session_token"])
    body = {"SessionToken": api_session, "AppKey": api_key}
    resp = _breeze_rest_get(
        "/breezeapi/api/v1/customerdetails",
        body,
        {"Content-Type": "application/json"},
        timeout=8,
    )
    success = resp.get("Success")
    if isinstance(success, dict) and success.get("session_token"):
        token = str(success["session_token"]).strip()
        with _LOCK:
            _SESSION_CACHE["api_key"] = api_key
            _SESSION_CACHE["api_session"] = api_session
            _SESSION_CACHE["x_session_token"] = token
        return token
    err = resp.get("Error") or resp.get("Message") or f"HTTP {resp.get('Status', 'unknown')}"
    raise RuntimeError(f"Breeze session exchange failed: {err}")


def _fetch_funds(api_key: str, api_secret: str, x_session_token: str):
    f_body = {}
    f_resp = _breeze_rest_get(
        "/breezeapi/api/v1/funds",
        f_body,
        _breeze_signed_headers(api_key, api_secret, x_session_token, f_body),
        timeout=6,
    )
    if isinstance(f_resp.get("Success"), dict):
        f = f_resp["Success"]
        return {
            "total_bank_balance": _safe_float(f.get("total_bank_balance")),
            "allocated_equity": _safe_float(f.get("allocated_equity")),
            "unallocated_balance": _safe_float(f.get("unallocated_balance")),
            "block_by_trade_equity": _safe_float(f.get("block_by_trade_equity")),
        }, None
    return None, str(f_resp.get("Error") or "") or None


def _normalize_holding(item: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    code = str(item.get("stock_code") or item.get("nse_code") or item.get("symbol") or "").strip().upper()
    if not code:
        return None
    qty = _safe_float(
        item.get("quantity")
        or item.get("demat_total_bulk_quantity")
        or item.get("demat_avail_quantity")
        or item.get("demat_allocated_quantity")
    )
    avg = _safe_float(item.get("average_price") or item.get("avg_price"))
    ltp = _safe_float(item.get("current_market_price") or item.get("ltp") or item.get("close_price"))
    pnl = _safe_float(item.get("profit_and_loss") or item.get("pnl") or item.get("unrealized_pnl"))
    if pnl is None and qty is not None and avg is not None and ltp is not None:
        pnl = (ltp - avg) * qty
    return {
        "stock_code": code,
        "exchange": str(item.get("exchange_code") or "NSE"),
        "quantity": qty,
        "average_price": round(avg, 2) if avg is not None else None,
        "ltp": round(ltp, 2) if ltp is not None else None,
        "pnl": round(pnl, 2) if pnl is not None else None,
    }


def _fetch_holdings(api_key: str, api_secret: str, x_session_token: str):
    """Fetch read-only holdings using official Breeze /portfolioholdings + /dematholdings fallback."""
    holdings_out: list = []
    seen: set = set()
    err_msg = None

    # 1. Official /portfolioholdings with mandatory exchange_code="NSE"
    h_body = {
        "exchange_code": "NSE",
        "from_date": "",
        "to_date": "",
        "stock_code": "",
        "portfolio_type": "",
    }
    try:
        h_resp = _breeze_rest_get(
            "/breezeapi/api/v1/portfolioholdings",
            h_body,
            _breeze_signed_headers(api_key, api_secret, x_session_token, h_body),
            timeout=6,
        )
        if isinstance(h_resp.get("Success"), list):
            for item in h_resp["Success"][:80]:
                norm = _normalize_holding(item)
                if norm and norm["stock_code"] not in seen:
                    seen.add(norm["stock_code"])
                    holdings_out.append(norm)
        elif h_resp.get("Error"):
            err_msg = str(h_resp["Error"])
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {exc}"

    # 2. If empty, check /dematholdings (read-only equity demat balance)
    if not holdings_out:
        try:
            d_body = {}
            d_resp = _breeze_rest_get(
                "/breezeapi/api/v1/dematholdings",
                d_body,
                _breeze_signed_headers(api_key, api_secret, x_session_token, d_body),
                timeout=6,
            )
            if isinstance(d_resp.get("Success"), list):
                for item in d_resp["Success"][:80]:
                    norm = _normalize_holding(item)
                    if norm and norm["stock_code"] not in seen:
                        seen.add(norm["stock_code"])
                        holdings_out.append(norm)
                if holdings_out:
                    err_msg = None
            elif not err_msg and d_resp.get("Error"):
                err_msg = str(d_resp["Error"])
        except Exception as exc:
            if not err_msg:
                err_msg = f"{type(exc).__name__}: {exc}"

    return holdings_out, err_msg


def _fetch_single_quote(api_key: str, api_secret: str, x_session_token: str, display_sym: str, breeze_code: str):
    try:
        q_body = {"stock_code": breeze_code, "exchange_code": "NSE", "product_type": "cash"}
        q_resp = _breeze_rest_get(
            "/breezeapi/api/v1/quotes",
            q_body,
            _breeze_signed_headers(api_key, api_secret, x_session_token, q_body),
            timeout=5,
        )
        entry = _extract_quote_entry(q_resp)
        if entry is None and breeze_code != display_sym:
            # Fallback to raw symbol in case account/index accepts NSE symbol directly
            q_body2 = {"stock_code": display_sym, "exchange_code": "NSE", "product_type": "cash"}
            q_resp2 = _breeze_rest_get(
                "/breezeapi/api/v1/quotes",
                q_body2,
                _breeze_signed_headers(api_key, api_secret, x_session_token, q_body2),
                timeout=5,
            )
            entry = _extract_quote_entry(q_resp2)
        if entry is not None:
            return display_sym, entry
    except Exception:
        pass
    return display_sym, None


def fetch_breeze_snapshot(symbols_json: str = "[]", fast_quotes_only: bool = False) -> str:
    """Fast parallel read-only ICICI Breeze REST v1 fetch.

    Uses cached X-SessionToken + ThreadPoolExecutor(max_workers=6) so Dashboard and
    Market Watch update in ~1 second instead of 15+ seconds sequentially.
    Zero order placement calls exist here.
    """
    global _LAST_SNAPSHOT, _LAST_FUNDS, _LAST_HOLDINGS, _LAST_INDICES, _LAST_QUOTES, _LAST_FULL_FETCH_TS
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
    # Allow up to 20 watchlist symbols fetched fast in parallel
    symbols = [str(s).strip().upper() for s in requested if str(s).strip()][:20]

    try:
        x_session_token = _breeze_exchange_session(api_key, api_session)
        now_ts = time.time()
        do_full = (not fast_quotes_only) or (now_ts - _LAST_FULL_FETCH_TS > 25.0) or (_LAST_FUNDS is None)

        funds_out = _LAST_FUNDS
        holdings_out = list(_LAST_HOLDINGS)
        funds_err = None
        holdings_err = None
        indices_out = dict(_LAST_INDICES)
        quotes_out = dict(_LAST_QUOTES)

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            f_funds = pool.submit(_fetch_funds, api_key, api_secret, x_session_token) if do_full else None
            f_holdings = pool.submit(_fetch_holdings, api_key, api_secret, x_session_token) if do_full else None
            f_indices = [
                pool.submit(_fetch_single_quote, api_key, api_secret, x_session_token, name, code)
                for name, code in (("NIFTY 50", "NIFTY"), ("BANK NIFTY", "CNXBAN"))
            ]
            f_quotes = [
                pool.submit(_fetch_single_quote, api_key, api_secret, x_session_token, sym, _to_breeze_code(sym))
                for sym in symbols
            ]

            if f_funds is not None:
                try:
                    f_val, f_err = f_funds.result(timeout=8)
                    if f_val is not None:
                        funds_out = f_val
                    funds_err = f_err
                except Exception as exc:
                    funds_err = f"{type(exc).__name__}: {exc}"

            if f_holdings is not None:
                try:
                    h_val, h_err = f_holdings.result(timeout=10)
                    holdings_out = h_val
                    holdings_err = h_err
                except Exception as exc:
                    holdings_err = f"{type(exc).__name__}: {exc}"

            for fut in f_indices:
                try:
                    name, entry = fut.result(timeout=7)
                    if entry is not None:
                        indices_out[name] = entry
                except Exception:
                    pass

            for fut in f_quotes:
                try:
                    sym, entry = fut.result(timeout=7)
                    if entry is not None:
                        quotes_out[sym] = entry
                except Exception:
                    pass

        # Enrich demat holdings missing LTP with live quote map when available
        for h in holdings_out:
            if h.get("ltp") is None and h.get("stock_code") in quotes_out:
                q_ltp = quotes_out[h["stock_code"]].get("ltp")
                if q_ltp is not None:
                    h["ltp"] = q_ltp
                    if h.get("quantity") is not None and h.get("average_price") is not None:
                        h["pnl"] = round((q_ltp - h["average_price"]) * h["quantity"], 2)

        errors = [e for e in (funds_err, holdings_err) if e]
        payload = {
            "ok": True,
            "error": "; ".join(errors) if errors else None,
            "holdings_error": holdings_err,
            "timestamp": time.strftime("%H:%M:%S"),
            "funds": funds_out,
            "holdings": holdings_out,
            "indices": indices_out,
            "quotes": quotes_out,
            "live_execution_locked": True,
        }
        with _LOCK:
            _LAST_FUNDS = funds_out
            _LAST_HOLDINGS = holdings_out
            _LAST_INDICES = indices_out
            _LAST_QUOTES = quotes_out
            if do_full:
                _LAST_FULL_FETCH_TS = now_ts
            _LAST_SNAPSHOT = payload
        return json.dumps(payload, ensure_ascii=False)
    except Exception as exc:
        # Clear cached token on session failure so next attempt re-exchanges fresh
        with _LOCK:
            _SESSION_CACHE["x_session_token"] = None
        payload = {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "holdings_error": None,
            "timestamp": time.strftime("%H:%M:%S"),
            "funds": _LAST_FUNDS,
            "holdings": _LAST_HOLDINGS,
            "indices": _LAST_INDICES,
            "quotes": _LAST_QUOTES,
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
