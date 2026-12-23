import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "hypridle-ctl.py"


class TestHypridleCtl(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.state_file = self.tmp_path / "state.json"
        self.conf_file = self.tmp_path / "hypridle.conf"
        self.env = os.environ.copy()
        self.env["HYPRIDLE_PLUGIN_STATE"] = str(self.state_file)
        self.env["HYPRIDLE_CONF"] = str(self.conf_file)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_ctl(self, *args: str) -> dict:
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(proc.stdout)

    def test_seeds_existing_unmanaged_conf_without_duplicating_listener(self) -> None:
        self.conf_file.write_text(
            """general {
    ignore_dbus_inhibit = false
    ignore_systemd_inhibit = false
}

listener {
    timeout = 300
    on-timeout = bash -lc '[[ $(omarchy-shell lock isLocked 2>/dev/null) == "true" ]] || [[ -f "$HOME/.local/state/omarchy/indicators/stay-awake" ]] || pgrep -x starfield >/dev/null || /home/user/bin/starfield --screensaver'
    on-resume = pkill -x starfield || true
}
""",
            encoding="utf-8",
        )

        status = self.run_ctl("status")
        cfg = status["config"]
        self.assertEqual(cfg["timeout"], 300)
        self.assertEqual(len(cfg["entries"]), 1)
        self.assertEqual(cfg["entries"][0]["processName"], "starfield")
        self.assertEqual(cfg["entries"][0]["command"], "/home/user/bin/starfield --screensaver")

        cfg["timeout"] = 600
        self.run_ctl("apply", "--no-restart", "--json", json.dumps(cfg))

        conf = self.conf_file.read_text(encoding="utf-8")
        self.assertEqual(conf.count("listener {"), 1)
        self.assertIn("timeout = 600", conf)
        self.assertIn("# BEGIN marcupsher.hypridle", conf)
        self.assertIn("# END marcupsher.hypridle", conf)
        self.assertIn("SDL_VIDEO_ALLOW_SCREENSAVER=1 /home/user/bin/starfield --screensaver", conf)
        self.assertTrue((self.tmp_path / "hypridle.conf.bak").exists())

    def test_preserves_unrelated_listeners_across_applies(self) -> None:
        self.conf_file.write_text(
            """general {
    ignore_dbus_inhibit = false
}

listener {
    timeout = 900
    on-timeout = hyprctl dispatch dpms off
    on-resume = hyprctl dispatch dpms on
}
""",
            encoding="utf-8",
        )

        cfg = {
            "enabled": True,
            "timeout": 120,
            "activeId": "demo",
            "skipWhenLocked": True,
            "respectStayAwake": True,
            "allowSdlScreensaver": True,
            "entries": [
                {
                    "id": "demo",
                    "name": "Demo",
                    "command": "/usr/local/bin/demo --flag",
                    "processName": "",
                }
            ],
        }
        self.run_ctl("apply", "--no-restart", "--json", json.dumps(cfg))
        cfg["timeout"] = 300
        self.run_ctl("apply", "--no-restart", "--json", json.dumps(cfg))

        conf = self.conf_file.read_text(encoding="utf-8")
        self.assertEqual(conf.count("hyprctl dispatch dpms off"), 1)
        self.assertEqual(conf.count("# BEGIN marcupsher.hypridle"), 1)
        self.assertIn("timeout = 300", conf)
        self.assertIn("pgrep -x demo", conf)
        self.assertIn("pkill -x demo", conf)

    def test_disable_removes_active_listener(self) -> None:
        cfg = {
            "enabled": False,
            "timeout": 300,
            "activeId": "demo",
            "entries": [{"id": "demo", "name": "Demo", "command": "/bin/demo"}],
        }
        self.run_ctl("apply", "--no-restart", "--json", json.dumps(cfg))
        conf = self.conf_file.read_text(encoding="utf-8")
        self.assertNotIn("listener {", conf)
        self.assertIn("# Screensaver disabled", conf)

    def test_quotes_spaces_and_single_quotes(self) -> None:
        cfg = {
            "enabled": True,
            "timeout": 180,
            "activeId": "weird",
            "entries": [
                {
                    "id": "weird",
                    "name": "Weird",
                    "command": "/opt/my app/saver --title 'Bob's Sky'",
                    "processName": "my saver",
                }
            ],
        }
        self.run_ctl("apply", "--no-restart", "--json", json.dumps(cfg))
        conf = self.conf_file.read_text(encoding="utf-8")
        self.assertIn("bash -lc '", conf)
        self.assertIn("'\"'\"'", conf)
        self.assertIn("'my saver'", conf)


if __name__ == "__main__":
    unittest.main()
