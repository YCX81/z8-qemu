# Nikon Z8 Unified Interactive Lab (`z8-interactive-lab`)

**English** | [简体中文](README.zh-CN.md)

A flagship local pre-flash whole-system emulator and manual interactive test bench for **Nikon Z8 (`C3.11` / `V71.7-r25` No-Fenestra `C 4.10` / `V71.7-r17` / any custom `main.main`)**, built on the **unified QEMU `11.1.1`** stack (native Apple Silicon build combining upstream `WonderLantern/z8-qemu`, selectively ported EXPEED 7 peripherals from `WonderLantern/z63-qemu`, and local Z8-exclusive enhancements).

---

## Core Architecture Upgrades (Three-Step Integration Overview)

### Step 1: Unified QEMU `11.1.1` Base + Z8-Exclusive Enhancements
- **Upgraded to upstream `WonderLantern/z8-qemu` (commit `d50b07d`, QEMU `11.1.1`)**:
  - Full **Wave5 video encode/decode** (`wave5-vpu-model` + `wave5-host-codec-diagnostic` + `wave5-host-decoder-diagnostic`, backed by Homebrew `ffmpeg 9.1` `libavcodec`) plus a local **16-aligned coded height / `YUVJ420P` fix** (`wave5-coded-height-align`);
  - Native **HE / HE\* compression pipeline** (`engine152c-stream-receiver-model`, `engine152c-he-still-model`) and **CPU-RAM 45MP JPEG injection** (`engine15e2-cpu-ram-source-model`);
  - **48 kHz stereo body audio output** (`serial5-audio-output` → `wav` / `coreaudio`, with one-click `audio-out.wav` download in the web console) + **TX16 narrow 16-bit chime/SFX models** (`serial5-tx16-ring-model`, `serial5-tx16-sfx-model`);
  - Real **SDHCI controller** (`0x17820000`) and **3-core DSP boot & full session mailboxes** (`dsp-boot-mailbox-model` + `dsp-session-init-model` + `dsp-motion-functional-model` + `dsp-correction-init-model`);
  - **Native STM32F4 EX MCU** + **`144×168` Top-LCD shoulder display** rendering (`toplcd-live`) + QEMU 11 API-7 **`libz8trace.dylib`** dynamic instrumentation plugin;
  - Retains all local Z8-exclusive enhancements: zero-stop **`scanout-live` v2** (`<IIIIIIIIQQQQ` 64-byte seqlock shared memory carrying LCD + Top-LCD + eye-sensor status flags), **eye proximity sensor** (GPIO44 `0x0d15100c` bit13 + GIC INTID 68 + I2C ch3 `0x38`, defaults to away = rear LCD, live toggle to EVF), **CFexpress cold-reset hotplug** (`cfexpress-card` / `cfexpress-card-present`), `icount_set_warp_inhibit`, and the `nikon-z8-bringup` machine alias (inheriting all `nikon-z8-full-lab` capabilities).

### Step 2: Selectively Ported `WonderLantern/z63-qemu` Common EXPEED 7 Peripherals
Cross-checked address-by-address against local Z8 `C3.11` firmware—the EXPEED 7 hardware registers and interrupts match identically:
- **STM32 clock & TIM10 throttling (`0058`)**: Supports the `Z8_MCU_SYSCLK_HZ` environment variable override and TIM10 1 ms capture throttling so an idling native MCU does not slow down emulation.
- **6-axis body IMU (ICM-42688-P, `0050`)**: Attached on **I2C ch3 address `0x68`** (`WHO_AM_I = 0x47`) with full 8-bank registers, accelerometer/gyroscope/2048 B timestamped FIFO, linked to Z8 orientation register `0x1d`; supports runtime QMP / web live switching of `imu-mg` (landscape / portrait / overhead) and `imu-dps` (constant-rate panning / `sine` handheld micro-shake).
- **Virtual Z-mount lens peer (`0057`)**: Attached on **Serial ch3** (8 MHz 16-bit frame protocol + GPIO RDY/REQ), reports a synthetic **`10-1000mm f/1`** zoom lens, and supports runtime attach/detach (`lens-mounted`) and live zoom (`lens-focal-mm` `10..1000`).
- **Device-mode USB-C DWC3 + USB/IP (`0046`)**: Full DWC3 controller (`0x17880000`, GIC SPI `108`), USB PHY0 (`0x17A20000`), Type-C Assist (`0x17A40000`, GIC SPI `109`), VBUS GPIO, and built-in **USB/IP server**, paired with the pure-Python cross-platform PTP client [`z8_ptp_client.py`](z8_ptp_client.py) (no Linux `vhci-hcd` needed; connects natively on macOS).

### Step 3: Dynamic Real Bayer Sensor Sources
- **Dynamic Bayer shared-memory hot injection (`bayer-live` / `bayer-live-file`)**:
  - Breaks completely free of static color bars! Streams any 12/14-bit linear RGGB sensor frame over `NZ8B` 64-byte seqlock shared memory, automatically invalidates `raw_pipeline_cache[0..2]`, and refreshes real Z8 Live View within 1 second without restarting QEMU (ideal for testing 3D LUTs, Film Simulation, HDF highlight halation, auto-metering, and portrait/bird scenes).
  - Companion [`bayer_feed.py`](bayer_feed.py) includes 5 built-in test scenes (`colorchecker` 24-patch chart, `night_hdf` night bokeh highlights, `portrait`, `bird_sky` bird in blue sky, `gradient` tonal ramp) plus **direct upload of any PNG / JPG / WebP photo converted live into 12-bit RGGB for sensor injection**.

---

## One-Command Launch & Web Interactive Console

```bash
cd lab
./start_lab.sh
```

Open **`http://127.0.0.1:8788/`** in your browser (automatically loads unified QEMU `11.1.1`, defaults to the Chinese camera UI, and spins up `bayer.shm`, `usbip.sock`, and 48 kHz WAV audio recording).

The right-hand control panel provides **4 tabs**:
1. **Live Diagnostics**: Firmware Build ID, active menu page, NoFenestra hardware gates, V71.7 Layer 0 / 3D LUT, Live Photo, and playback status.
2. **Peripherals & Sensor Source (New)**:
   - **Dynamic Sensor Source**: One-click live switching between stock color bars / 24-patch ColorChecker / Night Bokeh HDF / Portrait / Bird Sky / Gradient, or pick a local PNG/JPG image to stream directly into the sensor.
   - **Eye-Sensor EVF & Virtual Z Lens**: Toggle rear LCD ↔ eye-on EVF, mount/unmount the lens, and adjust focal length across `10–1000mm` via slider or preset buttons.
   - **6-Axis Body IMU**: One-click switch between Level Static / Portrait 90° / Overhead 90° / Horizontal Pan / Handheld Micro-Shake (`sine`).
   - **USB-C DWC3 / USB/IP**: Plug/unplug the USB-C cable and view the USB/IP PTP connect command and enumeration status.
3. **Firmware & Virtual Card**: Hot-swap firmware images, switch card presets (`nofenestra` / `fenestra` / `blank` / `safeflag` / `none`), import `.cube` LUTs, and browse/download files on the virtual card.
4. **Events & Logs**: Live action event stream and QEMU `stderr` tail log.

### Common Launch Options

```bash
# 1. Test any firmware image (stock C3.11 or custom main.main)
./start_lab.sh --main /path/to/your/main.main

# 2. Test blank-card Safe Bypass (NO_CARD) or SAFE.FLAG bypass
./start_lab.sh --card-mode blank
./start_lab.sh --card-mode safeflag

# 3. Test a virtual card with the full Fenestra plugin suite (STARTUP-Z8.0 + five .wlm plugins)
./start_lab.sh --main /path/to/your/v71r7-lut-preview/main.main \
               --card-mode fenestra

# 4. Import a local directory of .cube LUTs into FENESTRA/LUTS/ on the virtual card
./start_lab.sh --lut-dir /path/to/my-luts

# 5. Reuse the same virtual card file (test cold-reboot persistence across runs)
./start_lab.sh --card ./my-test-card.raw --reuse-card

# 6. Specify a custom port (run multiple instances in parallel)
./start_lab.sh --port 8790
```

---

## Companion CLI Tools

### 1. Dynamic Sensor Image Feeder (`bayer_feed.py`)
```bash
# Push a built-in scene or any photo into a running bayer.shm
.venv/bin/python3 bayer_feed.py --shm runs/<session>/bayer.shm --scene colorchecker
.venv/bin/python3 bayer_feed.py --shm runs/<session>/bayer.shm --image /path/to/photo.jpg --width 640 --height 428

# Export a standard 32-byte-header NZ9RAW1 file (passable to -M statistics-raw= or bayer-live-file)
.venv/bin/python3 bayer_feed.py --image /path/to/photo.jpg --write-raw /tmp/scene.raw
```

### 2. USB/IP PTP Client (`z8_ptp_client.py`)
After plugging in the USB-C cable under **Peripherals & Sensor Source** in the web console and copying the displayed `usbip.sock` path:
```bash
python3 z8_ptp_client.py unix:/tmp/z8u-xxxxxx/usbip.sock info
python3 z8_ptp_client.py unix:/tmp/z8u-xxxxxx/usbip.sock ls
python3 z8_ptp_client.py unix:/tmp/z8u-xxxxxx/usbip.sock get-latest ./out/
```

---

## Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| `↑` `↓` `←` `→` or `W` `A` `S` `D` | Camera directional pad |
| `Enter` | `OK` confirm |
| `M` | `MENU` button |
| `P` | `PLAY` playback |
| `I` | `i` menu |
| `V` | `● REC` (Live Photo playback / video record) |
| `H` | Toggle half-press shutter (press / release) |
| `Space` | Shutter capture macro (Half → Full → Release + GPIO) |
| `R` | Release shutter |

---

## Rebuilding Unified QEMU `11.1.1` & 3-Tier Automated Verification

### Incremental / Full Build
```bash
python3 tools/build.py --jobs 8
```
- Output binary: `.build/build/qemu-system-aarch64` (incremental rebuild takes ~5 s)
- Output plugin: `.build/build/libz8trace.dylib` (macOS) or `libz8trace.so` (Linux, QEMU 11 API-7)
- Build manifest: `.local/build-manifest.json`

### Run the 3-Tier Verification Suite
```bash
python3 tests/test_unified_11_qemu.py --qemu .build/build/qemu-system-aarch64
```

#### Verified Test Receipts (2026-12-04)
- **Tier 1 (Host C11 ASan + UBSan Unit Tests)**: `PASS` — ICM-426xx IMU 40-packet FIFO & timestamps, Z-mount lens frame protocol & `85mm → code=98` encoding, and Dynamic Bayer seqlock with zero out-of-bounds memory accesses.
- **Tier 2 (QEMU `11.1.1` Live QTest + QMP Hardware Subsystem Regression, 7/7 PASS)**:
  - USB DWC3 (`0x17880000`) + Type-C Assist (`0x17a40000`) + USB/IP socket listener;
  - I2C ch3 `0x68` ICM-42688-P (`WHO_AM_I = 0x47`) + runtime `imu-mg` / `imu-dps`;
  - Synthetic Z-mount lens (`10-1000mm f/1`, runtime attach/detach & `135mm` zoom);
  - Dynamic Bayer (`NZ8B` shm + `NZ9RAW1` file hot-reload);
  - Eye-sensor GPIO44 + I2C `0x38` peer;
  - CFexpress cold-reset hotplug cycle;
  - QEMU 11 API-7 `libz8trace` plugin loading.
- **Tier 3 (Real Nikon Z8 Firmware `v71r7-nofenestra/final/main.main` Full-System Boot + Dynamic Source Hot-Swap)**: `PASS` — Booted to Live View (`1024×682`) in `25.05s`; zero-restart runtime hot-swap to `night_hdf` (`651,206` changed rear-LCD pixels measured) and `colorchecker` (`534,279` changed pixels); real firmware completed 7 eye-sensor I2C `0x38` config writes with `z8_unk = 0`, `z9_unk = 0`, `panics = 0`.
- **Real Browser End-to-End UI Acceptance (`http://127.0.0.1:8789/`)**: `PASS` — `0` JS console errors, `0` failed HTTP 4xx/5xx requests; measured zero-stop Live View streaming at `15.6–16.4 fps`, web-button hot-switching between `colorchecker` / `night_hdf` (`SHM hot-reloads = 2`), lens zoom `85 mm (code=98)`, IMU `1000:0:0`, USB-C `VBUS=1`, and real camera UI menus working end-to-end.

---

## Emulation Coverage vs. Physical Camera Boundaries

- **Covered end-to-end in local QEMU `11.1.1`**: Menu & CJK font/layout rendering, button and dial interactions, real-time 3D LUT and Film Simulation/HDF Live View rendering (with **arbitrary real photos or color charts streamed straight into the sensor**), Safe Bypass (no-card / `SAFE.FLAG`), dual-card persistence and cold-reboot recovery, standby/wake (`ev=7/8/15`), CFexpress hotplug, 48 kHz stereo WAV audio export, Wave5 HEVC/AVC encode/decode (16-aligned fix), HE/HE\* compressed streams, eye-sensor EVF/LCD GPIO44 + I2C switching, 6-axis body IMU attitude/shake injection, virtual Z-mount lens focal length & attach/detach, USB-C DWC3/USB/IP PTP debugging, `libz8trace` dynamic tracing, and zero-anomaly audits for `Z8_UNKNOWN` / `PANIC` / `err_hist`.
- **Still requires final sign-off on a physical camera**: Physical sensor high-speed burst DDR bandwidth and noise characteristics, cycle-accurate EXPEED 7 hardware coprocessor timing and thermal/power behavior, physical IBIS/lens motor response, real Wi-Fi/BLE RF radio, and optical viewing quality on the physical `1280×960` EVF panel.

---

## Attribution & License

This project is licensed under **`GPL-2.0-or-later`**, building upon and crediting upstream open-source contributions:
- [QEMU 11.1.1](https://www.qemu.org/)
- [WonderLantern/z8-qemu](https://github.com/WonderLantern/z8-qemu) (`d50b07d`, Copyright (C) 2026 RdWing / GoldJohnKing)
- [WonderLantern/z63-qemu](https://github.com/WonderLantern/z63-qemu) (`2587125`, patches `0046` / `0050` / `0057` / `0058`)
