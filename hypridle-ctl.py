#!/usr/bin/env python3
"""Minimal helper to manage a custom screensaver listener block in hypridle.conf."""

import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BEGIN_MARKER = "# BEGIN marcupsher.hypridle"
END_MARKER = "# END marcupsher.hypridle"
MANAGED_BLOCK_RE = re.compile(
    rf"^{re.escape(BEGIN_MARKER)}.*?^{re.escape(END_MARKER)}\n?",
    re.MULTILINE | re.DOTALL,
)
LISTENER_BLOCK_RE = re.compile(r"^\s*listener\s*\{[^}]*\}\s*", re.MULTILINE)
GENERAL_BLOCK_RE = re.compile(r"^\s*general\s*\{[^}]*\}", re.MULTILINE)

DEFAULT_GENERAL_BLOCK = """general {
    ignore_dbus_inhibit = false
    ignore_systemd_inhibit = false
}"""


def state_path() -> Path:
    return Path(
        os.environ.get(
            "HYPRIDLE_PLUGIN_STATE",
            str(Path.home() / ".config" / "omarchy" / "marcupsher.hypridle.json"),
        )
    )


def conf_path() -> Path:
    return Path(
        os.environ.get(
            "HYPRIDLE_CONF",
            str(Path.home() / ".config" / "hypr" / "hypridle.conf"),
        )
    )


def shell_single_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def infer_process_name(command: str) -> str:
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    for tok in tokens:
        if "=" in tok and not tok.startswith("/") and not tok.startswith("./"):
            continue
        return Path(tok).name
    return ""


def slugify_id(name: str, existing_ids: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "screensaver"
    candidate = base
    counter = 2
    while candidate in existing_ids:
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


def default_state() -> dict:
    return {
        "enabled": True,
        "timeout": 300,
        "activeId": "",
        "skipWhenLocked": True,
        "respectStayAwake": True,
        "allowSdlScreensaver": True,
        "entries": [],
    }


def _extract_unmanaged_listener(text: str) -> dict | None:
    """Parse a single unmanaged screensaver listener from hypridle.conf for first-run seeding."""
    if BEGIN_MARKER in text or END_MARKER in text:
        return None
    matches = LISTENER_BLOCK_RE.findall(text)
    if len(matches) != 1:
        return None
    block = matches[0]
    timeout_match = re.search(r"^\s*timeout\s*=\s*(\d+)", block, re.MULTILINE)
    on_timeout_match = re.search(r"^\s*on-timeout\s*=\s*(.+)$", block, re.MULTILINE)
    if not on_timeout_match:
        return None

    timeout = int(timeout_match.group(1)) if timeout_match else 300
    raw_cmd = on_timeout_match.group(1).strip()

    # Unwrap bash -lc '...' if present.
    inner_cmd = raw_cmd
    bash_match = re.match(r"^bash\s+-(?:lc|c)\s+(.+)$", raw_cmd)
    if bash_match:
        try:
            parts = shlex.split(bash_match.group(1))
            if parts:
                inner_cmd = parts[0]
        except ValueError:
            inner_cmd = bash_match.group(1).strip("'\"")

    # Take the final command after '||' guards.
    cmd = inner_cmd.split("||")[-1].strip()
    if not cmd:
        return None

    # Ignore standard power/display/lock listeners when seeding a screensaver.
    if re.match(r"^(hyprctl\s+dispatch\s+dpms|systemctl\s+|loginctl\s+|brightnessctl\s+)", cmd):
        return None

    # Strip an existing SDL_VIDEO_ALLOW_SCREENSAVER=1 prefix so we manage it cleanly.
    cmd = re.sub(r"^SDL_VIDEO_ALLOW_SCREENSAVER=1\s+", "", cmd)

    process_name = ""
    on_resume_match = re.search(r"^\s*on-resume\s*=\s*pkill\s+-x\s+([^\s|;]+)", block, re.MULTILINE)
    if on_resume_match:
        process_name = on_resume_match.group(1).strip("'\"")
    if not process_name:
        process_name = infer_process_name(cmd)

    display_name = process_name.replace("-", " ").replace("_", " ").title() if process_name else "Screensaver"
    entry_id = slugify_id(process_name or display_name, set())

    return {
        "timeout": max(10, min(86400, timeout)),
        "skipWhenLocked": "omarchy-shell lock isLocked" in inner_cmd,
        "respectStayAwake": "stay-awake" in inner_cmd,
        "entry": {
            "id": entry_id,
            "name": display_name,
            "command": cmd,
            "processName": process_name,
        },
        "rawBlock": block,
    }


def sanitize_state(raw: dict) -> dict:
    base = default_state()
    base["enabled"] = bool(raw.get("enabled", True))
    try:
        timeout = int(raw.get("timeout", 300))
    except (TypeError, ValueError):
        timeout = 300
    base["timeout"] = max(10, min(86400, timeout))
    base["skipWhenLocked"] = bool(raw.get("skipWhenLocked", True))
    base["respectStayAwake"] = bool(raw.get("respectStayAwake", True))
    base["allowSdlScreensaver"] = bool(raw.get("allowSdlScreensaver", True))

    entries = []
    seen_ids: set[str] = set()
    raw_entries = raw.get("entries", [])
    if isinstance(raw_entries, list):
        for item in raw_entries:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            command = str(item.get("command", "")).strip()
            if not name or not command:
                continue
            raw_id = str(item.get("id", "")).strip()
            if raw_id and raw_id not in seen_ids and re.match(r"^[a-zA-Z0-9._-]+$", raw_id):
                entry_id = raw_id
            else:
                entry_id = slugify_id(name, seen_ids)
            seen_ids.add(entry_id)
            process_name = str(item.get("processName", "")).strip() or infer_process_name(command)
            entries.append(
                {
                    "id": entry_id,
                    "name": name,
                    "command": command,
                    "processName": process_name,
                }
            )

    base["entries"] = entries
    active_id = str(raw.get("activeId", "")).strip()
    if active_id in seen_ids:
        base["activeId"] = active_id
    elif entries:
        base["activeId"] = entries[0]["id"]
    else:
        base["activeId"] = ""

    return base


def load_state() -> dict:
    sp = state_path()
    if sp.exists():
        try:
            return sanitize_state(json.loads(sp.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            return default_state()

    cp = conf_path()
    state = default_state()
    if cp.exists():
        try:
            seeded = _extract_unmanaged_listener(cp.read_text(encoding="utf-8"))
        except OSError:
            seeded = None
        if seeded:
            state["timeout"] = seeded["timeout"]
            state["skipWhenLocked"] = seeded["skipWhenLocked"]
            state["respectStayAwake"] = seeded["respectStayAwake"]
            state["entries"] = [seeded["entry"]]
            state["activeId"] = seeded["entry"]["id"]
    return state


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def get_active_entry(state: dict) -> dict | None:
    active_id = state.get("activeId", "")
    for entry in state.get("entries", []):
        if entry.get("id") == active_id:
            return entry
    return None


def render_managed_block(state: dict) -> str:
    entry = get_active_entry(state)
    if not state.get("enabled") or not entry:
        return f"{BEGIN_MARKER}\n# Screensaver disabled\n{END_MARKER}\n"

    guards: list[str] = []
    if state.get("skipWhenLocked", True):
        guards.append('[[ $(omarchy-shell lock isLocked 2>/dev/null) == "true" ]]')
    if state.get("respectStayAwake", True):
        guards.append('[[ -f "$HOME/.local/state/omarchy/indicators/stay-awake" ]]')

    proc = entry.get("processName", "").strip()
    if proc:
        guards.append(f"pgrep -x {shlex.quote(proc)} >/dev/null")

    launch_cmd = entry["command"].strip()
    if state.get("allowSdlScreensaver", True) and not launch_cmd.startswith("SDL_VIDEO_ALLOW_SCREENSAVER="):
        launch_cmd = f"SDL_VIDEO_ALLOW_SCREENSAVER=1 {launch_cmd}"

    stamp_expr = '"${XDG_RUNTIME_DIR:-/tmp}/marcupsher-hypridle-launch"'
    guards.append(f"{{ date +%s > {stamp_expr}; {launch_cmd}; }}")
    on_timeout = f"bash -lc {shell_single_quote(' || '.join(guards))}"
    if proc:
        resume_body = (
            f"t=$(cat {stamp_expr} 2>/dev/null || echo 0); "
            f"(( $(date +%s) - t >= 2 )) && pkill -x {shlex.quote(proc)} || true"
        )
        on_resume = f"bash -lc {shell_single_quote(resume_body)}"
    else:
        on_resume = "true"

    return (
        f"{BEGIN_MARKER}\n"
        f"listener {{\n"
        f"    timeout = {int(state['timeout'])}\n"
        f"    on-timeout = {on_timeout}\n"
        f"    on-resume = {on_resume}\n"
        f"}}\n"
        f"{END_MARKER}\n"
    )


def update_hypridle_conf(cp: Path, block: str, migrated_entries: list[dict] | None = None) -> None:
    if cp.exists():
        original = cp.read_text(encoding="utf-8")
    else:
        original = ""

    if MANAGED_BLOCK_RE.search(original):
        updated = MANAGED_BLOCK_RE.sub(block, original, count=1)
        atomic_write(cp, updated)
        return

    if original:
        bak_path = cp.with_name(cp.name + ".bak")
        if not bak_path.exists():
            shutil.copy2(cp, bak_path)

    content = original
    seeded = _extract_unmanaged_listener(original) if original else None
    if seeded and migrated_entries:
        # Remove the single unmanaged screensaver listener we migrated to avoid duplicates.
        if any(
            e.get("command") == seeded["entry"]["command"]
            or e.get("processName") == seeded["entry"]["processName"]
            for e in migrated_entries
        ):
            content = content.replace(seeded["rawBlock"], "", 1)

    content = content.rstrip()
    if not content:
        content = DEFAULT_GENERAL_BLOCK
    elif not GENERAL_BLOCK_RE.search(content):
        content = DEFAULT_GENERAL_BLOCK + "\n\n" + content

    updated = content + "\n\n" + block
    atomic_write(cp, updated)


def is_hypridle_installed() -> bool:
    return shutil.which("hypridle") is not None


def is_hypridle_running() -> bool:
    result = subprocess.run(
        ["pgrep", "-x", "hypridle"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def restart_hypridle() -> None:
    subprocess.run(
        ["pkill", "-x", "hypridle"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    for _ in range(20):
        if not is_hypridle_running():
            break
        time.sleep(0.05)
    if is_hypridle_installed():
        subprocess.Popen(
            ["hypridle"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )


def status_payload(state: dict | None = None) -> dict:
    if state is None:
        state = load_state()
    return {
        "config": state,
        "hypridleInstalled": is_hypridle_installed(),
        "hypridleRunning": is_hypridle_running(),
    }


def cmd_status(_args: argparse.Namespace) -> int:
    print(json.dumps(status_payload()))
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    raw_text = args.json if args.json is not None else sys.stdin.read()
    try:
        raw = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        print(json.dumps({"error": f"Invalid JSON: {exc}"}), file=sys.stderr)
        return 1

    state = sanitize_state(raw)

    atomic_write(state_path(), json.dumps(state, indent=2) + "\n")
    block = render_managed_block(state)
    update_hypridle_conf(conf_path(), block, migrated_entries=state["entries"])

    if not args.no_restart:
        restart_hypridle()

    print(json.dumps(status_payload(state)))
    return 0


def _hyprctl(*args: str) -> subprocess.CompletedProcess | None:
    if shutil.which("hyprctl") is None:
        return None
    try:
        return subprocess.run(
            ["hyprctl", *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
        )
    except OSError:
        return None


def _get_cursor_invisible() -> bool:
    result = _hyprctl("-j", "getoption", "cursor:invisible")
    if not result or result.returncode != 0:
        return False
    try:
        data = json.loads(result.stdout)
        return bool(data.get("int", data.get("bool", False)))
    except (json.JSONDecodeError, TypeError, AttributeError):
        return False


def _hypr_eval_or_keyword(lua_code: str, keyword_args: list[str]) -> None:
    result = _hyprctl("eval", lua_code)
    out = (result.stdout or "").strip() if result else ""
    if not result or result.returncode != 0 or out.startswith(("unknown request", "error:")):
        _hyprctl("keyword", *keyword_args)


def _set_cursor_invisible(invisible: bool) -> None:
    val = "true" if invisible else "false"
    _hypr_eval_or_keyword(
        f"hl.config({{ cursor = {{ invisible = {val} }} }})",
        ["cursor:invisible", val],
    )


def _bind_escape_kill(pgid: int) -> None:
    _hypr_eval_or_keyword(
        f'hl.bind("Escape", function() hl.exec_cmd("kill -TERM -{pgid}") end)',
        ["bind", f", Escape, exec, kill -TERM -{pgid}"],
    )


def _unbind_escape() -> None:
    _hypr_eval_or_keyword('hl.unbind("Escape")', ["unbind", ", Escape"])


def cmd_preview(args: argparse.Namespace) -> int:
    state = load_state()
    target_id = args.id or state.get("activeId", "")
    entry = next((e for e in state["entries"] if e["id"] == target_id), None)
    if not entry:
        print(json.dumps({"error": "No screensaver entry found"}), file=sys.stderr)
        return 1

    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "_run-preview", "--id", entry["id"]],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    print(json.dumps({"launched": entry["id"]}))
    return 0


def cmd_run_preview(args: argparse.Namespace) -> int:
    state = load_state()
    target_id = args.id or state.get("activeId", "")
    entry = next((e for e in state["entries"] if e["id"] == target_id), None)
    if not entry:
        return 1

    env = os.environ.copy()
    if state.get("allowSdlScreensaver", True):
        env["SDL_VIDEO_ALLOW_SCREENSAVER"] = "1"

    prev_invisible = _get_cursor_invisible()
    proc = subprocess.Popen(
        ["bash", "-lc", entry["command"]],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
    )

    def _terminate(_signum: int, _frame: object) -> None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

    signal.signal(signal.SIGTERM, _terminate)
    signal.signal(signal.SIGINT, _terminate)

    try:
        _set_cursor_invisible(True)
        _bind_escape_kill(proc.pid)
        proc.wait()
    finally:
        _unbind_escape()
        _set_cursor_invisible(prev_invisible)

    return 0


def cmd_browse(_args: argparse.Namespace) -> int:
    if shutil.which("zenity") is not None:
        picker_cmd = ["zenity", "--file-selection", "--title", "Select screensaver executable"]
    elif shutil.which("kdialog") is not None:
        picker_cmd = ["kdialog", "--getopenfilename", str(Path.home())]
    else:
        print(json.dumps({"error": "no-file-picker"}))
        return 1

    result = subprocess.run(
        picker_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        check=False,
    )
    selected = (result.stdout or "").strip()
    if result.returncode != 0 or not selected:
        print(json.dumps({"path": ""}))
        return 0

    suggested_name = Path(selected).stem.replace("-", " ").replace("_", " ").title()
    print(
        json.dumps(
            {
                "path": selected,
                "command": shlex.quote(selected),
                "suggestedName": suggested_name,
            }
        )
    )
    return 0


def cmd_restart(_args: argparse.Namespace) -> int:
    restart_hypridle()
    print(json.dumps(status_payload()))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage hypridle custom screensaver config")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status")

    apply_p = sub.add_parser("apply")
    apply_p.add_argument("--json", default=None, help="JSON config payload (defaults to stdin)")
    apply_p.add_argument("--no-restart", action="store_true", help="Do not restart hypridle")

    preview_p = sub.add_parser("preview")
    preview_p.add_argument("--id", default="", help="Entry id to preview")

    run_preview_p = sub.add_parser("_run-preview")
    run_preview_p.add_argument("--id", default="", help="Entry id to run under preview supervisor")

    sub.add_parser("browse")
    sub.add_parser("restart")

    args = parser.parse_args()
    if args.command == "status":
        return cmd_status(args)
    if args.command == "apply":
        return cmd_apply(args)
    if args.command == "preview":
        return cmd_preview(args)
    if args.command == "_run-preview":
        return cmd_run_preview(args)
    if args.command == "browse":
        return cmd_browse(args)
    if args.command == "restart":
        return cmd_restart(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
