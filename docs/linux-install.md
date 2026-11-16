# Install SamSoundsVibes on another Linux computer

This is the browser guitar amp, lessons, and Song Studio (FastAmp / `amp_ui`). Copy the project folder onto the machine first. That folder is either a clone of https://github.com/sdcastillo/SamSoundsVibes or the archive `samsoundsvibes-linux.tar.gz` extracted. There is no separate public download URL.

## Unpack the archive

If you have `samsoundsvibes-linux.tar.gz`:

```bash
tar -xzf samsoundsvibes-linux.tar.gz
cd samsoundsvibes
```

## One command

```bash
./install.sh
```

`install.sh` uses `sudo` for system packages, then creates `.venv` and runs:

```bash
.venv/bin/python -m pip install -c requirements-amp-ui.lock .
```

The lock matches `requirements-amp-ui.txt`: numpy, sounddevice, FastAPI, python-multipart, uvicorn, and websockets. Optional numba (`requirements-amp-ui-fast.txt`) is installed when a wheel exists. The amp, lessons, and Song Studio still run without it.

Debian, Ubuntu, and Kali packages:

- `python3` `python3-venv` `python3-pip` `python3-dev` `build-essential`
- `libportaudio2` `portaudio19-dev` (PortAudio)
- `libasound2t64` (Debian 12: `libasound2`) and `alsa-utils` (ALSA)
- `pipewire` `pipewire-bin` (`pw-cat`) and `pulseaudio-utils` (`pactl`)

Fedora uses `dnf` (`portaudio`, `alsa-lib`, `pipewire-utils`). Arch uses `pacman` (`portaudio`, `alsa-lib`, `pipewire`).

## Start

Leave the terminal open:

```bash
.venv/bin/samsounds-amp
```

The same server is `.venv/bin/python -m amp_ui` or `bash scripts/start-amp-ui.sh`.

Open http://127.0.0.1:8790/ in a browser on that computer. Optional bind: `AMP_UI_HOST` and `AMP_UI_PORT` (default `127.0.0.1` and `8790`).

## Check without starting the server

```bash
.venv/bin/python scripts/check_amp_install.py
```

That imports the engine, factory presets, cabinet IRs, and the browser UI, then exits. It does not listen on a port.

## Already installed the system packages

```bash
SKIP_SYSTEM=1 ./install.sh
```
