import importlib.util
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "mobile_engine_bridge.py"
spec = importlib.util.spec_from_file_location("mobile_engine_bridge", MODULE)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class MobileEngineBridgeTests(unittest.TestCase):
    def test_historical_replay_uses_original_live_shadow_historical_entry(self):
        captured = {}
        original = bridge._run_allowlisted
        bridge._run_allowlisted = lambda mode, args: captured.update(mode=mode, args=args) or {"ok": True}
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

    def test_backtest_uses_original_engine_backtest_flag(self):
        captured = {}
        original = bridge._run_allowlisted
        bridge._run_allowlisted = lambda mode, args: captured.update(mode=mode, args=args) or {"ok": True}
        try:
            bridge.start_historical_backtest(10)
        finally:
            bridge._run_allowlisted = original
        self.assertEqual(captured["mode"], "HISTORICAL_BACKTEST")
        self.assertEqual(captured["args"], ["--backtest", "--holding-days", "10"])

    def test_paper_market_uses_only_paper_flag(self):
        captured = {}
        original = bridge._run_allowlisted
        bridge._run_allowlisted = lambda mode, args: captured.update(mode=mode, args=args) or {"ok": True}
        try:
            bridge.start_live_market_paper("NSE50")
        finally:
            bridge._run_allowlisted = original
        self.assertEqual(captured["args"], ["--auto-paper-market", "--universe", "NSE50"])
        self.assertFalse(any("live-market" in x or "live" in x for x in captured["args"]))

    def test_live_execution_arguments_are_blocked(self):
        with self.assertRaisesRegex(RuntimeError, "LIVE execution arguments are blocked"):
            bridge._run_allowlisted("UNSAFE", ["--auto-live-market"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
