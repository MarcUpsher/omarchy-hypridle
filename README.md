# omarchy-hypridle

A minimal Omarchy shell bar plugin for picking custom `hypridle` screensavers and configuring the idle timeout.

## Features

- Pick between saved screensaver commands (add, select, remove)
- Toggle the screensaver listener on/off
- Set the idle timeout (`1m`, `2m`, `5m`, `10m`, `15m`, `30m`)
- Preview the active screensaver immediately or right-click the bar icon
- Shows live `hypridle` status with a Restart button
- Automatically sets `SDL_VIDEO_ALLOW_SCREENSAVER=1` so SDL-based screensavers do not inhibit idle and get killed on launch
- Edits only a managed `# BEGIN marcupsher.hypridle` / `# END marcupsher.hypridle` block in `~/.config/hypr/hypridle.conf` so other listeners (DPMS, suspend, etc.) are left untouched

## Prerequisites

Stock Omarchy does not install or autostart `hypridle` by default:

1. Install `hypridle`:
   ```bash
   sudo pacman -S --needed hypridle
   ```
2. Autostart it in `~/.config/hypr/autostart.lua`:
   ```lua
   o.launch_on_start("hypridle")
   ```
3. *(Optional)* To prevent Omarchy's built-in screensaver from running alongside `hypridle`, set `"idle": { "screensaver": 0 }` in `~/.config/omarchy/shell.json`.

## Install

```bash
omarchy plugin add https://github.com/MarcUpsher/omarchy-hypridle.git --enable
```

## Development

```bash
python3 -m unittest discover -s tests -v
omarchy plugin validate .
```

## Files

- Preset library & plugin state: `~/.config/omarchy/marcupsher.hypridle.json`
- Managed Hypridle config: `~/.config/hypr/hypridle.conf`

## License

[MIT](LICENSE)
