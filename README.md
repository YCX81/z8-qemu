# Nikon Z8 Hardware Emulator (`z8-qemu`)

**English** | [简体中文](README.zh-CN.md) · [Interactive Lab Workstation (`lab/`)](lab/README.md) · [Build Guide](docs/build.md) · [Firmware Prep](docs/firmware.md)

`z8-qemu` is an experimental QEMU-based hardware emulator for **Nikon Z8** (`nikon-z8-lab`, `nikon-z8-full-lab`, `nikon-z8-bringup`), built on a unified **QEMU `11.1.1`** stack combining upstream [WonderLantern/z8-qemu](https://github.com/WonderLantern/z8-qemu) (`d50b07d`), selectively ported EXPEED 7 peripherals from [WonderLantern/z63-qemu](https://github.com/WonderLantern/z63-qemu), and the built-in [`lab/`](lab/README.md) browser workstation.

Boot any user-supplied Nikon Z8 `C 3.11` `MAIN` image on **Linux, Windows WSL2, or macOS (Apple Silicon / Intel)**:
- **Unified QEMU `11.1.1` Machine Model (`qemu/`, `plugins/`)**:
  - **Upstream `WonderLantern/z8-qemu` + Local Z8 Fixes**: Wave521C H.264/HEVC encode & decode (with `INT_WAVE5_BSBUF_FULL` + `W5_UPDATE_BS` `R_BS0↔R_BS1` bitstream ring-wrap fix and 16-aligned coded height), HE/HE\* RAW, 48 kHz stereo audio outlet, SDHCI 3.0 (`0x17820000`, `z8-sd-empty-fixture`), 3-core DSP boot & session mailboxes, `144×168` Top-LCD, CFexpress cold-reset hotplug, eye-sensor EVF/LCD switching, and QEMU 11 API-7 `libz8trace` TCG plugin.
  - **Ported `WonderLantern/z63-qemu` EXPEED 7 Peripherals**: STM32 50 MHz sysclk / TIM10 throttle, I2C ch3 `0x68` ICM-42688-P 6-axis IMU, Serial ch3 synthetic `"10-1000mm f/1"` Z-mount lens peer, and device-mode DWC3 (`0x17880000`) + USB Assist (`0x17a40000`) + USB/IP + pure-Python PTP client (`lab/z8_ptp_client.py`).
  - **Dynamic Real Bayer Injection (`bayer-live`)**: Lock-free `NZ8B` shared-memory & `NZ9RAW1` live Bayer feed — hot-swap ColorChecker, portrait, night bokeh, or any PNG/JPG into the ISP at runtime with zero restart.
  - **Built-in Web Workstation (`lab/`) & Buffered Control Transport (`tools/`)**: `cd lab && ./start_lab.sh --main /path/to/main.bin` launches a zero-stop `1024×682` LCD + `144×168` Top-LCD browser console with generic virtual CFexpress card seeding (`--card-dir`), dynamic hardware toggles, and buffered QMP/QTest/GDB socket transport (`z8_unk = 0`, `z9_unk = 0`, `panics = 0`).

> [!IMPORTANT]
> **Emulator Only — No Proprietary Files Included**
> - This project runs strictly on your computer and **never** connects to or flashes a physical camera.
> - Official Nikon firmware containers, keys, sensor dumps, and third-party camera binaries are **not** included; supply your own locally extracted Z8 `MAIN` image (`81,807,709 B` from official `Z_8_0311.bin`).
> - `tools/build.py` builds the clean root unified QEMU `11.1.1` machine model (`qemu/` + `plugins/`). Historical pre-11.1.1 prototypes remain archived in Git history only.

---

## Interface Preview

| Browser Interactive Console (`127.0.0.1:8788`) | Synthetic LCD Live View (`1024×682`) |
| :---: | :---: |
| ![Browser Interactive Console](docs/images/web-console.png) | ![Synthetic LCD Live View](docs/images/liveview-lcd.png) |
| **Native Photo Shooting Menu** | **Single-Shot 14-Bit RAW Capture** |
| ![Photo Shooting Menu](docs/images/menu-photo.png) | ![RAW Recording](docs/images/raw-recording.png) |

---

## Feature Overview

| Component | Entry Point | Capabilities |
| :--- | :--- | :--- |
| **Unified QEMU `11.1.1` Builder** | `python3 tools/build.py --jobs 4` | Downloads pinned upstream QEMU `11.1.1`, applies root Z8 machine & EXPEED 7 peripheral overlays, supports `--extra-cflags`, and builds `qemu-system-aarch64` + `libz8trace`. |
| **Interactive Web Workstation (`lab/`)** | `cd lab && ./start_lab.sh --main <MAIN>` | Zero-stop `1024×682` LCD + `144×168` Top-LCD console, live Dynamic Bayer photo upload, IMU/Lens/EVF-eye/USB/Audio/CFexpress toggles, generic `--card-dir` virtual card injection. |
| **CLI Menu & Live View Runner** | `Start-Z8.ps1` (Windows) / `tools/z8_run.py` | Boots stock Z8 `C 3.11` into LCD Live View or headless automated menu round-trip checks. |
| **Strict Bring-Up Hardware Probe** | `Test-Z8.ps1` / `tools/z8_bringup.py` | Bounded cold-boot probe that halts immediately on unmodeled MMIO accesses. |
| **Single-Shot 14-Bit `.NEF` Capture** | `tools/z8_capture_probe.py` / `tools/z8_export_nefs.py` | Captures full `8280×5520` 14-bit `.NEF` (packed14 or opt-in `F0` lossless14) to a virtual exFAT card and audits decoded pixels via LibRaw. |
| **TCG Execution Tracing (`plugins/`)** | `plugins/build.py` / `plugins/z8trace.c` | Read-only QEMU 11 API-7 TCG plugin for call-site, memory-watch, and application-ring observation (`plugin-trace.log`). |

---

## Build, Verify & Run

```bash
# 1. Install dependencies (Ubuntu 24.04 / WSL2)
sudo apt-get update && sudo apt-get install -y build-essential ccache ninja-build \
  patch pkg-config libglib2.0-dev libpixman-1-dev zlib1g-dev libfdt-dev libjpeg-dev \
  libx264-dev libx265-dev libavcodec-dev libavutil-dev exfatprogs python3-venv exiftool
# macOS (Homebrew):
# brew install ninja pkg-config glib pixman jpeg-turbo x264 x265 ffmpeg dtc

# 2. Build unified QEMU 11.1.1, libz8trace plugin, and synthetic Bayer input
git clone --branch main https://github.com/YCX81/z8-qemu.git && cd z8-qemu
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-capture.txt
python tools/build.py --jobs 4
python tools/make_cmos.py

# 3. Firmware-free unit tests, C11 ASan/UBSan checks & publication audit
python -B tools/audit_publication.py
sh tests/run.sh
python tools/smoke_qemu.py .build/build/qemu-system-aarch64
python tests/test_unified_11_qemu.py --qemu .build/build/qemu-system-aarch64 --output .local/u11-check

# 4. Launch the interactive lab workstation (http://127.0.0.1:8788/)
cd lab && ./start_lab.sh \
  --main ../.local/firmware/z8-c311-main.bin \
  --raw ../.local/input.raw
```

## Documentation & License

- [Interactive Lab Guide (EN)](lab/README.md) · [交互式实验台说明 (中文)](lab/README.zh-CN.md) · [TCG Tracing Plugin (`plugins/`)](plugins/README.md)
- [Build Guide](docs/build.md) · [Firmware Prep](docs/firmware.md) · [Architecture](docs/architecture.md) · [Testing](docs/testing.md) · [Publication Policy](docs/publication.md)
- Based on [QEMU 11.1.1](https://www.qemu.org/), [WonderLantern/z8-qemu](https://github.com/WonderLantern/z8-qemu), selectively ported peripherals from [WonderLantern/z63-qemu](https://github.com/WonderLantern/z63-qemu), and [WonderLantern/z9-qemu](https://github.com/WonderLantern/z9-qemu). Licensed under `GPL-2.0-or-later` ([COPYING](COPYING), [NOTICE.md](NOTICE.md)).
