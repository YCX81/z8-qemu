# Nikon Z8 Firmware Emulator (`z8-qemu`)

**English** | [简体中文](README.zh-CN.md) · [Detailed Feature & V71.7-r7 Emulation Reference (EN)](docs/features-and-usage.md) · [V71.7-r7 详细功能与仿真验证手册 (简体中文)](docs/features-and-usage.zh-CN.md)

`z8-qemu` is an experimental QEMU-based hardware emulator for **Nikon Z8** (machines `nikon-z8-lab`, `nikon-z8-full-lab`, and `nikon-z8-bringup`), built on a unified **QEMU `11.1.1`** flagship stack combining upstream [WonderLantern/z8-qemu](https://github.com/WonderLantern/z8-qemu) (`d50b07d`), selectively ported EXPEED 7 peripherals from [WonderLantern/z63-qemu](https://github.com/WonderLantern/z63-qemu), and our built-in [`lab/`](lab/README.zh-CN.md) interactive workstation.

It lets you boot an extracted stock Z8 `MAIN` firmware image on **Linux, Windows WSL2, or macOS (Apple Silicon / Intel)**, drive native camera menus & 15+ fps Live View in your browser, hot-swap real Bayer scenes/photos into the ISP at runtime, capture RAW (`.NEF`) / HEVC / H.264 + 48 kHz audio onto a virtual CFexpress card, run C32/C64 Picture Control experiments, and perform **whole-guest emulation & automated verification** for both companion [`fenestra-z8`](https://github.com/YCX81/fenestra-z8) tracks without touching physical hardware:
- **[New · Unified QEMU `11.1.1` Root Engine + Built-in `lab/` Workstation]**: Root `qemu/`, `plugins/`, `tools/build.py`, `tests/`, CI, and [`lab/`](lab/README.zh-CN.md) now natively build and test the unified **QEMU `11.1.1`** stack:
  - **Upstream `WonderLantern/z8-qemu` (`d50b07d`)**: Wave5 H.264/HEVC encode & decode, HE/HE\* RAW, 48 kHz stereo host audio outlet, SDHCI 3.0 (`0x17820000`), 3-core DSP boot & session mailboxes, `144×168` Top-LCD, CFexpress cold-reset hotplug, and QEMU 11 API-7 `libz8trace` TCG plugin.
  - **Ported `WonderLantern/z63-qemu` EXPEED 7 Peripherals**: STM32 50 MHz sysclk / TIM10 throttle, I2C ch3 `0x68` ICM-42688-P 6-axis body IMU, Serial ch3 synthetic `"10-1000mm f/1"` Z-mount lens peer, and device-mode DWC3 (`0x17880000`) + USB Assist (`0x17a40000`) + USB/IP + pure-Python PTP client (`lab/z8_ptp_client.py`).
  - **Dynamic Real Bayer (`bayer-live`)**: Lock-free `NZ8B` shared-memory & `NZ9RAW1` file live Bayer injection (runtime switch ColorChecker / portrait / night bokeh / arbitrary PNG·JPG straight into the ISP with zero restart).
  - **Built-in Web Workstation (`lab/`)**: Single-command `cd lab && ./start_lab.sh` launches the zero-stop live LCD + Top-LCD console, Dynamic Bayer uploader, and Lens/IMU/Eye-EVF/USB/Audio/CFexpress hardware toggles (`z8_unk = 0`, `z9_unk = 0`, `panics = 0`).
- **[Latest · Pure EL1 Flagship] `V71.7-r31` No-Fenestra Pure EL1 (`Z_8_0416.bin`, `C 4.16`, `04.16.p0`, Build ID `0xb99c5ff2`, MAIN `34ab1a4d`) & `V71.7-r30` (`C 4.15`, `0x834b413a`, MAIN `e2ba197f`)**: `r31` passes our **Unified QEMU `11.1.1` 6-Flow Native S&Q Lab E2E** (Video Shooting Menu Row 45 → Page `0x551`, `g2` Row 94 Custom Controls bind, `g1` Row 39 Video `i`-Menu bind, `C 4.16 Pure EL1 +USB` DIAG, Video LiveView `Fn2` Hold+Dial yellow `[S&Q]` pill, and live Video `i`-Menu dial switching; `z8_unk = 0`, `z9_unk = 0`, `panics = 0`), while `r30` passes all 5 whole-guest QEMU suites + Mac Lab 2/2 E2E (incl. 3-Style Optical HDF pixel diffs `>25 RMS`). Both `r30`/`r31` remain `physical_camera_verified = false` pending final Z8 sign-off (built directly on physically verified `V71.7-r25` `C 4.10` and `V71.7-r29` `C 4.14` baselines).
- **Fenestra 5-Plugin SDK Edition `V71.7-r17` (`Z8-v71.7r17-LutPreview-9be010ef`, `04.06.p0`, Bootguard `0x03492697`)**: Verifies native Photo Shooting Menu 3D LUT preview, continuous Model 2A Live Photo, standby/wake hardening, Film Simulation / HDF, and all 5 `.wlm` plugins (`#19-r17` 14/14, `#20-r17` 17/17, `#21-r17` 41/41 PASS).

> [!IMPORTANT]
> **Emulator Only — Never Flash Derived Files to a Camera**
> - This project runs entirely on your computer. It **never** connects to or flashes a physical camera.
> - Official Nikon firmware containers, decryption keys, sensor dumps, prebuilt Fenestra firmware images, `.wlm` binaries, and `ZF_GRAIN.BIN` tables are **not** included in this repository; you must extract stock `MAIN` from your own official `Z_8_0311.bin` package (or supply your own locally built test image).
> - Slot-expansion and overlay tools generate modified local `MAIN` binaries strictly for QEMU experiments. They are **not** valid camera update packages and must **never** be written to a real camera.
> - The default `tools/build.py` builds **only** the clean root `qemu/` machine model and does **not** automatically apply `experiments/` patches or ship Fenestra binaries.

---

## Interface & Verification Preview

### Core Emulation (Stock Z8 C3.11 & Expanded C64 Slots)

| Browser Console (`127.0.0.1:8788`) | Synthetic LCD Live View |
| :---: | :---: |
| ![Browser Interactive Console](docs/images/web-console.png) | ![Synthetic LCD Live View](docs/images/liveview-lcd.png) |
| **Native Photo Shooting Menu** | **Expanded C64 Picture Control Slots** |
| ![Photo Shooting Menu](docs/images/menu-photo.png) | ![C64 Picture Control Slots](docs/images/c64-slot-list.png) |

### `V71.7-r17` Whole-Guest Verification (`fenestra-z8` Integration — `#19-r17` 14/14, `#20-r17` 17/17 & `#21-r17` 41/41 PASS)

| Clean 7-Row `Fenestra` Home Menu | `Plugin Manager` (All 5 `.wlm` Plugins) |
| :---: | :---: |
| ![Fenestra Home Menu](docs/images/v717-fenestra-home-zh.png) | ![Plugin Manager 5 WLM Plugins](docs/images/v717-plugin-manager-5wlm-zh.png) |
| **Photo Shooting Menu Row 47 (`Select LUT` / `选择 LUT`)** | **Native 3D LUT Category Picker (`FENESTRA/LUTS/`)** |
| ![Photo Shooting Menu Row 47](docs/images/v717-lut-photo-menu-zh.png) | ![3D LUT Categories](docs/images/v717-lut-categories-zh.png) |
| **Paginated `.cube` File List in Photo Menu** | **Loaded 3D LUT Status (`Ready` / `已载入`)** |
| ![3D LUT File List](docs/images/v717-lut-list-zh.png) | ![3D LUT Loaded Status](docs/images/v717-lut-loaded-zh.png) |
| **Live View with Real-Time 3D LUT Applied** | **`3D LUT` Plugin (`lut.wlm`) Root Menu** |
| ![Live View Active LUT](docs/images/v717-lut-liveview-active.png) | ![3D LUT Plugin Root Menu](docs/images/v717-lut-plugin-root-zh.png) |
| **`Film Simulation` (`filmsim.wlm`) Root Menu** | **`filmsim.wlm` Debug Subpage** |
| ![FilmSim Root Menu](docs/images/v717-filmsim-root-zh.png) | ![FilmSim Debug Subpage](docs/images/v717-filmsim-debug-zh.png) |
| **`Live Photo` (`livephoto.wlm`) Root Menu** | **Dual-Card C64 `Slot card` (`slotcard.wlm`)** |
| ![Live Photo Plugin Root Menu](docs/images/v717-livephoto-root-zh.png) | ![Dual-Card C64 Slot Card](docs/images/v71-slotcard-en.png) |
| **Runtime `Portrait Video` Gate (`portrait.wlm`)** | |
| ![Portrait Video Runtime Gate](docs/images/v71-portrait-wlm-en.png) | |

---

## Feature Overview

| Feature | Entry Point | What Works Today | Current Scope & Limits |
| :--- | :--- | :--- | :--- |
| **Interactive Lab Workstation (QEMU 11.1.1)** | `cd lab && ./start_lab.sh`<br>`python lab/z8_lab.py` | Zero-stop `1024×682` LCD + `144×168` Top-LCD browser console with live Dynamic Bayer scene/photo injection (`bayer-live`), IMU/Lens/Eye-EVF/USB-C/CFexpress hotplug controls, and 48 kHz audio WAV streaming. | Uses host peers & synthetic/uploaded Bayer frames rather than physical CMOS/ISP silicon; requires user-supplied Z8 `MAIN`. |
| **CLI Interactive Menus & Live View** | `Start-Z8.ps1` (Windows)<br>`tools/z8_run.py` (Linux/WSL) | Boots stock Z8 C3.11 into LCD Live View; supports automated headless menu round-trip checks. | Uses host MCU peers and synthetic Bayer frames rather than physical CMOS/ISP hardware. |
| **Strict Bring-Up Probe** | `Test-Z8.ps1`<br>`tools/z8_bringup.py` | Runs bounded boot checks and halts immediately on any unmodeled MMIO register access. | Optional bootstrap/bus/serial/NAND fixtures are explicit test assumptions, not proof of bare-metal boot. |
| **Single-Shot NEF Capture** | `tools/z8_capture_probe.py`<br>`tools/z8_export_nefs.py` | Captures a full-resolution `8280×5520` 14-bit `.NEF` (uncompressed/packed14 or opt-in `F0` lossless14) to a virtual exFAT card and verifies decoded pixels via LibRaw. | Single post-trigger frame only; **RAW pre-release burst capture is not yet complete**. `F0` uses an upstream functional encoder (`HE`/`HE*` unsupported). |
| **C32 / C64 Picture Control Slots** | `tools/z8_slots_acceptance.py` | Expands custom Picture Control slots to **32 or 64** for both Photo and Video (`C-1`–`C-64`), including `.NP3` import, menu selection, virtual NAND save, and cold-boot restore. | Runs on a derived QEMU `MAIN` image; not enabled by default in `Start-Z8.ps1`. |
| **`V71.7-r17` Whole-Guest Firmware & 5-Plugin Verification** | Local `V71.7-r17` `MAIN` + virtual exFAT `FENESTRA/` card | Verifies clean 7-row `Fenestra`, all 5 trilingual `.wlm` plugins (`filmsim`, `livephoto`, `lut`, `slotcard`, `portrait`), Photo Menu Row 47 streaming `.cube` 3D LUT + 528 KiB L2 baked LUT + Movie `pool_suspend` (`0 B`) + physical power-switch OFF→ON / `ev=15` wake (`#19-r17` 14/14, `#20-r17` 17/17 PASS), 3-shot overlapping Model 2A Live burst + `LIVE_BUSY` HUD (`#21-r17` 41/41 PASS), `0-diff` `.NEF`, and EVF Pool #6 DRAM layout. | Requires a locally built Fenestra `V71.7-r17` `MAIN` & card assets (not shipped here). QEMU models `1024×682` LCD only (no physical `1280×960` EVF panel); `V71.7-r17` is **`physical_camera_verified = false`**. |
| **Portrait HUD, EVF & Lab Overlays** | `experiments/20261114/`<br>`experiments/20261111/` | Archived overlays for vertical video OSD + histogram alignment, Wave5 H.264/HEVC + Live audio models, CFexpress hotplug harnesses, and native EXMCU wake paths. | Stored as separate source overlays/patches; **not** automatically applied by the default `tools/build.py` build. |

> Looking for the camera-side **Fenestra Z8 framework, `.wlm` SDK, 5-plugin sources, `from-stock` (`v36`) / `V62` archives, and camera user manual**? See the companion repository: **[fenestra-z8](https://github.com/YCX81/fenestra-z8)**. For this emulator's full workflow and `V71.7-r7` menu/verification reference, see **[Detailed Feature & V71.7-r7 Emulation Reference (EN)](docs/features-and-usage.md)** · **[V71.7-r7 详细功能与仿真验证手册 (简体中文)](docs/features-and-usage.zh-CN.md)**.

---

## `V71.7-r31` / `V71.7-r30` (No-Fenestra Pure EL1) & `V71.7-r17` Whole-Guest Verification (`fenestra-z8` Integration)

### 0. Latest `V71.7-r31` (`C 4.16`) & `V71.7-r30` (`C 4.15`) No-Fenestra Pure EL1 Whole-Guest QEMU + Unified QEMU `11.1.1` Lab E2E

- **`V71.7-r31` (`Z_8_0416.bin`, `0xb99c5ff2`, MAIN `34ab1a4d`) Unified QEMU `11.1.1` 6-Flow Native S&Q E2E**: **`6/6 PASS`** (`z8_unk = 0`, `z9_unk = 0`, `panics = 0`) — verifies Video Shooting Menu Row 45 → Page `0x551` (14 rows), `g2` Custom Controls Row 94 (`Fn2` bind across Banks A–D), `g1` Video `i`-Menu Row 39 (`0x810C` tile), `Z8 Extensions` DIAG (`C 4.16 Pure EL1 +USB`), Video LiveView `Fn2` Hold+Dial yellow `[S&Q]` pill, and live Video `i`-Menu Command Dial switching (plus 81.8 MB hard-audit 82 Stage 1 hooks, CEVA-XM6 `69/69`, Host ASan `118/118`, ARM64 Unicorn `44/44`).
- **`V71.7-r30` (`Z_8_0415.bin`, `0x834b413a`, MAIN `e2ba197f`) 5-Suite Whole-Guest QEMU + Mac Lab 2/2 E2E**: **`5/5 + 2/2 PASS`** (`z8_unk = 0`, `z9_unk = 0`, `panics = 0`) — Suite 1 Menu/Persistence/Standby/Safe-Bypass `28/28`, Suite 2A/2B Live Photo (`12 Mbps` HEVC, `DCIM/100LIVE_` Apple UUID match) + Cold-Boot 3-Style HDF/Dynamic Zf Grain, Suite 3 Native EX MCU EVF `9/9`, Suite 4 Corrupt `PAIRQ.BIN` `.BAK` Power-Loss Resume `9/9`, and Mac Lab 2/2 E2E (including 3-Style HDF Standard/Black Mist/White Mist `>25 RMS` live-pixel diffs & Live → PLAY → REC bridge).
- **Physical Camera Status & Offline Builder**: `V71.7-r31` (`C 4.16`) and `V71.7-r30` (`C 4.15`) remain **`physical_camera_verified = false`** pending final physical Nikon Z8 sign-off (built directly on physically verified `V71.7-r25` `C 4.10` & `V71.7-r29` `C 4.14` baselines). Companion `fenestra-z8/research/z8-live/nfp-builder/` (CLI + macOS App `Z8 Patch Builder`) builds `live-filmsim-nofenestra` (`V71.7-r31`), `live-filmsim` (`V71.7-r17`), and upstream NFP `v0.5.1`.

### 1. Whole-Guest Virtual exFAT Card Layout for Fenestra 5-Plugin `V71.7-r17` (7 Shipping Files)

```text
<virtual-exfat-card>/
├── FENESTRA/
│   ├── STARTUP-Z8.0                 # 64 B      — Fenestra boot/auto-activate configuration
│   ├── filmsim.wlm                  # 32,540 B  — Zf Grain / Ricoh HDF / Per-NP3 plugin
│   ├── livephoto.wlm                # 15,860 B  — Live Photo / Full-Duplex Audio / Debug plugin
│   ├── lut.wlm                      # 15,624 B  — Real-Time 3D LUT switches & Layer 0 Debug plugin
│   ├── slotcard.wlm                 # 56,552 B  — Dual-card C32/C64 Picture Control plugin
│   ├── portrait.wlm                 # 7,348 B   — Portrait Video runtime gate & Debug plugin
│   ├── ZF_GRAIN.BIN                 # 27,588 B  — Nikon Zf C3.01 grain map (ZFG1 + CRC32, user-supplied)
│   ├── *.cube                       # Optional  — Flat .cube LUTs (listed under "Root LUTs")
│   ├── LUTS/<category>/*.cube       # Optional  — Categorized .cube 3D LUTs (<= 2 MiB each)
│   ├── FXPHOTO0.CFG / FXPHOTO1.CFG  # Auto      — Dual-slot CRC32 active 3D LUT path persistence
│   ├── FXLUT0.CFG / FXLUT1.CFG      # Auto      — Dual-slot CRC32 lut.wlm switches ('ZLT1')
│   ├── FLMSIM0.CFG / FLMSIM1.CFG    # Auto      — Dual-slot CRC32 FilmSim/HDF config ('ZFS1')
│   ├── FLMREC0.CFG / FLMREC1.CFG    # Auto      — 95-slot Per-NP3 recipe binding table
│   ├── SLTCARD0.CFG / SLTCARD1.CFG  # Auto      — Dual-slot CRC32 C64 drive selector ('ZSC1')
│   ├── SCSEL0.CFG / SCSEL1.CFG      # Auto      — C64 active slot persistence (Fn dial)
│   ├── SC*.REC                      # Auto      — Card-backed C10-C64 Picture Control store
│   └── live-z8.0 / live-z8.1        # Auto      — Dual-slot CRC32 Live Photo config ('FLP1')
├── LIVE/<folder>/DSC_xxxx.MOV       # Paired 1280x852 HEVC + 48 kHz 24-bit stereo PCM Live clip (~3 s)
└── LIVEDATA/<folder>/DSC_xxxx.{MAN,LVP}
```

### 2. What `V71.7-r17` Verifies Across Automated & Whole-Guest Suites

- **Real-Time 3D LUT Preview, Standby/Wake & Power-Switch Hardening (`#20-r17`: 17/17 PASS)**:
  - Verifies native Photo Shooting Menu Row 47 (`Select LUT` / `选择 LUT`), 23-row paginated category & `.cube` browsing, **528 KiB L2-resident pre-baked `64×64×33` YCbCr 3D LUT**, Layer 0 live preview, 45.4MP JPEG grading with `0-diff` `.NEF`, Movie-mode `pool_suspend` (`0 B` RAM), cold-reboot restore/clear, and physical power-switch OFF→ON + `ev=15` wake recovery (`z8_unk = 0`, `panic = 0`).
- **Continuous Model 2A Live Photo & `LIVE_BUSY` HUD (`#21-r17`: 41/41 PASS)**:
  - Verifies 3-shot overlapping continuous Live Photo bursts on the 24 MiB L1 ring buffer, JPG pairing ticket de-duplication, EVF/LCD `◎LIVE` icon attachment, and `LIVE_BUSY` (`0xc03→0xc07→0xc03`) state transitions (`z8_unk = 0`, `panic = 0`).
- **Offline Verification Suites**:
  - Verifies `0-Q-Spill` static audit (`1,549` linked functions, `0` Q-spills), Host ASan+UBSan (`72/72` PASS), and `11/11` ARM64/Unicorn suites (incl. `r17_fixes_arm` `36/36`).
- **NFP `v0.5.1`-Compatible Offline Builder (CLI Toolkit + macOS App)**: Companion repository [`YCX81/fenestra-z8`](https://github.com/YCX81/fenestra-z8) (`research/z8-live/nfp-builder/` and [Tag `v71.7-r17`](https://github.com/YCX81/fenestra-z8/releases/tag/v71.7-r17)) provides an upstream NFP `v0.5.1`-compatible **CLI toolkit** and **Apple Silicon macOS App** (`Z8 Patch Builder`) supporting both all 15 byte-identical upstream NFP combinations and the full `V71.7-r17` (`live-filmsim` + open-source `FENESTRA/`) overlay directly from stock `Z_8_0311.bin`.
- **Clean 7-Row `Fenestra`, All 5 Trilingual `.wlm` Plugins & Native `Debug Settings` Subpages (`#19-r17`: 14/14 PASS)**:
  - Verifies `filmsim.wlm`, `livephoto.wlm`, `lut.wlm`, `slotcard.wlm`, and `portrait.wlm` (`0` missing SC/TC glyphs across all 5 plugins), live `SLOTS_LANG_GET` (op `15`) switching, and dual-slot config persistence (`z8_unk = 0`, `panic = 0`).

> [!WARNING]
> **Strict QEMU vs. Physical Z8 Verification Boundaries (`physical_camera_verified = false` for `V71.7-r17`)**
> - **LCD Scanout Only (`1024×682`)**: QEMU's `engine1548_scanout` models the `1024×682` LCD panel only (no physical `1280×960` EVF OLED panel).
> - **Synthetic ~24 fps Input & Synchronous Wave5**: Simulated Live View runs on synthetic/host-injected Bayer frames and Wave5 completes synchronously (`avg_wait = 0`). Real EVF/LCD fps, DDR contention, and post-shutter Live `.MOV` cadence **must** be verified on a real Nikon Z8.
> - **Physical Camera Status**: Prior `V71.1–V71.7-r16` physical Z8 profiling drove all `r8`–`r17` root-fixes. **`V71.7-r17` (`9be010ef`, `0x03492697`) is explicitly marked `physical_camera_verified = false` until final field sign-off on a real Z8 body.**

---

## Deployment & Build Guide

### 1. System Requirements

- **OS**: Linux (Ubuntu 24.04 recommended), **macOS (Apple Silicon / Intel via Homebrew)**, or **Windows 11 with WSL2 (`Ubuntu`)**. On WSL2, keep build directories and virtual card images on native Linux `ext4` (e.g., `$HOME/.local/share/nikon-z8-qemu/`), not `/mnt/c/...`.
- **Packages**: Python `3.12+`, `gcc`/`clang` + C++17 (`g++`), `ninja-build`, `patch`, `pkg-config`, `exfatprogs`, `exiftool`, and development headers for `glib-2.0`, `pixman-1`, `zlib`, `libfdt`, `libjpeg`, `x264`, `x265`, and `libavcodec`/`libavutil`.

```bash
# Ubuntu 24.04 / WSL2
sudo apt-get update
sudo apt-get install -y build-essential ccache ninja-build patch pkg-config \
  libglib2.0-dev libpixman-1-dev zlib1g-dev libfdt-dev libjpeg-dev \
  libx264-dev libx265-dev libavcodec-dev libavutil-dev exfatprogs \
  python3-venv exiftool

# macOS (Homebrew)
brew install ninja pkg-config glib pixman jpeg-turbo x264 x265 ffmpeg dtc
```

### 2. Build Unified QEMU 11.1.1, Trace Plugin & Synthetic Sensor Input

```bash
git clone --branch main https://github.com/YCX81/z8-qemu.git
cd z8-qemu

python3 -m venv "$HOME/.local/share/nikon-z8-qemu/venv"
source "$HOME/.local/share/nikon-z8-qemu/venv/bin/activate"

python -m pip install -r requirements.txt
python -m pip install -r requirements-capture.txt
python -m pip install -r requirements-c10.txt

# Downloads official QEMU 11.1.1, verifies SHA-256, applies qemu/ + qemu/overlay/ Step 1-3 stack,
# and compiles qemu-system-aarch64 + libz8trace.{so,dylib}
python tools/build.py --jobs 4

# Generates the synthetic Bayer sensor frame at .local/input.raw
python tools/make_cmos.py

# Firmware-free unit, C11 ASan/UBSan, and live QEMU 11.1.1 QTest/QMP contract checks
sh tests/run.sh
python tools/smoke_qemu.py .build/build/qemu-system-aarch64
python tests/check_z8_machine.py --qemu .build/build/qemu-system-aarch64
python tests/test_unified_11_qemu.py --qemu .build/build/qemu-system-aarch64 --output .local/u11-check
```

### 2b. Launch the Built-In Interactive Lab Workstation (`lab/`)

```bash
cd lab
./start_lab.sh --main /path/to/your/z8-main.bin --raw ../.local/input.raw --port 8788
# Open http://127.0.0.1:8788/ in your browser (see lab/README.zh-CN.md for full API & hardware controls)
```

### 3. Prepare the Nikon Z8 C3.11 `MAIN` Image

Place your self-extracted, decrypted, uncompressed `MAIN` payload at `.local/firmware/z8-c311-main.bin`:

| File | Exact Byte Size | SHA-256 | Notes |
| :--- | :--- | :--- | :--- |
| `Z_8_0311.bin` | `99,051,117` | `d67413c2ede6b9ce8887175f20700bd9fbad2a973a4820968c45503d15d80d96` | Official encrypted update container (**cannot** be passed directly to QEMU). |
| `z8-c311-main.bin` | `81,807,709` | `2b43a31c9de838f84b12416de4348a7004e65be07f853ec56ec2b10f3a8e3853` | Extracted from `eg2070_0311b0.bi` after stripping the trailing 2-byte CRC. |

---

## Feature Usage Guide

### 1. Interactive Browser Console, Menus & Live View

```powershell
# Windows (PowerShell wrappers calling WSL Ubuntu)
.\Start-Z8.ps1
.\Start-Z8.ps1 -Headless -Seconds 360 -MenuTest -RequireLiveView
.\Test-Z8.ps1
```

```bash
# Linux / WSL directly
python tools/z8_run.py \
  --firmware .local/firmware/z8-c311-main.bin \
  --qemu "$HOME/.local/share/nikon-z8-qemu/work/build/qemu-system-aarch64" \
  --raw .local/input.raw \
  --output "$HOME/.local/share/nikon-z8-qemu/runs/demo-01" \
  --port 8788
```

### 2. Single-Shot RAW (`.NEF`) Capture & `F0` Lossless14 Audit

| RAW Recording Menu Setup | Virtual Card Photo Playback |
| :---: | :---: |
| ![RAW Recording Menu](docs/images/raw-recording.png) | ![Photo Playback Screen](docs/images/playback-photo.png) |

```bash
python tools/z8_capture_probe.py \
  --firmware .local/firmware/z8-c311-main.bin \
  --qemu "$HOME/.local/share/nikon-z8-qemu/work/build/qemu-system-aarch64" \
  --raw .local/input.raw \
  --output "$HOME/.local/share/nikon-z8-qemu/runs/capture-packed14" \
  --seconds 600 --settle 10 \
  --capture-properties profiles/z8-capture-properties.json \
  --card --gpio --rtc-status --capture-selector \
  --tagged-input --capture-pixels --skip-cseq-repeat --wait-capture-work \
  --menu-actions menu,down,down,down,down,down,down,down,down,right,right,up,up,up,up,j,left,down,down,right,up,j
```

Swap `--capture-properties` to `profiles/z8-lossless14-properties.json` for opt-in `F0` lossless14, then export & verify pixels with `tools/z8_export_nefs.py` and `tools/z8_photo_audit.py`.

### 3. Custom Picture Control Slot Expansion (`C32` / `C64`)

```bash
WORK="$HOME/.local/share/nikon-z8-qemu/runs/c64-demo"
mkdir -p "$WORK"
python tools/z8_slots_acceptance.py --slots 64 --phase create --gui photo \
  --firmware .local/firmware/z8-c311-main.bin \
  --qemu "$HOME/.local/share/nikon-z8-qemu/work/build/qemu-system-aarch64" \
  --raw .local/input.raw --output "$WORK/01-photo-create" --media "$WORK/c64-nand.img"
python tools/z8_slots_acceptance.py --slots 64 --phase restore --gui photo \
  --firmware .local/firmware/z8-c311-main.bin \
  --qemu "$HOME/.local/share/nikon-z8-qemu/work/build/qemu-system-aarch64" \
  --raw .local/input.raw --output "$WORK/02-photo-restore" --media "$WORK/c64-nand.img" \
  --expected "$WORK/01-photo-create/expected-records.json"
```

### 4. Archived Lab Experiments (`experiments/`)

| Portrait Video Recording HUD (`90°` Upright) | Electronic Viewfinder (`EVF` Output 4, `1280×960` Experiment) |
| :---: | :---: |
| ![Portrait Video Recording HUD](docs/images/portrait-video-rec.png) | ![EVF Viewfinder Simulation](docs/images/evf-viewfinder.png) |

- `experiments/20261114/portrait-full/` (vertical video OSD + histogram), `experiments/20261111/wave5/` (Wave5 + Live audio), `experiments/20261111/card-hotplug/` (CFexpress hotplug), and `experiments/20261111/exmcu/` (native EXMCU). Default `tools/build.py` does **not** auto-apply `experiments/` patches; see [docs/features-and-usage.md](docs/features-and-usage.md) for baseline rules.

---

## Precautions, Further Documentation & Credits

1. **Never flash derived `MAIN` files** to a camera; keep proprietary firmware, keys, and `ZF_GRAIN.BIN` in `.local/` or outside Git and run `python -B tools/audit_publication.py` before committing.
2. **Always use fresh `--output` directories** and inspect `result.json`, not just exit code `0`.
3. **Complete Guides**: [Detailed Feature & V71.7-r7 Emulation Reference (EN)](docs/features-and-usage.md) · [V71.7-r7 详细功能与仿真验证手册 (简体中文)](docs/features-and-usage.zh-CN.md) · [Build Details](docs/build.md) · [Firmware Input](docs/firmware.md) · [C32/C64 Slots](docs/z8-c32.md) · [RAW Capture Probe](docs/z8-capture-probe.md) · [Per-Photo & F0 Audit](docs/z8-photo-audit.md) · [Publication Policy](docs/publication.md).
4. **Upstream & License**: Built on [QEMU 11.1.1](https://www.qemu.org/) integrating [WonderLantern/z8-qemu](https://github.com/WonderLantern/z8-qemu), EXPEED 7 peripherals ported from [WonderLantern/z63-qemu](https://github.com/WonderLantern/z63-qemu), and heritage from [WonderLantern/z9-qemu](https://github.com/WonderLantern/z9-qemu); uses [LibRaw](https://github.com/LibRaw/LibRaw). Licensed under `GPL-2.0-or-later` ([COPYING](COPYING), [NOTICE.md](NOTICE.md)).
