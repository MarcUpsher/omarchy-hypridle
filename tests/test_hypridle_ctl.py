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
        self.assertIn("marcupsher-hypridle-launch", conf)
        self.assertIn("- t >= 2", conf)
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

    def test_run_preview_hides_cursor_binds_escape_and_restores_on_exit(self) -> None:
        fake_bin = self.tmp_path / "bin"
        fake_bin.mkdir()
        log_file = self.tmp_path / "hyprctl.log"
        fake_hyprctl = fake_bin / "hyprctl"
        fake_hyprctl.write_text(
            f"""#!/usr/bin/env python3
import sys
args = sys.argv[1:]
with open({str(log_file)!r}, "a", encoding="utf-8") as fh:
    fh.write(" ".join(args) + "\\n")
if args == ["-j", "getoption", "cursor:invisible"]:
    print('{{"bool": false, "set": false}}')
elif args and args[0] == "eval":
    print("ok")
""",
            encoding="utf-8",
        )
        fake_hyprctl.chmod(0o755)

        cfg = {
            "enabled": True,
            "timeout": 300,
            "activeId": "demo",
            "entries": [{"id": "demo", "name": "Demo", "command": "sleep 0.05"}],
        }
        self.run_ctl("apply", "--no-restart", "--json", json.dumps(cfg))

        env = self.env.copy()
        env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "_run-preview", "--id", "demo"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(proc.returncode, 0)

        calls = log_file.read_text(encoding="utf-8").splitlines()
        self.assertIn("eval hl.config({ cursor = { invisible = true } })", calls)
        self.assertTrue(
            any(c.startswith('eval hl.bind("Escape", function() hl.exec_cmd("kill -TERM -') for c in calls),
            f"Expected Escape bind call in {calls}",
        )
        self.assertIn('eval hl.unbind("Escape")', calls)
        self.assertIn("eval hl.config({ cursor = { invisible = false } })", calls)

    def test_browse_uses_zenity_and_suggests_name(self) -> None:
        fake_bin = self.tmp_path / "bin"
        fake_bin.mkdir()
        fake_zenity = fake_bin / "zenity"
        fake_zenity.write_text(
            "#!/usr/bin/env python3\nprint('/home/user/my demos/culture_grid')\n",
            encoding="utf-8",
        )
        fake_zenity.chmod(0o755)

        env = self.env.copy()
        env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "browse"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(proc.stdout)
        self.assertEqual(data["path"], "/home/user/my demos/culture_grid")
        self.assertEqual(data["command"], "'/home/user/my demos/culture_grid'")
        self.assertEqual(data["suggestedName"], "Culture Grid")


if __name__ == "__main__":
    unittest.main()
