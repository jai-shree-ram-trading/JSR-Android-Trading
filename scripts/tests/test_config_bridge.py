import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

BRIDGE = Path("app/src/main/python/android_bridge/config_bridge.py")
spec = importlib.util.spec_from_file_location("config_bridge_under_test", BRIDGE)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class ConfigBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.main, self.ai = self.root / "main.json", self.root / "ai.json"
        self.main.write_text(json.dumps({"paper_enabled": True, "live_enabled": False, "risk": {"daily_loss": 100, "enabled": True}, "symbols": ["AAA", "BBB"], "api_secret": "DO_NOT_CHANGE"}), encoding="utf-8")
        self.ai.write_text(json.dumps({"paper_enabled": True, "live_enabled": False, "industry": {"min_score": 7}}), encoding="utf-8")
        for path in (self.main, self.ai):
            path.with_name(path.name + ".android_defaults").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        bridge.FILES = {"main": self.main, "ai_industry": self.ai}

    def tearDown(self):
        self.tmp.cleanup()

    def config(self, profile="main"):
        return json.loads(bridge.load_config(profile))

    def test_profiles_are_isolated(self):
        data = self.config()
        data["risk"]["daily_loss"] = 250
        bridge.save_config("main", json.dumps(data))
        self.assertEqual(self.config("ai_industry")["industry"]["min_score"], 7)

    def test_nested_value_can_change(self):
        data = self.config()
        data["risk"]["daily_loss"] = 250
        bridge.save_config("main", json.dumps(data))
        self.assertEqual(self.config()["risk"]["daily_loss"], 250)

    def test_nested_key_addition_rejected(self):
        data = self.config()
        data["risk"]["new_option"] = 1
        with self.assertRaisesRegex(ValueError, "Nested keys"):
            bridge.save_config("main", json.dumps(data))

    def test_type_change_rejected(self):
        data = self.config()
        data["risk"]["daily_loss"] = "250"
        with self.assertRaisesRegex(ValueError, "Wrong value type"):
            bridge.save_config("main", json.dumps(data))

    def test_list_length_change_rejected(self):
        data = self.config()
        data["symbols"].append("CCC")
        with self.assertRaisesRegex(ValueError, "List length"):
            bridge.save_config("main", json.dumps(data))

    def test_credential_change_rejected(self):
        data = self.config()
        data["api_secret"] = "CHANGED"
        with self.assertRaisesRegex(ValueError, "Credential fields"):
            bridge.save_config("main", json.dumps(data))

    def test_live_mode_enable_rejected(self):
        data = self.config()
        data["live_enabled"] = True
        with self.assertRaisesRegex(ValueError, "LIVE mode"):
            bridge.save_config("main", json.dumps(data))

    def test_paper_mode_disable_rejected(self):
        data = self.config()
        data["paper_enabled"] = False
        with self.assertRaisesRegex(ValueError, "PAPER mode"):
            bridge.save_config("main", json.dumps(data))

    def test_non_finite_number_rejected(self):
        data = self.config()
        data["risk"]["daily_loss"] = float("nan")
        with self.assertRaisesRegex(ValueError, "Non-finite"):
            bridge.save_config("main", json.dumps(data))

    def test_reset_restores_defaults(self):
        data = self.config()
        data["risk"]["daily_loss"] = 999
        bridge.save_config("main", json.dumps(data))
        bridge.reset_config("main")
        self.assertEqual(self.config()["risk"]["daily_loss"], 100)


if __name__ == "__main__":
    unittest.main(verbosity=2)
