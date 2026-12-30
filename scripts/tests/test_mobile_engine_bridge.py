import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "mobile_engine_bridge.py"
spec = importlib.util.spec_from_file_location("mobile_engine_bridge", MODULE)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class MobileEngineBridgeTests(unittest.TestCase):
    def tearDown(self):
        bridge.clear_runtime_credentials()
        bridge._RUNTIME_DATA_DIR = None
        for key in bridge._CREDENTIAL_ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.pop("JSR_DATA_DIR", None)

    def test_historical_replay_uses_original_live_shadow_historical_entry(self):
        captured = {}
        original = bridge._run_allowlisted
        bridge._run_allowlisted = lambda mode, args: captured.update(mode=mode, args=args) or json.dumps({"ok": True})
        try:
            bridge.start_historical_replay("2026-01-01", "2026-01-31", "NSE50", "1minute")
        finally:
            bridge._run_allowlisted = original
        self.assertEqual(captured["mode"], "HISTORICAL_REPLAY")
        self.assertEqual(captured["args"][:3], ["--live-shadow-historical", "2026-01-01", "2026-01-31"])
        self.assertIn("--universe", captured["args"])

    def test_historical_replay_rejects_reversed_dates(self):
        with self.assertRaises(ValueError):
            bridge.start_historical_replay("2026-02-01", "2026-01-01")

    def test_historical_replay_rejects_invalid_interval(self):
        with self.assertRaises(ValueError):
            bridge.start_historical_replay("2026-01-01", "2026-01-31", "NSE50", "5second")

    def test_backtest_uses_original_engine_backtest_flag(self):
        captured = {}
        original = bridge._run_allowlisted
        bridge._run_allowlisted = lambda mode, args: captured.update(mode=mode, args=args) or json.dumps({"ok": True})
        try:
            bridge.start_historical_backtest(10)
        finally:
            bridge._run_allowlisted = original
        self.assertEqual(captured["mode"], "HISTORICAL_BACKTEST")
        self.assertEqual(captured["args"], ["--backtest", "--holding-days", "10"])

    def test_backtest_rejects_out_of_range_holding_days(self):
        with self.assertRaises(ValueError):
            bridge.start_historical_backtest(0)
        with self.assertRaises(ValueError):
            bridge.start_historical_backtest(400)

    def test_paper_market_uses_only_paper_flag(self):
        captured = {}
        original = bridge._run_allowlisted
        bridge._run_allowlisted = lambda mode, args: captured.update(mode=mode, args=args) or json.dumps({"ok": True})
        try:
            bridge.start_live_market_paper("NSE50")
        finally:
            bridge._run_allowlisted = original
        self.assertEqual(captured["args"], ["--auto-paper-market", "--universe", "NSE50"])
        self.assertFalse(any("live-market" in x or "live" in x for x in captured["args"]))

    def test_ai_industry_paper_uses_only_paper_flag(self):
        captured = {}
        original = bridge._run_allowlisted
        bridge._run_allowlisted = lambda mode, args: captured.update(mode=mode, args=args) or json.dumps({"ok": True})
        try:
            bridge.start_ai_industry_paper("NSE500")
        finally:
            bridge._run_allowlisted = original
        self.assertEqual(captured["mode"], "AI_INDUSTRY_PAPER")
        self.assertEqual(captured["args"], ["--auto-industry-paper-market", "--universe", "NSE500"])

    def test_invalid_universe_rejected(self):
        with self.assertRaises(ValueError):
            bridge.start_live_market_paper("FAKE_INDEX")
        with self.assertRaises(ValueError):
            bridge.start_ai_industry_paper("FAKE_INDEX")

    def test_live_execution_arguments_are_blocked(self):
        for unsafe_args in (
            ["--auto-live-market"],
            ["--auto-industry-live-market"],
            ["--orders"],
            ["--i-understand-live"],
            ["--mode", "live"],
            ["--mode=live"],
        ):
            with self.assertRaisesRegex(RuntimeError, "LIVE execution arguments are blocked"):
                bridge._run_allowlisted("UNSAFE", unsafe_args)

    def test_engine_summary_json_is_valid(self):
        parsed = json.loads(bridge.get_engine_summary())
        self.assertIn("engine_present", parsed)
        self.assertIn("live_execution_locked", parsed)
        self.assertIn("data_dir_configured", parsed)
        self.assertIn("credentials_present", parsed)
        self.assertIn("NSE50", parsed["allowed_universes"])
        self.assertEqual(parsed["state"]["status"], "IDLE")

    def test_configure_runtime_never_leaks_secret_values(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            res = json.loads(bridge.configure_runtime(
                data_dir=tmpdir,
                api_key="TEST_KEY_123",
                api_secret="TEST_SECRET_456",
                session_token="TEST_TOKEN_789",
            ))
            self.assertTrue(res["data_dir_configured"])
            self.assertTrue(res["credentials_present"]["BREEZE_API_KEY"])
            self.assertTrue(res["credentials_present"]["BREEZE_API_SECRET"])
            self.assertTrue(res["credentials_present"]["BREEZE_SESSION_TOKEN"])
            raw = json.dumps(res)
            self.assertNotIn("TEST_KEY_123", raw)
            self.assertNotIn("TEST_SECRET_456", raw)
            self.assertNotIn("TEST_TOKEN_789", raw)

            cleared = json.loads(bridge.clear_runtime_credentials())
            self.assertFalse(any(cleared["credentials_present"].values()))

    def test_configure_runtime_rejects_empty_data_dir(self):
        with self.assertRaises(ValueError):
            bridge.configure_runtime(data_dir="   ")

    def test_worker_injects_runtime_dir_and_cleans_env_in_finally(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_engine_dir = Path(tmpdir) / "engine"
            fake_engine_dir.mkdir()
            fake_engine_file = fake_engine_dir / "BreezeTrading.py"
            fake_engine_file.write_text("LIVE_EXECUTION_CERTIFIED = False\n", encoding="utf-8")
            runtime_dir = Path(tmpdir) / "android_files"

            observed = {}
            fake_mod = types.ModuleType("BreezeTrading")
            fake_mod.ROOT = fake_engine_dir
            fake_mod.CONFIG_DIR = fake_engine_dir / "Config"
            fake_mod.APP_DATA = fake_engine_dir / "Data"
            fake_mod.HISTORICAL_CACHE = fake_engine_dir / "Data" / "Historical_Data"

            def fake_main():
                observed["cwd"] = os.getcwd()
                observed["data_dir"] = os.environ.get("JSR_DATA_DIR")
                observed["api_key"] = os.environ.get("BREEZE_API_KEY")
                observed["api_secret"] = os.environ.get("BREEZE_API_SECRET")
                observed["session_token"] = os.environ.get("BREEZE_SESSION_TOKEN")
                observed["root"] = fake_mod.ROOT
                observed["config_dir"] = fake_mod.CONFIG_DIR
                observed["app_data"] = fake_mod.APP_DATA
                observed["hist_cache"] = fake_mod.HISTORICAL_CACHE

            fake_mod.main = fake_main
            orig_dir = bridge._ENGINE_DIR
            orig_file = bridge._ENGINE_FILE
            orig_mod = sys.modules.get("BreezeTrading")
            try:
                bridge._ENGINE_DIR = fake_engine_dir
                bridge._ENGINE_FILE = fake_engine_file
                sys.modules["BreezeTrading"] = fake_mod
                bridge.configure_runtime(
                    data_dir=str(runtime_dir),
                    api_key="K",
                    api_secret="S",
                    session_token="T",
                )
                bridge._run_allowlisted("HISTORICAL_BACKTEST", ["--backtest", "--holding-days", "5"])
                bridge._WORKER.join(timeout=5)
            finally:
                bridge._ENGINE_DIR = orig_dir
                bridge._ENGINE_FILE = orig_file
                if orig_mod is None:
                    sys.modules.pop("BreezeTrading", None)
                else:
                    sys.modules["BreezeTrading"] = orig_mod

            self.assertEqual(Path(observed["cwd"]).resolve(), runtime_dir.resolve())
            self.assertEqual(Path(observed["data_dir"]).resolve(), runtime_dir.resolve())
            self.assertEqual(observed["api_key"], "K")
            self.assertEqual(observed["api_secret"], "S")
            self.assertEqual(observed["session_token"], "T")
            self.assertEqual(Path(observed["root"]).resolve(), runtime_dir.resolve())
            self.assertEqual(Path(observed["config_dir"]).resolve(), (runtime_dir / "Config").resolve())
            self.assertEqual(Path(observed["app_data"]).resolve(), (runtime_dir / "Data").resolve())
            self.assertEqual(Path(observed["hist_cache"]).resolve(), (runtime_dir / "Data" / "Historical_Data").resolve())
            self.assertIsNone(os.environ.get("JSR_DATA_DIR"))
            self.assertIsNone(os.environ.get("BREEZE_API_KEY"))
            self.assertIsNone(os.environ.get("BREEZE_API_SECRET"))
            self.assertIsNone(os.environ.get("BREEZE_SESSION_TOKEN"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
