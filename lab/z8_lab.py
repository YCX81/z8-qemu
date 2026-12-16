#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Nikon Z8 Interactive Pre-Flash Lab (Unified QEMU 11.1.1 + Zero-Stop scanout-live + Dynamic Bayer).

Boots stock or custom Z8 C3.11 MAIN firmware locally on unified QEMU 11.1.1 with
virtual exFAT CFexpress, zero-stop 1024x682 scanout-live + Top-LCD, Dynamic Bayer
live shm feed, Body IMU (ICM-426xx), Synthetic Z-mount Lens, Device-mode DWC3
USB/IP, and Eye-sensor EVF/LCD control.
"""
from __future__ import annotations

import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
import mimetypes
import mmap
import os
from pathlib import Path
import queue
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from PIL import Image

LAB_ROOT = Path(__file__).resolve().parent
Z8_QEMU_ROOT = LAB_ROOT.parent
NIKON_ROOT = Z8_QEMU_ROOT.parent
Z8_TOOLS_DIR = Z8_QEMU_ROOT / "tools"

sys.path.insert(0, str(LAB_ROOT))
sys.path.insert(0, str(Z8_TOOLS_DIR))

import bayer_feed  # noqa: E402
import ccomp_command_peer  # noqa: E402
import exfat_card  # noqa: E402
from guest_transport import Transport  # noqa: E402
from mcu_frames import frames as mcu_frames, status_body  # noqa: E402
from deliver_mcu_frame import deliver  # noqa: E402
from receive_mcu_tx import receive  # noqa: E402
from probe_adc_capture import at as probe_at  # noqa: E402
from probe_tasks import settle as probe_settle  # noqa: E402
import probe_graphics_image  # noqa: E402
import rtc_mcu_input  # noqa: E402
import service_z9_mcu  # noqa: E402
from service_serial8 import WritePeer  # noqa: E402
import z8_nvme_evidence  # noqa: E402
import z8_resources  # noqa: E402
from z8_properties import make_boundary_peer  # noqa: E402

# Avoid dumping thousands of continuous-tx-*.bin files during long interactive sessions.
_ORIG_PGI_SAVE = probe_graphics_image.save


def _fast_pgi_save(guest, stem, address, length):
    return guest.read_bytes(address, length)


# Verified Z8 C3.11 MCU family-2 button byte offsets (124-byte key body)
BUTTON_OFFSETS: dict[str, int] = {
    "rec": 0x09,
    "right": 0x22,
    "left": 0x23,
    "up": 0x24,
    "down": 0x25,
    "ok": 0x2A,
    "fn1": 0x3B,
    "fn2": 0x3C,
    "fn3": 0x3D,
    "menu": 0x43,
    "playback": 0x44,
    "j": 0x4A,
    "disp": 0x53,
    "i_btn": 0x48,
}

LANG_VALUES: dict[str, int] = {
    "en": 0x00000000,
    "ja": 0x01000000,
    "zh-CN": 0x08000000,
    "zh-TW": 0x09000000,
}

PAGE_NAMES: dict[int, str] = {
    0: "取景 / LiveView",
    1: "主菜单标签栏",
    25: "照片拍摄菜单",
    0x0FE: "视频拍摄菜单",
    0x1F4: "g1 自定义 i 菜单",
    0x1F5: "g1 选择 i 菜单项",
    0x1F6: "g2 自定义控制",
    0x235: "g2 选择控制功能",
    0x297: "设定菜单 (Setup)",
    0x551: "慢与快动作 (S&Q)",
    0x552: "照片回放",
    0x553: "照片回放",
    0x56C: "视频 / 实况回放",
    0x5D5: "Z8 扩展设置 (NoFenestra)",
    0x5D6: "选择 3D LUT",
    0x5D8: "视频 i 菜单",
    1495: "取景 / Standby",
}

# Full v71r7 / nofenestra / playback / audio / CPU-RAM property set
FULL_EXTRA_PROPERTIES: list[str] = [
    "z8-secondary-resample-model=on",
    "z8-video-interface-model=on",
    "z8-video-serial-input=0:0:0:0",
    "z8-video-ring-stop-model=on",
    "wave5-vpu-model=on",
    "wave5-host-codec-diagnostic=on",
    "wave5-irq=120",
    "z8-yuv-data-model=on",
    "z8-yuv-dma-model=on",
    "z8-yuv-single-model=on",
    "z8-video-source-end-model=on",
    "video-processing-config-model=on",
    "video-initial-reset-model=on",
    "video-nr-reset-model=on",
    "z8-video-data-model=on",
    "raw-pipeline-input-pair-model=on",
    "raw-source-boundary-model=on",
    "raw-pipeline-151c-completion-model=on",
    "raw-pipeline-1514-completion-model=on",
    "event1508-secondary-timing-model=on",
    "capture-gpio-model=on",
    "ccomp-gpio-model=on",
    "primary-d980-config-model=on",
    "primary-d980-stream-model=on",
    "engine152c-config-model=on",
    "engine152c-request-model=on",
    "engine151-raw-output-model=on",
    "engine1544-config-model=on",
    "engine1544-neutral-copy-model=on",
    "engine1540-descriptors-model=on",
    "engine1540-parameters-model=on",
    "engine1540-control-model=on",
    "engine1540-frame-pass-model=on",
    "primary-stopped-source-reset-model=on",
    "primary-reset-parameter-retention-model=on",
    "primary20-empty-reset-model=on",
    "primary-d980-packed14-model=on",
    "primary-d980-single-frame-model=on",
    "primary-d980-source-notify-model=on",
    "primary-d980-prepared-start-model=on",
    "primary-d980-channel-boundary-model=on",
    "primary-capture-direct-stop-model=on",
    "engine1543-capture-control-model=on",
    "engine15e2-config-model=on",
    "engine153-config-model=on",
    "engine153-inplace-identity-model=on",
    "engine151-capture-pixels-model=on",
    "engine151-average-result-model=on",
    "engine15e2-jpeg-model=on",
    "engine15e2-deferred-input-model=on",
    "engine15e2-limit-disabled-model=on",
    "engine15e2-result474-model=on",
    "engine15e2-preflight-model=on",
    "capture-nv16-pipeline-model=on",
    "engine1542-ram-input-control-model=on",
    "capture-thumbnail-nv16-model=on",
    "output-buffer-ownership-model=on",
    "engine1540-lossless14-model=on",
    "engine15e2-bank1-jpeg-model=on",
    "engine15e2-video-source-model=on",
    "engine15e2-cpu-ram-source-model=on",
    "video-nr-empty-reset-model=on",
    "z8-photo-menu-stop-model=on",
    "z8-1534-bank0-d980-identity-model=on",
    "capture-stream-rearm-model=on",
    "z8-d980-internal-start-model=on",
    "z8-hsfc152c-control-model=on",
    "z8-hsfc152c-pixels-model=on",
    "z8-hsfc1530-decode-model=on",
    "z8-hsfc1530-u16-model=on",
    "z8-hsfc151-pixels-model=on",
    "z8-hsfc1540-lossless-model=on",
    "z8-hsfc153c-lossless-model=on",
    "z8-153c-ordinary-lossless-model=on",
    "z8-153-ordinary-retained-start-model=on",
    "wave5-z8-header-report-model=on",
    "wave5-z8-session-reset-model=on",
    "codec-spi-register-peer=on",
    "serial5-audio-config-model=on",
    "serial5-tx-drain-model=on",
    "serial5-tx16-ring-model=on",
    "serial5-tx16-sfx-model=on",
    "serial5-tx-counter-clock=on",
    "lpcm-host-conversion-model=on",
    "lpcm-ram-aperture-fixture=on",
    "z8-serial5-config-model=on",
    "z8-heif-secondary-stop-model=on",
    "engine153-alternate-bank-model=on",
    "z8-jpeg-decode=on",
    "wave5-upstream-model=on",
    "pcie-link-diagnostic-mask=4",
    "pcie-dbi-model=on",
    "pcie-ram-dma-input=on",
    "pcie-image-ram-dma-input=on",
    "pcie-intx-model=on",
    "sensor-frame-tag-model=on",
]

# Unified QEMU 11.1.1 verified full property suite (base + capture + HE/HE* + Wave5 + Audio + DSP + EXPEED 7 Step 2-3)
UNIFIED_11_EXTRA_PROPERTIES: list[str] = [
    "z8-sd-empty-fixture=on",
    "raw-pipeline-input-pair-model=on",
    "raw-pipeline-151c-completion-model=on",
    "raw-pipeline-1514-completion-model=on",
    "capture-gpio-model=on",
    "ccomp-gpio-model=on",
    "primary-d980-config-model=on",
    "primary-d980-stream-model=on",
    "engine152c-config-model=on",
    "engine152c-request-model=on",
    "engine152c-stream-receiver-model=on",
    "engine152c-he-still-model=on",
    "engine151-raw-output-model=on",
    "engine1544-config-model=on",
    "engine1544-neutral-copy-model=on",
    "engine1540-descriptors-model=on",
    "engine1540-parameters-model=on",
    "engine1540-control-model=on",
    "engine1540-frame-pass-model=on",
    "primary-stopped-source-reset-model=on",
    "primary-reset-parameter-retention-model=on",
    "primary20-empty-reset-model=on",
    "primary-d980-packed14-model=on",
    "primary-d980-single-frame-model=on",
    "primary-d980-source-notify-model=on",
    "raw-source-boundary-model=on",
    "primary-d980-prepared-start-model=on",
    "primary-d980-channel-boundary-model=on",
    "primary-capture-direct-stop-model=on",
    "engine1543-capture-control-model=on",
    "engine15e2-config-model=on",
    "engine153-config-model=on",
    "engine153-inplace-identity-model=on",
    "engine151-capture-pixels-model=on",
    "engine151-average-result-model=on",
    "engine15e2-jpeg-model=on",
    "engine15e2-deferred-input-model=on",
    "engine15e2-limit-disabled-model=on",
    "engine15e2-result474-model=on",
    "engine15e2-preflight-model=on",
    "capture-nv16-pipeline-model=on",
    "engine1542-ram-input-control-model=on",
    "capture-thumbnail-nv16-model=on",
    "event1508-secondary-timing-model=on",
    "z8-jpeg-decode=on",
    "engine15e2-cpu-ram-source-model=on",
    "wave5-vpu-model=on",
    "wave5-host-codec-diagnostic=on",
    "wave5-host-decoder-diagnostic=on",
    "wave5-coded-height-align=on",
    "serial5-audio-config-model=on",
    "serial5-audio-idle-drain-model=on",
    "ramdmp-load-model=on",
    "video-backend-drain-model=on",
    "video-forced-stop-model=on",
    "video-source-end-model=on",
    "video-peripheral-control-model=on",
    "video-yuv-output-events-model=on",
    "video-preview-ram-model=on",
    "video-main-output-model=on",
    "engine1543-video-control-model=on",
    "event1508-stop-model=on",
    "engine150c-stop-model=on",
    "stream154c-stop-model=on",
    "serial5-tx-drain-model=on",
    "serial5-tx16-ring-model=on",
    "serial5-tx16-sfx-model=on",
    "serial5-playback-ram-aperture-fixture=on",
    "lpcm-host-conversion-model=on",
    "lpcm-ram-aperture-fixture=on",
    "dsp-boot-mailbox-model=on",
    "dsp-ram-aperture-fixture=on",
    "dsp-session-init-model=on",
    "dsp-motion-functional-model=on",
    "dsp-correction-init-model=on",
    "eye-peer-model=on",
    "imu-model=on",
    "imu-mg=0:0:1000",
    "lens-model=on",
    "lens-mounted=on",
    "lens-focal-mm=50",
    "usb-dwc3-model=on",
    "usb-cable=off",
    "pcie-link-diagnostic-mask=4",
    "pcie-dbi-model=on",
    "pcie-ram-dma-input=on",
    "pcie-image-ram-dma-input=on",
    "pcie-intx-model=on",
]

_PROPS_CACHE: dict[str, set[str]] = {}
_VER_CACHE: dict[str, str] = {}


def get_supported_machine_props(binary: Path) -> set[str]:
    key = str(binary.resolve())
    if key not in _PROPS_CACHE:
        out = subprocess.check_output(
            [key, "-M", "nikon-z8-bringup,help"], stderr=subprocess.STDOUT, text=True
        )
        _PROPS_CACHE[key] = set(re.findall(r"^\s+([a-zA-Z0-9_-]+)=", out, re.M))
    return _PROPS_CACHE[key]


def detect_qemu_version(binary: Path) -> str:
    key = str(binary.resolve())
    if key not in _VER_CACHE:
        try:
            out = subprocess.check_output([key, "--version"], stderr=subprocess.STDOUT, text=True)
            m = re.search(r"version\s+([0-9]+\.[0-9]+\.[0-9]+)", out)
            _VER_CACHE[key] = m.group(1) if m else "unknown"
        except Exception:
            _VER_CACHE[key] = "unknown"
    return _VER_CACHE[key]


# Firmware diagnostic memory addresses (Z8 C3.11 + v71r7 / nofenestra)
Z8_NF_QUIESCE_VA = 0xA1171B050
Z8_NF_REGISTRY_VA = 0xA1171B080
Z8_NF_CTRL_VA = 0xA1171B090
Z8_NF_CTRL_MAGIC = 0x31464E5A
Z8_NF_SLOTS_LIMIT = 0xA116D3400
Z8_NF_SLOTS_PROXY = 0xA116D3410
Z8_NF_PORTRAIT_VA = 0xA116D3480
Z8_NF_SQ_STATE_VA = 0xA1171B800
Z8_SQ_MAGIC = 0x3151535A

V71R7_DRAM_ANCHOR_VA = 0xA11640000
V71R7_ANCHOR_MAGIC = 0x56373137
V71R7_LAYER0_MAGIC = 0x4C305637
V71R7_LUT_MAGIC = 0x4C555437

SCANOUT_LIVE_MAGIC = 0x5A384642
SCANOUT_LIVE_HDR_FMT_V1 = "<IIQIIIIQQqII"
SCANOUT_LIVE_HDR_FMT_V2 = "<IIIIIIIIQQQQ"
SCANOUT_LIVE_HDR_SIZE = 64

# Virtual 48 kHz stereo S16LE microphone feeder (50 ms / 2400 stereo frames = 9600 B per block)
PCM_BLOCK_FRAMES = 2400
PCM_BLOCK_BYTES = PCM_BLOCK_FRAMES * 4
PCM_BLOCK_NS = 50_000 * 984  # QEMU ARM 24 MHz counter domain (matches pcm_feeder.py)
PCM_MAX_LATENESS_NS = 2 * PCM_BLOCK_NS


def _build_virtual_mic_pcm(seconds: int = 5) -> list[str]:
    """Synthesize a clean, click-free looping 48 kHz stereo chime (440 Hz L + 550 Hz R) as hex blocks."""
    rate = 48_000
    total_blocks = seconds * 20
    blocks: list[str] = []
    two_pi = 2.0 * math.pi
    for b in range(total_blocks):
        buf = bytearray(PCM_BLOCK_BYTES)
        base = b * PCM_BLOCK_FRAMES
        for i in range(PCM_BLOCK_FRAMES):
            t = (base + i) / rate
            # Gentle pulsing stereo harmonic chime so Live Photo MOV has unmistakable real audio
            env = 0.35 + 0.25 * math.sin(two_pi * 1.0 * t)
            left = int(round(env * 12000.0 * math.sin(two_pi * 440.0 * t)))
            right = int(round(env * 12000.0 * math.sin(two_pi * 550.0 * t)))
            struct.pack_into("<hh", buf, i * 4, left, right)
        blocks.append(buf.hex())
    return blocks


_VIRTUAL_MIC_BLOCKS_HEX: list[str] | None = None


def get_virtual_mic_blocks() -> list[str]:
    global _VIRTUAL_MIC_BLOCKS_HEX
    if _VIRTUAL_MIC_BLOCKS_HEX is None:
        _VIRTUAL_MIC_BLOCKS_HEX = _build_virtual_mic_pcm(5)
    return _VIRTUAL_MIC_BLOCKS_HEX


def _cancelled_by_rx_stop(error: Exception, before: dict[str, Any], after: dict[str, Any]) -> bool:
    exact = "PCM16 input does not match original enabled nonoverlapping9600B RX bank"
    payload = error.args[0] if error.args else None
    return (
        isinstance(payload, dict)
        and payload.get("class") == "GenericError"
        and payload.get("desc") == exact
        and before.get("ready") is True
        and after.get("ready") is False
        and not (after.get("serial_config", 0) & 0x1000)
        and after.get("blocks") == before.get("blocks")
        and after.get("irq_assertions") == before.get("irq_assertions")
    )


class VirtualMicFeeder:
    """Feeds 48 kHz stereo S16LE blocks into QEMU's serial5-pcm16-input on guest RX schedule."""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.blocks = get_virtual_mic_blocks() if enabled else []
        self.due: int | None = None
        self.index = 0
        self.rx_enabled = False
        self.blocks_sent = 0
        self.gaps = 0
        self.last_error: str | None = None
        self._next_idle_poll = 0.0
        self._next_active_poll = 0.0

    def tick(self, g: Z8LabGuest, virtual_ns: int | None = None) -> bool:
        if not self.enabled or not self.blocks:
            return False
        now_w = time.monotonic()
        if not self.rx_enabled and now_w < self._next_idle_poll:
            return False
        if self.rx_enabled and self.due is not None and virtual_ns is not None:
            # Skip redundant QMP polls when the next 50 ms PCM block is still far away
            if virtual_ns + 12_000_000 < self.due and now_w < self._next_active_poll:
                return False
        try:
            ps = json.loads(g.qmp.command("qom-get", path="/machine", property="serial5-pcm16-state"))
        except RuntimeError:
            # Property absent on minimal/stock profile
            self._next_idle_poll = now_w + 1.0
            return False
        rx_on = (ps.get("serial_config", 0) & 0x1001) == 0x1000
        self.rx_enabled = rx_on
        if not rx_on:
            self.due = None
            self._next_idle_poll = now_w + 0.05
            return False
        ns = (
            virtual_ns
            if virtual_ns is not None
            else json.loads(g.qmp.command("qom-get", path="/machine", property="runtime-clock-state"))["virtual_ns"]
        )
        if self.due is None:
            if ps.get("ready"):
                self.due = ns + PCM_BLOCK_NS
            self._next_active_poll = now_w + 0.01
            return False
        if not ps.get("ready") or ns < self.due:
            self._next_active_poll = now_w + 0.01
            return False
        late = ns - self.due
        if late >= PCM_MAX_LATENESS_NS:
            # Interactive lab tolerates occasional host scheduling jitter without aborting QEMU
            dropped = 1 + late // PCM_BLOCK_NS
            self.gaps += int(dropped)
            self.index += int(dropped)
            self.due = ns + PCM_BLOCK_NS
        else:
            self.due += PCM_BLOCK_NS
        block_hex = self.blocks[self.index % len(self.blocks)]
        self.index += 1
        try:
            g.qmp.command(
                "qom-set",
                path="/machine",
                property="serial5-pcm16-input",
                value=f"{ps['phase']}:{ps['local']:x}:960:{block_hex}",
            )
            self.blocks_sent += 1
            self.last_error = None
            self._next_active_poll = now_w + 0.01
            return True
        except RuntimeError as err:
            after = json.loads(g.qmp.command("qom-get", path="/machine", property="serial5-pcm16-state"))
            if _cancelled_by_rx_stop(err, ps, after):
                self.due = None
                self.rx_enabled = False
                return False
            self.last_error = str(err)[:120]
            return False

    def summary(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "rx_enabled": self.rx_enabled,
            "blocks_sent": self.blocks_sent,
            "gaps": self.gaps,
            "last_error": self.last_error,
        }


class FastSpiWritePeer:
    """Zero-disk-IO, unbounded SPI PIO write-clock peer for interactive sessions.

    Unlike probe's diagnostic WritePeer (which runs 2 pmemsave disk writes per
    word and caps at 1024 batches), this clocks ch8/ch9 bursts immediately in
    sub-millisecond wall time so TFTEVFSR (tid 13) finishes 25-word LCD SPI
    sequences well within 1 VSYNC (< 33 ms virtual time) and never overflows
    tid 12's 10-slot VSYNC mailbox pool.
    """

    def __init__(self, g: Z8LabGuest, *, channel: int, wire_bits: int | tuple[int, ...]):
        self.g = g
        self.channel = channel
        self.allowed_bits = (wire_bits,) if isinstance(wire_bits, int) else tuple(wire_bits)
        self.total_words = 0
        self.batches = 0

    def clock_if_ready(self, sampled: dict[str, Any]) -> bool:
        if not sampled.get("pio_active") or not sampled.get("tx_queued") or sampled.get("rx_queued", 0) >= 64:
            return False
        g = self.g
        g.qmp.command("stop")
        try:
            current = json.loads(g.qmp.command("qom-get", path="/machine", property="serial-state"))[self.channel]
            if not current.get("pio_active") or not current.get("tx_queued") or current.get("rx_queued", 0) >= 64:
                return False
            bits = current.get("pio_word_bits")
            if bits not in self.allowed_bits:
                raise ValueError(f"channel {self.channel} PIO width {bits} not in {self.allowed_bits}")
            count = min(int(current["tx_queued"]), 64 - int(current["rx_queued"]))
            if count <= 0:
                return False
            g.qmp.command(
                "qom-set",
                path="/machine",
                property="serial-clock",
                value=f"{self.channel}:" + ("0000" * count),
            )
            self.total_words += count
            self.batches += 1
            return True
        finally:
            g.qmp.command("cont")


def detect_default_paths() -> dict[str, Path | None]:
    qemu_bin = None
    for manifest in (Z8_QEMU_ROOT / ".local/build-manifest.json", LAB_ROOT / "qemu-manifest.json"):
        if manifest.exists():
            try:
                cand = Path(json.loads(manifest.read_text())["binary"])
                if cand.exists():
                    qemu_bin = cand
                    break
            except Exception:
                pass
    if qemu_bin is None:
        for cand in (
            Z8_QEMU_ROOT / ".build/build/qemu-system-aarch64",
            LAB_ROOT / ".build-11.1.1/build/qemu-system-aarch64",
            LAB_ROOT / ".build/build/qemu-system-aarch64",
        ):
            if cand.exists():
                qemu_bin = cand
                break

    main_candidates = [
        Z8_QEMU_ROOT / ".local/firmware/z8-c311-main.bin",
        NIKON_ROOT / "build-tools/livediag/feat-onemov/v71r7-nofenestra/final/main.main",
        NIKON_ROOT / "build-tools/livediag/feat-onemov/v71r7-lut-preview/final/main.main",
        NIKON_ROOT / "_mac-migration/firmware/z8-c311-main.bin",
    ]
    default_main = next((p for p in main_candidates if p.exists()), None)

    raw_candidates = [
        Z8_QEMU_ROOT / ".local/input.raw",
        NIKON_ROOT / "_mac-migration/firmware/input.raw",
    ]
    default_raw = next((p for p in raw_candidates if p.exists()), None)

    grain_candidates = [
        Z8_QEMU_ROOT / ".local/ZF_GRAIN.BIN",
        NIKON_ROOT / "build-tools/livediag/feat-onemov/v71r7-lut-preview/sd-card/FENESTRA/ZF_GRAIN.BIN",
        NIKON_ROOT / "build-tools/livediag/feat-onemov/v71r7-lut-preview/final/delivery-fenestra-r17/ZF_GRAIN.BIN",
    ]
    default_grain = next((p for p in grain_candidates if p.exists()), None)

    fenestra_dir_cand = NIKON_ROOT / "build-tools/livediag/feat-onemov/v71r7-lut-preview/final/delivery-fenestra-r17"
    return {
        "qemu": qemu_bin,
        "main": default_main,
        "raw": default_raw,
        "grain": default_grain,
        "fenestra_dir": fenestra_dir_cand if fenestra_dir_cand.is_dir() else None,
    }


def list_known_firmwares() -> list[dict[str, Any]]:
    candidates = [
        ("本地 Z8 C3.11 Stock (.local)", Z8_QEMU_ROOT / ".local/firmware/z8-c311-main.bin"),
        ("v71r7-nofenestra (最新无Fenestra)", NIKON_ROOT / "build-tools/livediag/feat-onemov/v71r7-nofenestra/final/main.main"),
        ("v71.7-r17 (带Fenestra插件生态)", NIKON_ROOT / "build-tools/livediag/feat-onemov/v71r7-lut-preview/final/main.main"),
        ("原厂 Z8 C3.11 Stock", NIKON_ROOT / "_mac-migration/firmware/z8-c311-main.bin"),
    ]
    out = []
    for label, p in candidates:
        if p.exists():
            st = p.stat()
            out.append({
                "label": label,
                "path": str(p),
                "bytes": st.st_size,
                "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            })
    return out


def build_key_body(
    *,
    key: str | None = None,
    raw_offset: int | None = None,
    half: bool = False,
    full: bool = False,
    movie_mode: bool = False,
    main_delta: int = 0,
    sub_delta: int = 0,
) -> bytes:
    if full and not half:
        half = True
    body = bytearray(124)
    body[0] = 1
    body[4] = 1
    body[7] = int(half)
    body[8] = int(full)
    body[0x0B] = int(main_delta) & 0xFF
    body[0x0C] = int(sub_delta) & 0xFF
    body[0x57] = int(movie_mode)
    if key is not None:
        if key not in BUTTON_OFFSETS:
            raise ValueError(f"Unknown button: {key}")
        body[BUTTON_OFFSETS[key]] = 1
    if raw_offset is not None and 0 <= raw_offset < 124:
        body[raw_offset] = 1
    return bytes(body)


def valid_ram(a: int, n: int = 8) -> bool:
    return (a & 3) == 0 and 0xA00000000 <= a <= 0xA40000000 - n


def valid_any(a: int, n: int = 8) -> bool:
    return (a & 3) == 0 and (
        (0xA00000000 <= a <= 0xA40000000 - n) or (0x40160000 <= a <= 0x45000000 - n)
    )


def rd_int(g, addr: int, size: int) -> int:
    return int.from_bytes(g.read_bytes(addr, size), "little")


class Z8LabGuest(Transport):
    """Flexible Z8 C3.11 guest supporting stock or custom MAIN, virtual exFAT card, and unified QEMU 11.1.1 peripherals."""

    def __init__(
        self,
        *,
        firmware: Path,
        binary: Path,
        raw: Path,
        out: Path,
        card: Path | None,
        scanout_live: Path | None,
        bayer_live: Path | None = None,
        toplcd_live: Path | None = None,
        usbip_socket: Path | None = None,
        audio_wav: Path | None = None,
        profile: str = "full",
        icount_sleep: bool = True,
    ):
        self.firmware = firmware.resolve()
        self.out = out.resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        # Keep Unix socket paths well below macOS 104-byte sun_path limit!
        self.temp = tempfile.TemporaryDirectory(dir="/tmp", prefix="z8l-")
        self.runtime = Path(self.temp.name)
        self.log_path = self.out / "stderr.log"
        self.qtest_log_path = Path("/dev/null")
        self.ram_mib = 1024
        self.accelerator = None
        self.intercept_irq = False
        self.cancel_event = None
        self.supported_props = get_supported_machine_props(binary)
        self.is_qemu_11 = (
            "usb-dwc3-model" in self.supported_props
            or "zr-sd-empty-fixture" in self.supported_props
        )

        base_props = json.loads((Z8_QEMU_ROOT / "profiles/z8-model-properties.json").read_text())["properties"]
        props_map: dict[str, str] = {}
        for item in base_props:
            k, v = item.split("=", 1)
            if k == "z8-sd-empty-fixture" and k not in self.supported_props and "zr-sd-empty-fixture" in self.supported_props:
                k = "zr-sd-empty-fixture"
            if k in self.supported_props:
                props_map[k] = v

        if profile == "full":
            extra = UNIFIED_11_EXTRA_PROPERTIES if self.is_qemu_11 else FULL_EXTRA_PROPERTIES
            for item in extra:
                k, v = item.split("=", 1)
                if k in self.supported_props:
                    props_map[k] = v
        elif card is not None:
            for item in (
                "pcie-link-diagnostic-mask=4",
                "pcie-dbi-model=on",
                "pcie-ram-dma-input=on",
                "pcie-image-ram-dma-input=on",
                "pcie-intx-model=on",
            ):
                k, v = item.split("=", 1)
                if k in self.supported_props:
                    props_map[k] = v

        props_map["statistics-raw"] = str(raw.resolve())
        if scanout_live is not None and "scanout-live" in self.supported_props:
            props_map["scanout-live"] = str(scanout_live.resolve())
        if bayer_live is not None and "bayer-live" in self.supported_props:
            props_map["bayer-live"] = str(bayer_live.resolve())
        if toplcd_live is not None and "toplcd-live" in self.supported_props:
            props_map["toplcd-live"] = str(toplcd_live.resolve())
        if usbip_socket is not None and "usbip" in self.supported_props:
            props_map["usb-dwc3-model"] = "on"
            props_map["usbip"] = f"unix:{usbip_socket}"

        extra_cli: list[str] = []
        if (
            profile == "full"
            and audio_wav is not None
            and "serial5-audio-output" in self.supported_props
            and "," not in str(audio_wav)
        ):
            props_map["serial5-audio-output"] = "z8wav"
            extra_cli += [
                "-audiodev",
                f"wav,id=z8wav,path={audio_wav.resolve()},out.frequency=48000,out.channels=2,out.format=s16",
            ]

        prop_list = [f"{k}={v}" for k, v in props_map.items()]
        sleep_opt = "on" if icount_sleep else "off"
        self.command: list[str] = [
            str(binary.resolve()),
            "-M",
            ",".join(["nikon-z8-bringup", *prop_list]),
            "-kernel",
            str(self.firmware),
            "-accel",
            "tcg,thread=single",
            "-icount",
            f"shift=0,sleep={sleep_opt}",
            "-smp",
            "4",
            "-m",
            "1024M",
            "-display",
            "none",
            "-serial",
            "none",
            "-monitor",
            "none",
            "-S",
            "-no-reboot",
            "-qmp",
            f"unix:{self.runtime}/qmp.sock,server=on,wait=off",
            "-gdb",
            f"unix:{self.runtime}/gdb.sock,server=on,wait=off",
            "-qtest",
            f"unix:{self.runtime}/qtest.sock,server=on,wait=off",
            "-qtest-log",
            "/dev/null",
            *extra_cli,
        ]

        # Attach synthetic Z8 virtual ROM fixtures (same as z8_resources.attach, without stock SHA check)
        entries = z8_resources.plan(native_sampling=True, battery_limits=True)
        for item in entries:
            rom_path = self.out / f"z8-rom-{item['name']}.bin"
            rom_path.write_bytes(item["data"])
            self.command += ["-device", f"loader,file={rom_path},addr={item['address']:#x},force-raw=on"]

        # Synthetic capture ROM cells (selector2 + timing + processing, matching z8_capture_resources.py)
        if profile == "full":
            for fname, addr, raw_bytes in (
                ("z8-capture-selector2.bin", 0x47F5AF42, b"\x01"),
                ("z8-capture-timing-input.bin", 0x47F63022, struct.pack("<H", 1200)),
                ("z8-capture-processing-input.bin", 0x47F5AF4F, b"\x01"),
            ):
                p_bin = self.out / fname
                p_bin.write_bytes(raw_bytes)
                self.command += ["-device", f"loader,file={p_bin},addr={addr:#x},force-raw=on"]

        if card is not None:
            self.command += [
                "-drive",
                f"file={card.resolve()},if=none,id=card,format=raw",
                "-device",
                z8_nvme_evidence.CARD_DEVICE,
            ]

        self.data: dict[str, Any] = {"checks": [], "irq_events": [], "ram_patches": []}
        self.proc = self.qmp = self.qt = self.fp = self.gdb = None
        self.irq: dict[str, Any] = {}
        self._log_offset = 0
        self._z8_unk = 0
        self._z9_unk = 0
        self._panics = 0
        self._stderr_tail: deque[str] = deque(maxlen=120)

    def poll_stderr(self) -> tuple[int, int, int]:
        if not self.log_path.exists():
            return self._z8_unk, self._z9_unk, self._panics
        with self.log_path.open("r", encoding="utf-8", errors="replace") as f:
            f.seek(self._log_offset)
            chunk = f.read()
            self._log_offset = f.tell()
        if chunk:
            self._z8_unk += chunk.count("Z8_UNKNOWN")
            self._z9_unk += chunk.count("Z9_UNKNOWN")
            for ln in chunk.splitlines():
                if ln.strip():
                    self._stderr_tail.append(ln)
                u = ln.upper()
                if "PANIC" in u or "ABORT" in u:
                    self._panics += 1
        return self._z8_unk, self._z9_unk, self._panics

    def log(self) -> str:
        _, z9u, _ = self.poll_stderr()
        return "Z9_UNKNOWN" if z9u else ""

    def __exit__(self, kind, error, tb):
        if self.proc and self.proc.poll() is None:
            try:
                if self.qmp:
                    self.qmp.command("quit")
                self.proc.wait(timeout=3)
            except Exception:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3)
                except Exception:
                    self.proc.kill()
                    self.proc.wait(timeout=3)
        for obj in (self.fp, self.qt, self.gdb):
            if obj:
                try:
                    obj.close()
                except Exception:
                    pass
        if self.qmp:
            try:
                self.qmp.fp.close()
                self.qmp.sock.close()
            except Exception:
                pass
        self.temp.cleanup()


def boot_z8_any_firmware(g: Z8LabGuest, progress) -> dict[str, Any]:
    """Run the Z8 C3.11 native boot handshake using z8-c311-bindings.json (allows patched MAIN)."""
    profile = json.loads((Z8_QEMU_ROOT / "profiles/z8-c311-bindings.json").read_text())
    bindings = profile["bindings"]
    config = profile["boot"]
    points = config["points"]

    def check_cancel():
        if g.cancel_event is not None and g.cancel_event.is_set():
            raise InterruptedError("Cancelled during boot")

    def observe(pcs, timeout=60):
        pending = set(pcs)
        for pc in pending:
            g.rsp(f"Z1,{pc:x},4")
        deadline = time.monotonic() + timeout
        try:
            while pending and time.monotonic() < deadline:
                check_cancel()
                g.qmp.command("cont")
                while g.qmp.command("query-status")["running"] and time.monotonic() < deadline:
                    check_cancel()
                    time.sleep(0.01)
                g.qmp.command("stop")
                for cpu in range(4):
                    text = g.qmp.hmp("info registers", cpu)
                    m = re.search(r"\bPC=([0-9a-fA-F]+)", text)
                    if m:
                        pc = int(m[1], 16)
                        if pc in pending:
                            g.rsp(f"z1,{pc:x},4")
                            pending.remove(pc)
            if pending:
                raise TimeoutError("Boot callbacks timed out: " + ", ".join(hex(p) for p in sorted(pending)))
        finally:
            for pc in pending:
                try:
                    g.rsp(f"z1,{pc:x},4")
                except Exception:
                    pass

    progress("启动固件核心 (1/6): 等待 RX 任务就绪...")
    g.rsp("z1,40160000,4")
    probe_at(g, points["rx_start_ready"])
    check_cancel()

    progress("启动固件核心 (2/6): 注入电源与电池状态...")
    deliver(g, mcu_frames(status_body({0x1C: 2}))[0], prefix="z8-power-", bindings=bindings)
    probe_at(g, points["power_status"])
    probe_at(g, points["system_power_event"])
    probe_settle(g, 1)
    check_cancel()

    batt = bytearray(112)
    batt[0] = 3
    deliver(g, mcu_frames(batt, family=4)[0], prefix="z8-battery-", bindings=bindings)
    probe_at(g, points["lens_request_callback_return"])
    check_cancel()

    progress("启动固件核心 (3/6): 虚拟镜头握手...")
    for index in range(32):
        check_cancel()
        wire = receive(g, prefix=f"z8-boot-out-{index:02d}-", bindings=bindings)
        if wire[0] == 13 and wire[8] in (1, 2, 3, 4):
            body = bytearray(16)
            body[0], body[4] = 0x80 | wire[8], wire[12]
            deliver(g, mcu_frames(body, family=13)[0], prefix=f"z8-boot-lens-{index:02d}-", bindings=bindings)
            _, regs = probe_at(g, points["lens_accept"])
            payload = g.read_bytes(regs["X01"], 8)
            if payload[4] == 0:
                break
    else:
        raise RuntimeError("Lens controller startup did not complete")

    progress("启动固件核心 (4/6): 等待镜头后初始化回调...")
    observe(config["observe_after_lens"], timeout=60)
    check_cancel()

    progress("启动固件核心 (5/6): 发送半按快门唤醒取景管线...")
    deliver(g, mcu_frames(build_key_body(half=True), family=2)[0], prefix="z8-boot-key-", bindings=bindings)
    observe(config["observe_after_half_key"], timeout=60)
    check_cancel()

    progress("启动固件核心 (6/6): 完成取景与通信握手...")
    ccomp = bytearray(16)
    ccomp[0] = 1
    deliver(g, mcu_frames(ccomp, family=9)[0], prefix="z8-boot-ccomp-", bindings=bindings)
    probe_at(g, bindings["rx_after_flag_clear"])
    return bindings


def read_menu_state(g: Z8LabGuest) -> dict[str, Any]:
    try:
        stack = rd_int(g, 0xA032B5160, 8)
        if not valid_ram(stack, 24):
            return {"page_id": 0, "page_name": PAGE_NAMES.get(0, ""), "selected": 0, "count": 0}
        stride = rd_int(g, stack, 4)
        count = rd_int(g, stack + 8, 4)
        data = rd_int(g, stack + 16, 8)
        if not (8 <= stride <= 256 and 1 <= count <= 64 and valid_ram(data, count * stride)):
            return {"page_id": 0, "page_name": PAGE_NAMES.get(0, ""), "selected": 0, "count": 0}
        page = rd_int(g, data + (count - 1) * stride, 8)
        if not valid_ram(page, 96):
            return {"page_id": 0, "page_name": PAGE_NAMES.get(0, ""), "selected": 0, "count": 0}
        identity = rd_int(g, page, 4)
        page_id = identity >> 16
        desc = rd_int(g, page + 80, 8)
        raw_sel = rd_int(g, page + 50, 2) + rd_int(g, page + 88, 2)
        size = rd_int(g, desc + 32, 2) if valid_any(desc, 64) else 0
        return {
            "page_id": page_id,
            "page_hex": hex(page_id),
            "page_name": PAGE_NAMES.get(page_id, f"Page {page_id:#x}"),
            "selected": raw_sel,
            "count": size,
        }
    except Exception:
        return {"page_id": 0, "page_name": "", "selected": 0, "count": 0}


def read_firmware_diagnostics(g: Z8LabGuest) -> dict[str, Any]:
    """Read non-intrusive RAM diagnostics (safe on both stock and v71r7/nofenestra)."""
    diag: dict[str, Any] = {}
    try:
        diag["build_id"] = hex(rd_int(g, 0x401FE060, 4))
    except Exception:
        pass
    try:
        lang_val = rd_int(g, 0xA02F2AB70, 4)
        lang_code = lang_val & 0xFF
        diag["lang_code"] = lang_code
        diag["lang_label"] = {0: "en", 1: "ja", 8: "zh-CN", 9: "zh-TW"}.get(lang_code, f"0x{lang_code:02x}")
    except Exception:
        pass
    try:
        err_hist = g.read_bytes(0xA03E04F44, 0xA0)
        diag["err_nz"] = any(b != 0 for b in err_hist)
    except Exception:
        diag["err_nz"] = False

    diag["menu"] = read_menu_state(g)

    # Zero-Fenestra control state (only populated if magic matches)
    try:
        cb = g.read_bytes(Z8_NF_CTRL_VA, 112)
        vals = struct.unpack_from("<20IQQI", cb, 0)
        if vals[0] == Z8_NF_CTRL_MAGIC:
            diag["nofenestra"] = {
                "boot_phase": vals[1],
                "safe_bypass": vals[2],
                "bypass_reason": vals[3],
                "enabled_mask": hex(vals[4]),
                "c64_limit": rd_int(g, Z8_NF_SLOTS_LIMIT, 4),
                "portrait_gate": rd_int(g, Z8_NF_PORTRAIT_VA, 4),
                "standby_quiesce": rd_int(g, Z8_NF_QUIESCE_VA, 4),
                "cfg_saves_ok": vals[14],
                "cfg_saves_err": vals[15],
            }
    except Exception:
        pass

    # V71R7 anchor & Layer 0 LUT state
    try:
        anc_b = g.read_bytes(V71R7_DRAM_ANCHOR_VA, 64)
        magic, flags, lut_ptr, l0_ptr, _, _, gen = struct.unpack_from("<IIQQQII", anc_b, 0)
        if magic == V71R7_ANCHOR_MAGIC:
            v7: dict[str, Any] = {
                "flags": hex(flags),
                "lut_active": bool(flags & 4),
                "pool_suspended": bool(flags & 2),
                "gen": gen,
            }
            if valid_ram(l0_ptr, 200):
                l0_b = g.read_bytes(l0_ptr, 200)
                lm = struct.unpack_from("<I", l0_b, 0)[0]
                if lm == V71R7_LAYER0_MAGIC:
                    v7["layer0_bytes"] = struct.unpack_from("<I", l0_b, 172)[0]
                    v7["layer0_grades"] = struct.unpack_from("<I", l0_b, 80)[0]
                    v7["layer0_disp_sub"] = struct.unpack_from("<I", l0_b, 28)[0]
            if valid_ram(lut_ptr, 32):
                lc_b = g.read_bytes(lut_ptr, 32)
                lcm, _, active, lgen = struct.unpack_from("<IIII", lc_b, 0)
                if lcm == V71R7_LUT_MAGIC:
                    v7["lut_core_active"] = active
                    v7["lut_core_gen"] = lgen
            diag["v71r7"] = v7
    except Exception:
        pass

    # Live Photo + Playback runtime via Zero-Fenestra FxRegistry (0xA1171B080)
    try:
        fxreg = rd_int(g, Z8_NF_REGISTRY_VA, 8)
        if valid_ram(fxreg, 64) and rd_int(g, fxreg, 4) == 0x47525846:
            ui = rd_int(g, fxreg + 8, 8)
            if valid_ram(ui, 0x9630) and rd_int(g, ui, 4) == 0x4C50554B:
                disp_st = rd_int(g, ui + 40, 4)
                icon_att = rd_int(g, ui + 12296, 4)
                icon_err = rd_int(g, ui + 12312, 4)
                icon_pres = rd_int(g, ui + 0x4818, 4)
                icon_fail = rd_int(g, ui + 0x4820, 4)
                rt = rd_int(g, ui + 8, 8)
                if valid_ram(rt, 23904) and rd_int(g, rt, 4) == 0x4C415231:
                    req = rd_int(g, rt + 1728, 4) & 1
                    cap_phase = rd_int(g, rt + 1620, 4)
                    audio_act = rd_int(g, rt + 18088, 4)
                    audio_warm = rd_int(g, rt + 19236, 4)
                    audio_err = rd_int(g, rt + 19220, 4)
                    audio_trk = rd_int(g, rt + 19228, 4)
                    enc = rd_int(g, rt + 12712, 4)
                    s_job = rd_int(g, rt + 12652, 4)
                    s_err = rd_int(g, rt + 12864, 4)
                    fp = rd_int(g, rt + 1760, 4)
                    ign = rd_int(g, rt + 12800, 4)
                    wr = rd_int(g, rt + 1768, 4)
                    tx_cnt = rd_int(g, rt + 1952, 4)
                    tx_err = rd_int(g, rt + 1956, 4)
                    sb_pause = rd_int(g, rt + 21776, 4)
                    prog = rd_int(g, rt + 21936, 4) & 0xF
                    if disp_st == 0xFFFFFFFF:
                        badge_label = "未附着"
                    elif disp_st & 0x8:
                        badge_label = "错误 (ERR)"
                    elif disp_st & 0x4:
                        badge_label = "录制中 (BUSY)"
                    elif disp_st & 0x2:
                        badge_label = "就绪 (◎ LIVE)"
                    elif disp_st & 0x10:
                        badge_label = "短片就绪 (WARM)"
                    elif disp_st & 0x1:
                        badge_label = f"预录中 ({(disp_st >> 8) & 0xF}/12)"
                    else:
                        badge_label = hex(disp_st)
                    diag["live_photo"] = {
                        "requested": req,
                        "standby_pause": sb_pause,
                        "display_status": disp_st,
                        "display_status_hex": hex(disp_st),
                        "badge_label": badge_label,
                        "live_ready": bool(disp_st != 0xFFFFFFFF and (disp_st & 0x2)),
                        "live_busy": bool(disp_st != 0xFFFFFFFF and (disp_st & 0x4)),
                        "icon_attached": icon_att,
                        "icon_presents": icon_pres,
                        "icon_present_fail": icon_fail,
                        "icon_error": icon_err,
                        "capture_phase": cap_phase,
                        "progress": prog,
                        "audio_active": audio_act,
                        "audio_warm": audio_warm,
                        "audio_error": audio_err,
                        "audio_tracks": audio_trk,
                        "stream_encoded": enc,
                        "stream_job": s_job,
                        "stream_error": s_err,
                        "full_presses": fp,
                        "ignored_presses": ign,
                        "writer_returns": wr,
                        "tx_count": tx_cnt,
                        "tx_err": tx_err,
                    }
            pb = rd_int(g, fxreg + 16, 8)
            if valid_ram(pb, 9672) and rd_int(g, pb, 4) == 0x50425549:
                np_raw = g.read_bytes(pb + 352, 32)
                np_str = np_raw.split(b"\0", 1)[0].decode("ascii", "replace")
                diag["playback"] = {
                    "started": rd_int(g, pb + 40, 4),
                    "error": rd_int(g, pb + 44, 4),
                    "polls": rd_int(g, pb + 48, 4),
                    "key": rd_int(g, pb + 8, 4),
                    "shutdown": rd_int(g, pb + 16, 4),
                    "key_epoch": rd_int(g, pb + 20, 4),
                    "gate": hex(rd_int(g, pb + 32, 8)),
                    "current_id": hex(rd_int(g, pb + 52, 4)),
                    "cache_valid": rd_int(g, pb + 56, 4),
                    "blocked_key_epoch": rd_int(g, pb + 60, 4),
                    "lookup_count": rd_int(g, pb + 64, 4),
                    "lookup_error": rd_int(g, pb + 68, 4),
                    "key_presses": rd_int(g, pb + 88, 4),
                    "native_path": np_str,
                    "badge_attached": rd_int(g, pb + 2080, 4),
                    "disp_callbacks": rd_int(g, pb + 2088, 4),
                    "disp_error": rd_int(g, pb + 2096, 4),
                    "render_request": rd_int(g, pb + 8196, 4),
                    "ui_leaving": rd_int(g, pb + 8200, 4),
                    "ui_polls": rd_int(g, pb + 8204, 4),
                    "ui_presented": rd_int(g, pb + 8208, 4),
                    "ui_detached": rd_int(g, pb + 8212, 4),
                    "ui_render_error": rd_int(g, pb + 8216, 4),
                    "consumed_rec": rd_int(g, pb + 8224, 4),
                    "after_leave_requests": rd_int(g, pb + 8228, 4),
                    "ui_state_calls": rd_int(g, pb + 8232, 4),
                    "ui_state_detached": rd_int(g, pb + 8236, 4),
                    "nb_stage": rd_int(g, pb + 9356, 4),
                    "nb_starts": rd_int(g, pb + 9368, 4),
                    "nb_returns": rd_int(g, pb + 9372, 4),
                    "nb_redirects": rd_int(g, pb + 9376, 4),
                    "nb_w": rd_int(g, pb + 9392, 4),
                    "nb_h": rd_int(g, pb + 9396, 4),
                    "nb_fail": rd_int(g, pb + 9404, 4),
                }
    except Exception:
        pass

    # Slow & Quick Motion (S&Q) runtime telemetry at Z8_NF_SQ_STATE_VA (208 B)
    try:
        sq_blob = g.read_bytes(Z8_NF_SQ_STATE_VA, 208)
        sq_magic = int.from_bytes(sq_blob[0x00:0x04], "little")
        if sq_magic == Z8_SQ_MAGIC:
            def _u32(off: int) -> int:
                return int.from_bytes(sq_blob[off : off + 4], "little")
            diag["sq"] = {
                "mode": _u32(0x04),
                "mute_on": _u32(0x08),
                "hotkey": _u32(0x0C),
                "active_mode": _u32(0x10),
                "active_stride": _u32(0x14),
                "sessions": _u32(0x20),
                "hotkey_cycles": _u32(0x3C),
                "imenu_on": _u32(0x5C),
                "dial_used": _u32(0x60),
                "dial_steps": _u32(0x64),
                "imenu_hits": _u32(0x68),
                "master_on": _u32(0x90),
                "g1_slot_mask": _u32(0x94),
                "g2_btn_mask": [_u32(0x98), _u32(0x9C), _u32(0xA0), _u32(0xA4)],
                "active_bank": _u32(0xA8),
                "f6_on": _u32(0xAC),
                "dial_ui_active": _u32(0xB0),
                "f6_latch_active": _u32(0xB4),
                "f6_latch_ticks": _u32(0xB8),
                "held_btn_mask": _u32(0xBC),
            }
    except Exception:
        pass

    return diag


class LiveFrameHub:
    """Reads zero-stop frames from QEMU's scanout-live mmap and serves MJPEG + PNG."""

    def __init__(self, shm_path: Path):
        self.shm_path = shm_path
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.stop_event = threading.Event()
        self.jpeg: bytes = b""
        self.raw_rgb: tuple[int, int, bytes] | None = None
        self.seq: int = 0
        self.meta: dict[str, Any] = {
            "width": 0,
            "height": 0,
            "lcd_frames": 0,
            "lcd_video_frames": 0,
            "virtual_ns": 0,
            "has_video": False,
            "active": False,
            "stream_fps": 0.0,
            "zero_stop": True,
        }
        self._fps_times: deque[float] = deque(maxlen=24)
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        with self.cond:
            self.cond.notify_all()
        if self._thread.is_alive():
            self._thread.join(timeout=2)

    def publish_image(self, im: Image.Image, meta_update: dict[str, Any] | None = None) -> None:
        rgb = im if im.mode == "RGB" else im.convert("RGB")
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=85)
        jpg = buf.getvalue()
        now = time.monotonic()
        with self.cond:
            self.jpeg = jpg
            self.raw_rgb = (rgb.width, rgb.height, rgb.tobytes())
            self.seq += 1
            self._fps_times.append(now)
            fps = 0.0
            if len(self._fps_times) >= 2:
                dt = self._fps_times[-1] - self._fps_times[0]
                if dt > 0:
                    fps = (len(self._fps_times) - 1) / dt
            self.meta["width"] = rgb.width
            self.meta["height"] = rgb.height
            self.meta["stream_fps"] = round(fps, 1)
            if meta_update:
                self.meta.update(meta_update)
            self.cond.notify_all()

    def get_png(self) -> bytes:
        with self.lock:
            raw = self.raw_rgb
        if not raw:
            return b""
        w, h, data = raw
        im = Image.frombytes("RGB", (w, h), data)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()

    def _loop(self) -> None:
        fd = -1
        mm: mmap.mmap | None = None
        last_seq = 0
        try:
            while not self.stop_event.is_set():
                if mm is None:
                    if not self.shm_path.exists() or self.shm_path.stat().st_size < SCANOUT_LIVE_HDR_SIZE + 4096:
                        time.sleep(0.05)
                        continue
                    fd = os.open(str(self.shm_path), os.O_RDONLY)
                    mm = mmap.mmap(fd, 0, access=mmap.ACCESS_READ)

                hdr_bytes = mm[:SCANOUT_LIVE_HDR_SIZE]
                magic, ver = struct.unpack_from("<II", hdr_bytes, 0)
                if magic != SCANOUT_LIVE_MAGIC:
                    time.sleep(0.015)
                    continue
                if ver >= 2:
                    _, _, seq1, w, h, stride, fmt, flags, lcd_f, vid_f, vns, _ = struct.unpack(
                        SCANOUT_LIVE_HDR_FMT_V2, hdr_bytes
                    )
                    has_vid = bool(flags & 1)
                    active = bool(flags & 2)
                    eye_enabled = bool(flags & 4)
                    eye_evf_near = bool(flags & 8)
                else:
                    _, _, seq1, w, h, stride, fmt, lcd_f, vid_f, vns, has_vid, active = struct.unpack(
                        SCANOUT_LIVE_HDR_FMT_V1, hdr_bytes
                    )
                    eye_enabled = False
                    eye_evf_near = False
                if (seq1 & 1) or seq1 == 0 or seq1 == last_seq:
                    time.sleep(0.015)
                    continue
                nbytes = stride * h
                if not w or not h or SCANOUT_LIVE_HDR_SIZE + nbytes > len(mm):
                    time.sleep(0.015)
                    continue

                pixels = mm[SCANOUT_LIVE_HDR_SIZE : SCANOUT_LIVE_HDR_SIZE + nbytes]
                seq2 = struct.unpack_from("<I" if ver >= 2 else "<Q", mm, 8)[0]
                if seq2 != seq1:
                    # Writer updated concurrently; retry immediately on next tick
                    time.sleep(0.002)
                    continue

                last_seq = seq1
                im = Image.frombuffer("RGB", (w, h), pixels, "raw", "BGRX", stride, 1)
                self.publish_image(
                    im,
                    {
                        "lcd_frames": lcd_f,
                        "lcd_video_frames": vid_f,
                        "virtual_ns": vns,
                        "has_video": bool(has_vid),
                        "active": bool(active),
                        "eye_enabled": eye_enabled,
                        "eye_evf_near": eye_evf_near,
                        "shm_seq": seq1,
                        "zero_stop": True,
                    },
                )
                # Cap JPEG re-encoding to ~20 fps to keep host CPU light
                time.sleep(0.045)
        finally:
            if mm is not None:
                mm.close()
            if fd >= 0:
                os.close(fd)


class InteractiveController:
    """Manages QEMU lifecycle, card seeding/reuse, command queue, and live reboot."""

    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.qemu_bin = args.qemu.resolve()
        self.raw_path = args.raw.resolve()
        self.run_root = args.output.resolve()
        self.run_root.mkdir(parents=True, exist_ok=True)
        self.card_path = args.card.resolve() if args.card else (self.run_root / "virtual-cfexpress.raw")

        self.main_path = args.main.resolve()
        self.card_mode = args.card_mode
        self.profile = args.profile
        self.lang = args.lang
        self.icount_sleep = args.icount_sleep
        self.grain_path = args.grain.resolve() if args.grain and args.grain.exists() else None
        self.fenestra_dir = args.fenestra_dir.resolve() if args.fenestra_dir and args.fenestra_dir.is_dir() else None
        self.lut_dir = args.lut_dir.resolve() if args.lut_dir and args.lut_dir.is_dir() else None
        self.extra_card_files: dict[str, bytes] = {}

        self.session_num = 0
        self.session_stop = threading.Event()
        self.global_stop = threading.Event()
        self.commands: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=64)
        self.events: deque[dict[str, Any]] = deque(maxlen=80)
        self.lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self.hub: LiveFrameHub | None = None
        self.guest: Z8LabGuest | None = None
        self.worker_thread: threading.Thread | None = None
        self.qemu_version = detect_qemu_version(self.qemu_bin)
        self.bayer_feed: bayer_feed.BayerFeedShm | None = None
        self.sock_tmpdir: tempfile.TemporaryDirectory | None = None
        self.usbip_sock_path: Path | None = None
        self.audio_wav_path: Path | None = None
        self.toplcd_shm_path: Path | None = None
        self.bayer_scene: str = "default"

        self.status: dict[str, Any] = {
            "phase": "初始化中...",
            "ready": False,
            "booted": False,
            "qemu_version": self.qemu_version,
            "half_held": True,
            "movie_mode": False,
            "card_present": True,
            "virtual_s": 0.0,
            "wall_s": 0.0,
            "speed_ratio": 0.0,
            "z8_unk": 0,
            "z9_unk": 0,
            "panics": 0,
            "diag": {},
            "subsystems": {},
            "stderr_tail": [],
            "main": str(self.main_path),
            "card_mode": self.card_mode,
            "card_path": str(self.card_path),
            "profile": self.profile,
            "lang": self.lang,
            "session_num": 0,
            "known_firmwares": list_known_firmwares(),
        }

    def log_event(self, kind: str, msg: str) -> None:
        row = {"ts": time.strftime("%H:%M:%S"), "kind": kind, "msg": msg}
        with self.lock:
            self.events.append(row)
        print(f"[{row['ts']}] [{kind}] {msg}", flush=True)

    def _prepare_card(self, reuse: bool) -> Path | None:
        if self.card_mode == "none":
            return None
        if reuse and self.card_path.exists():
            self.log_event("card", f"复用现有虚拟卡（冷重启持久化测试）: {self.card_path.name}")
            if self.extra_card_files:
                tree = dict(self.extra_card_files)
                exfat_card.put_tree(self.card_path, "FENESTRA", tree)
            return self.card_path

        self.log_event("card", f"创建 8 GiB 稀疏 exFAT 虚拟卡 (模式={self.card_mode})...")
        exfat_card.create_exfat_card(self.card_path)

        if self.card_mode == "blank":
            self.log_event("card", "空白卡就绪（无 FENESTRA/ 目录，测试 Safe Bypass NO_CARD）")
            return self.card_path

        tree: dict[str, Any] = {}
        if self.card_mode == "safeflag":
            tree["SAFE.FLAG"] = b"SAFE\n"
            if self.grain_path and self.grain_path.exists():
                tree["ZF_GRAIN.BIN"] = self.grain_path.read_bytes()
            exfat_card.put_tree(self.card_path, "FENESTRA", tree)
            self.log_event("card", "已写入 FENESTRA/SAFE.FLAG（测试 Safe Bypass SAFE_FLAG）")
            return self.card_path

        if self.card_mode == "fenestra" and self.fenestra_dir and self.fenestra_dir.is_dir():
            tree.update(exfat_card.load_host_dir_tree(self.fenestra_dir))

        if "ZF_GRAIN.BIN" not in tree and self.grain_path and self.grain_path.exists():
            tree["ZF_GRAIN.BIN"] = self.grain_path.read_bytes()

        # Always seed a built-in WarmFilm 3D LUT so LUT preview can be tested immediately
        sample_cube = exfat_card.make_sample_cube("WarmFilm 3D Lab", 9)
        tree.setdefault("WarmFilm.cube", sample_cube)
        luts = tree.setdefault("LUTS", {})
        if isinstance(luts, dict):
            demo = luts.setdefault("Demo", {})
            if isinstance(demo, dict):
                demo.setdefault("WarmFilm.cube", sample_cube)
            if self.lut_dir and self.lut_dir.is_dir():
                for p in sorted(self.lut_dir.rglob("*.cube")):
                    rel = p.relative_to(self.lut_dir)
                    cur = luts
                    for part in rel.parts[:-1]:
                        cur = cur.setdefault(part, {})
                    cur[rel.parts[-1]] = p.read_bytes()

        for rel_name, data in self.extra_card_files.items():
            parts = [x for x in rel_name.split("/") if x]
            cur = tree
            for part in parts[:-1]:
                cur = cur.setdefault(part, {})
            if parts:
                cur[parts[-1]] = data

        res = exfat_card.put_tree(self.card_path, "FENESTRA", tree)
        self.log_event("card", f"虚拟卡已写入 {len(res['files'])} 个 FENESTRA 文件")
        return self.card_path

    def start_session(self, *, reuse_card: bool = False) -> None:
        with self._lifecycle_lock:
            self._stop_session_locked()
            self.session_num += 1
            self.session_stop = threading.Event()
            while not self.commands.empty():
                try:
                    self.commands.get_nowait()
                except queue.Empty:
                    break

            run_dir = self.run_root / f"session-{self.session_num:03d}"
            run_dir.mkdir(parents=True, exist_ok=True)
            shm_path = run_dir / "scanout.shm"
            bayer_shm_path = run_dir / "bayer.shm"
            toplcd_shm_path = run_dir / "toplcd.shm"
            audio_wav_path = run_dir / "audio-out.wav"
            for p in (shm_path, bayer_shm_path, toplcd_shm_path, audio_wav_path):
                p.unlink(missing_ok=True)

            self.sock_tmpdir = tempfile.TemporaryDirectory(dir="/tmp", prefix="z8u-")
            sock_dir = Path(self.sock_tmpdir.name)
            usbip_sock_path = sock_dir / "usbip.sock"

            self.bayer_feed = bayer_feed.BayerFeedShm(bayer_shm_path)
            self.bayer_scene = "default"
            self.usbip_sock_path = usbip_sock_path
            self.audio_wav_path = audio_wav_path
            self.toplcd_shm_path = toplcd_shm_path

            hub = LiveFrameHub(shm_path)
            hub.start()
            self.hub = hub

            with self.lock:
                self.status.update({
                    "phase": f"准备虚拟卡与启动 QEMU {self.qemu_version}...",
                    "ready": False,
                    "booted": False,
                    "qemu_version": self.qemu_version,
                    "half_held": True,
                    "movie_mode": False,
                    "card_present": True,
                    "virtual_s": 0.0,
                    "wall_s": 0.0,
                    "speed_ratio": 0.0,
                    "z8_unk": 0,
                    "z9_unk": 0,
                    "panics": 0,
                    "diag": {},
                    "subsystems": {
                        "bayer_scene": self.bayer_scene,
                        "usbip_socket": str(usbip_sock_path),
                    },
                    "error": None,
                    "main": str(self.main_path),
                    "card_mode": self.card_mode,
                    "card_path": str(self.card_path),
                    "profile": self.profile,
                    "lang": self.lang,
                    "session_num": self.session_num,
                    "known_firmwares": list_known_firmwares(),
                })

            self.worker_thread = threading.Thread(
                target=self._run_worker,
                args=(
                    run_dir,
                    shm_path,
                    bayer_shm_path,
                    toplcd_shm_path,
                    usbip_sock_path,
                    audio_wav_path,
                    hub,
                    reuse_card,
                ),
                daemon=False,
            )
            self.worker_thread.start()

    def _stop_session_locked(self) -> None:
        self.session_stop.set()
        if self.hub:
            self.hub.stop()
        if self.worker_thread and self.worker_thread.is_alive():
            self.worker_thread.join(timeout=4)
            if self.worker_thread.is_alive():
                # Force-terminate QEMU if worker is blocked in a synchronous QMP/RSP read
                g = self.guest
                if g is not None and g.proc is not None and g.proc.poll() is None:
                    try:
                        g.proc.terminate()
                    except Exception:
                        pass
                self.worker_thread.join(timeout=5)
                if self.worker_thread.is_alive() and g is not None and g.proc is not None and g.proc.poll() is None:
                    try:
                        g.proc.kill()
                    except Exception:
                        pass
                    self.worker_thread.join(timeout=3)
        if self.bayer_feed is not None:
            try:
                self.bayer_feed.close()
            except Exception:
                pass
            self.bayer_feed = None
        if self.sock_tmpdir is not None:
            try:
                self.sock_tmpdir.cleanup()
            except Exception:
                pass
            self.sock_tmpdir = None

    def stop_session(self) -> None:
        with self._lifecycle_lock:
            self._stop_session_locked()

    def shutdown(self) -> None:
        self.global_stop.set()
        self.stop_session()

    def enqueue(self, cmd: dict[str, Any]) -> None:
        self.commands.put_nowait(cmd)

    def _run_worker(
        self,
        run_dir: Path,
        shm_path: Path,
        bayer_shm_path: Path,
        toplcd_shm_path: Path,
        usbip_sock_path: Path,
        audio_wav_path: Path,
        hub: LiveFrameHub,
        reuse_card: bool,
    ) -> None:
        service_z9_mcu.save = _fast_pgi_save
        try:
            card = self._prepare_card(reuse=reuse_card)
            guest = Z8LabGuest(
                firmware=self.main_path,
                binary=self.qemu_bin,
                raw=self.raw_path,
                out=run_dir,
                card=card,
                scanout_live=shm_path,
                bayer_live=bayer_shm_path,
                toplcd_live=toplcd_shm_path,
                usbip_socket=usbip_sock_path,
                audio_wav=audio_wav_path,
                profile=self.profile,
                icount_sleep=self.icount_sleep,
            )
            guest.cancel_event = self.session_stop
            self.guest = guest

            def progress(msg: str) -> None:
                with self.lock:
                    self.status["phase"] = msg
                self.log_event("boot", msg)

            t_start = time.monotonic()
            with guest as g:
                # macOS AF_UNIX default SO_SNDBUF is 8 KiB, and probe.QMP uses unbuffered
                # RawIOBase.write() (single send(), NOT sendall!), which silently truncates
                # 19.3 KiB serial5-pcm16-input JSON commands. Fix via 256 KiB buffers + sendall().
                if g.qmp and g.qmp.sock:
                    g.qmp.sock.settimeout(30.0)
                    try:
                        g.qmp.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
                        g.qmp.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
                    except OSError:
                        pass
                    _qmp = g.qmp
                    def _safe_qmp_command(name, **args):
                        payload = json.dumps({"execute": name, "arguments": args}).encode() + b"\n"
                        _qmp.sock.sendall(payload)
                        while True:
                            line = _qmp.fp.readline()
                            if not line:
                                raise EOFError("QMP disconnected")
                            item = json.loads(line)
                            if "event" in item:
                                _qmp.events.append(item)
                            elif "error" in item:
                                raise RuntimeError(item["error"])
                            elif "return" in item:
                                return item["return"]
                    _qmp.command = _safe_qmp_command
                if "serial5-audio-sample-input" in g.supported_props:
                    try:
                        g.qmp.command("qom-set", path="/machine", property="serial5-audio-sample-input", value="0:0:0:0:0")
                    except Exception:
                        pass
                bindings = boot_z8_any_firmware(g, progress)

                # Apply initial UI language immediately after boot handshake
                if self.lang in LANG_VALUES:
                    val = LANG_VALUES[self.lang]
                    g.qt_command(f"write 0xa02f2ab70 0x4 {val:#010x}")
                    self.log_event("lang", f"已设置初始界面语言: {self.lang}")

                class LabMcuPeer(service_z9_mcu.Peer):
                    def queue_reply(self, wire):
                        if ccomp_command_peer.queue_reply(self, wire):
                            return
                        super().queue_reply(wire)

                peer = LabMcuPeer(
                    g,
                    bindings=bindings,
                    limit_frames=1024,
                    config_reply=True,
                    all_mode_replies=True,
                )
                # Lift frame limit for long interactive sessions
                peer.record["limit_frames"] = 1_000_000
                # Supply RTC status (family 7) so EXIF / DCIM timestamps are valid
                try:
                    rtc_body = rtc_mcu_input.diagnostic_status()
                    peer.pending.append((7, rtc_body, mcu_frames(rtc_body, family=7)[0]))
                    peer.start_rx()
                except Exception as exc:
                    self.log_event("warn", f"RTC 初始注入跳过: {exc}")
                clock = make_boundary_peer(g)
                spi8 = FastSpiWritePeer(g, channel=8, wire_bits=8)
                spi9 = FastSpiWritePeer(g, channel=9, wire_bits=(9, 16))
                mic = VirtualMicFeeder(enabled=(self.profile == "full" and "serial5-pcm16-input" in guest.supported_props))
                if mic.enabled:
                    self.log_event("audio", "虚拟麦克风已就绪 (48 kHz 立体声 PCM → serial5-pcm16-input)")
                elif guest.is_qemu_11 and self.profile == "full":
                    self.log_event("boot", f"统一版 QEMU {self.qemu_version} 全外设已就绪 (Dynamic Bayer + IMU + Z-Lens + DWC3 USB/IP + Eye EVF + 48kHz Audio WAV)")

                with self.lock:
                    self.status["booted"] = True
                    self.status["phase"] = "引导完成，等待 LCD 实时取景输出..."

                half_held = True
                movie_mode = False
                card_present = True
                explicit_stop = False
                pending_actions: list[tuple[float, dict[str, Any]]] = []
                next_diag_at = 0.0
                next_fallback_shot_at = 0.0
                t_boot_done = time.monotonic()
                v_at_boot = 0.0

                def state(name: str) -> dict[str, Any]:
                    return json.loads(g.qmp.command("qom-get", path="/machine", property=name))

                def opt_state(name: str) -> dict[str, Any] | None:
                    try:
                        return state(name)
                    except Exception:
                        return None

                def set_capture_gpio(half_lvl: bool, full_lvl: bool) -> None:
                    if self.profile != "full":
                        return
                    try:
                        g.qmp.command(
                            "qom-set",
                            path="/machine",
                            property="capture-gpio-input",
                            value=str(int(bool(half_lvl)) | (int(bool(full_lvl)) << 1)),
                        )
                    except Exception:
                        pass

                def build_exposure_mode_body(held: bool, delta: int) -> bytes:
                    body = bytearray(build_key_body(movie_mode=movie_mode))
                    body[0x0E] = int(held)
                    body[0x0B] = delta & 0xFF
                    return bytes(body)

                g.qmp.command("cont")
                self.log_event("run", f"进入交互循环 (firmware={self.main_path.name})")

                while not self.session_stop.is_set() and not self.global_stop.is_set():
                    z8u, z9u, panics = g.poll_stderr()
                    if not g.qmp.command("query-status")["running"]:
                        handled = peer.handle()
                        # Prevent unbounded memory growth in long sessions
                        if len(peer.record["tx"]) > 200:
                            del peer.record["tx"][:100]
                        if len(peer.record["rx"]) > 200:
                            del peer.record["rx"][:100]
                        if len(peer.record["events"]) > 400:
                            del peer.record["events"][:200]
                        if not handled and not explicit_stop:
                            # Guest halted (e.g. standby power-down or fault)
                            with self.lock:
                                self.status["phase"] = "虚拟机已暂停/停机（可查看日志或冷重启）"
                            self.log_event("warn", "Guest stopped outside MCU boundary")
                            break
                        explicit_stop = False
                        g.qmp.command("cont")
                        continue

                    clock.tick()
                    vns_now = state("runtime-clock-state")["virtual_ns"]
                    virtual_s = vns_now / 1e9
                    mic.tick(g, virtual_ns=vns_now)
                    now = time.monotonic()

                    # Periodic diagnostics & status refresh (does NOT call screendump!)
                    if now >= next_diag_at:
                        if v_at_boot == 0.0:
                            v_at_boot = virtual_s
                            t_boot_done = now
                        dt_w = max(0.001, now - t_boot_done)
                        speed_ratio = max(0.0, (virtual_s - v_at_boot) / dt_w)
                        lcd_st = state("engine1548-scanout-state")
                        raw_st = state("raw-pipeline-state")

                        # Brief pause only to read consistent RAM diag snapshot (~1ms)
                        g.qmp.command("stop")
                        peer.handle()
                        diag = read_firmware_diagnostics(g)

                        # Fallback screendump only if scanout-live hasn't produced frames yet
                        if hub.seq == 0 and lcd_st.get("frames", 0) > 0 and now >= next_fallback_shot_at:
                            ppm = run_dir / "fallback.ppm"
                            g.qmp.command("screendump", filename=str(ppm))
                            with Image.open(ppm) as im:
                                hub.publish_image(im, {"zero_stop": False})
                            next_fallback_shot_at = now + 0.5
                        g.qmp.command("cont")

                        lv_ready = bool(lcd_st.get("active") and lcd_st.get("frames", 0) >= 2)
                        page_name = (diag.get("menu") or {}).get("page_name", "")
                        phase_str = (
                            f"运行中 · {page_name}" if lv_ready and page_name else ("运行中 · LCD 已就绪" if lv_ready else "等待首帧显示...")
                        )
                        subsystems = {
                            "bayer_scene": self.bayer_scene,
                            "bayer": opt_state("bayer-live-state"),
                            "eye": opt_state("eye-gpio-state"),
                            "imu": opt_state("imu-state"),
                            "lens": opt_state("lens-state"),
                            "usb": opt_state("usb-state"),
                            "dsp": opt_state("dsp-boot-mailbox-state"),
                            "usbip_socket": str(usbip_sock_path),
                            "audio_wav_bytes": audio_wav_path.stat().st_size if audio_wav_path.exists() else 0,
                            "toplcd_ready": toplcd_shm_path.exists() and toplcd_shm_path.stat().st_size >= 64,
                        }
                        with self.lock:
                            self.status.update({
                                "phase": phase_str,
                                "ready": lv_ready,
                                "qemu_version": self.qemu_version,
                                "half_held": half_held,
                                "movie_mode": movie_mode,
                                "card_present": card_present,
                                "virtual_s": round(virtual_s, 2),
                                "wall_s": round(now - t_start, 1),
                                "speed_ratio": round(speed_ratio, 3),
                                "raw_frames": raw_st.get("frames", 0),
                                "lcd_frames": lcd_st.get("frames", 0),
                                "lcd_video_frames": lcd_st.get("video_frames", 0),
                                "stream_fps": hub.meta.get("stream_fps", 0.0),
                                "zero_stop": hub.meta.get("zero_stop", True),
                                "z8_unk": z8u,
                                "z9_unk": z9u,
                                "panics": panics,
                                "diag": diag,
                                "subsystems": subsystems,
                                "mic": mic.summary(),
                                "peer": {
                                    "tx": bool(peer.tx),
                                    "rx": bool(peer.rx),
                                    "rx_retiring": bool(peer.rx_retiring),
                                    "pending": len(peer.pending),
                                    "asserted_irqs": sorted(peer.asserted),
                                    "points": list(peer.points.values()),
                                    "pending_actions": len(pending_actions),
                                    "tx_total": len(peer.record["tx"]),
                                    "rx_total": len(peer.record["rx"]),
                                },
                                "stderr_tail": list(g._stderr_tail)[-40:],
                            })
                        next_diag_at = now + 1.0

                    # Process scheduled virtual-time releases & queued user commands strictly in order
                    cmd: dict[str, Any] | None = None
                    if pending_actions:
                        if virtual_s >= pending_actions[0][0]:
                            cmd = pending_actions.pop(0)[1]
                    elif not self.commands.empty():
                        cmd = self.commands.get_nowait()

                    if cmd is not None:
                        kind = cmd.get("kind")
                        if kind == "idle":
                            continue
                        g.qmp.command("stop")
                        peer.handle()
                        try:
                            if kind == "tap":
                                key = cmd.get("key")
                                raw_off = cmd.get("raw_offset")
                                hold_s = float(cmd.get("hold_s", 0.25))
                                gap_s = 0.12
                                if key in ("menu", "playback", "j", "i_btn", "rec", "up", "down", "left", "right", "ok", "fn1", "fn2", "fn3", "disp") and half_held:
                                    half_held = False
                                    peer.enqueue_external(build_key_body(movie_mode=movie_mode), 2)
                                    # Wait 1.0s vT after releasing boot half-shutter so first MENU always registers
                                    pending_actions.append((virtual_s + 1.0, {"kind": "press", "key": key, "raw_offset": raw_off}))
                                    pending_actions.append((virtual_s + 1.0 + hold_s, {"kind": "release"}))
                                    pending_actions.append((virtual_s + 1.0 + hold_s + gap_s, {"kind": "idle"}))
                                else:
                                    peer.enqueue_external(build_key_body(key=key, raw_offset=raw_off, half=half_held, movie_mode=movie_mode), 2)
                                    pending_actions.append((virtual_s + hold_s, {"kind": "release"}))
                                    pending_actions.append((virtual_s + hold_s + gap_s, {"kind": "idle"}))
                                pending_actions.sort(key=lambda x: x[0])
                                self.log_event("key", f"按键: {key or hex(raw_off)} (hold={hold_s:.2f}s vT)")

                            elif kind == "press":
                                peer.enqueue_external(build_key_body(key=cmd.get("key"), raw_offset=cmd.get("raw_offset"), half=half_held, movie_mode=movie_mode), 2)

                            elif kind == "release":
                                peer.enqueue_external(build_key_body(half=half_held, movie_mode=movie_mode), 2)

                            elif kind == "key_dial":
                                action = cmd.get("action", "dial")
                                key = cmd.get("key")
                                main_d = int(cmd.get("main_delta", 0))
                                sub_d = int(cmd.get("sub_delta", 0))
                                keep_held = bool(cmd.get("keep_held", False))
                                pulse_s = float(cmd.get("pulse_s", 0.30))
                                if half_held:
                                    half_held = False
                                    set_capture_gpio(False, False)
                                if action == "hold":
                                    peer.enqueue_external(
                                        build_key_body(key=key, movie_mode=movie_mode, main_delta=main_d, sub_delta=sub_d), 2
                                    )
                                    self.log_event("key", f"按住: {key} (main={main_d}, sub={sub_d})")
                                elif action == "dial":
                                    peer.enqueue_external(
                                        build_key_body(key=key, movie_mode=movie_mode, main_delta=main_d, sub_delta=sub_d), 2
                                    )
                                    pending_actions.append((
                                        virtual_s + pulse_s,
                                        {"kind": "key_dial_raw", "key": (key if keep_held else None)},
                                    ))
                                    pending_actions.sort(key=lambda x: x[0])
                                    self.log_event("key", f"拨轮: key={key} main={main_d:+d} sub={sub_d:+d} keep={keep_held}")
                                elif action == "release":
                                    pending_actions[:] = [pa for pa in pending_actions if pa[1].get("kind") != "key_dial_raw"]
                                    peer.enqueue_external(build_key_body(half=half_held, movie_mode=movie_mode), 2)
                                    self.log_event("key", "释放组合键")

                            elif kind == "key_dial_raw":
                                peer.enqueue_external(build_key_body(key=cmd.get("key"), movie_mode=movie_mode), 2)

                            elif kind == "half":
                                half_held = bool(cmd["down"])
                                set_capture_gpio(half_held, False)
                                peer.enqueue_external(build_key_body(half=half_held, movie_mode=movie_mode), 2)
                                self.log_event("key", f"半按快门: {'按下' if half_held else '释放'}")

                            elif kind == "shutter":
                                # Full photo shutter macro: half -> full -> full_release -> half_release (MCU + capture GPIO)
                                half_held = True
                                set_capture_gpio(True, False)
                                peer.enqueue_external(build_key_body(half=True, movie_mode=movie_mode), 2)
                                pending_actions.append((virtual_s + 0.25, {"kind": "full_raw", "down": True}))
                                pending_actions.append((virtual_s + 0.55, {"kind": "full_raw", "down": False}))
                                pending_actions.append((virtual_s + 0.85, {"kind": "half", "down": False}))
                                pending_actions.sort(key=lambda x: x[0])
                                self.log_event("key", "执行快门拍照宏 (Half → Full → Release + GPIO)")

                            elif kind == "full_raw":
                                down = bool(cmd["down"])
                                set_capture_gpio(True, down)
                                peer.enqueue_external(build_key_body(half=True, full=down, movie_mode=movie_mode), 2)

                            elif kind == "exposure_mode_step":
                                delta = int(cmd.get("delta", -1))
                                if half_held:
                                    half_held = False
                                    set_capture_gpio(False, False)
                                peer.enqueue_external(build_exposure_mode_body(True, 0), 2)
                                pending_actions.append((virtual_s + 0.45, {"kind": "exp_raw", "held": True, "delta": delta}))
                                pending_actions.append((virtual_s + 0.90, {"kind": "exp_raw", "held": True, "delta": 0}))
                                pending_actions.append((virtual_s + 1.35, {"kind": "exp_raw", "held": False, "delta": 0}))
                                pending_actions.sort(key=lambda x: x[0])
                                self.log_event("mode", f"切换曝光模式拨盘 (MODE {'-' if delta < 0 else '+'})")

                            elif kind == "exp_raw":
                                peer.enqueue_external(build_exposure_mode_body(bool(cmd["held"]), int(cmd["delta"])), 2)

                            elif kind == "mode":
                                movie_mode = cmd["mode"] == "movie"
                                peer.enqueue_external(build_key_body(half=half_held, movie_mode=movie_mode), 2)
                                self.log_event("mode", f"切换拨杆: {'视频 (Movie)' if movie_mode else '照片 (Photo)'}")

                            elif kind == "lang":
                                code = cmd["lang"]
                                if code in LANG_VALUES:
                                    val = LANG_VALUES[code]
                                    g.qt_command(f"write 0xa02f2ab70 0x4 {val:#010x}")
                                    self.lang = code
                                    self.log_event("lang", f"语言已切换为 {code} (刷新菜单后生效)")

                            elif kind == "card_present":
                                want_present = bool(cmd["present"])
                                g.qmp.command("qom-set", path="/machine", property="cfexpress-card", value=want_present)
                                card_present = want_present
                                self.log_event("card", f"CFexpress 卡热插拔: {'已插入' if want_present else '已拔出'}")

                            elif kind == "eye":
                                evf_near = bool(cmd.get("evf", False))
                                lvl = "0" if evf_near else "1"  # active-low GPIO44: 0=EVF, 1=LCD
                                g.qmp.command("qom-set", path="/machine", property="eye-gpio-input", value=lvl)
                                self.log_event("periph", f"眼控传感器切换: {'贴眼 EVF (GPIO44=0)' if evf_near else '远离背屏 LCD (GPIO44=1)'}")

                            elif kind == "imu":
                                if cmd.get("mg"):
                                    g.qmp.command("qom-set", path="/machine", property="imu-mg", value=str(cmd["mg"]))
                                if cmd.get("dps"):
                                    g.qmp.command("qom-set", path="/machine", property="imu-dps", value=str(cmd["dps"]))
                                self.log_event("periph", f"机身 IMU 更新: mg={cmd.get('mg', '-')} dps={cmd.get('dps', '-')}")

                            elif kind == "lens":
                                if "mounted" in cmd:
                                    g.qmp.command("qom-set", path="/machine", property="lens-mounted", value=bool(cmd["mounted"]))
                                if "focal_mm" in cmd:
                                    g.qmp.command("qom-set", path="/machine", property="lens-focal-mm", value=str(int(cmd["focal_mm"])))
                                self.log_event("periph", f"虚拟 Z 镜头更新: mounted={cmd.get('mounted', '-')} focal={cmd.get('focal_mm', '-')}mm")

                            elif kind == "usb":
                                cable = bool(cmd.get("cable", False))
                                g.qmp.command("qom-set", path="/machine", property="usb-cable", value=cable)
                                self.log_event("periph", f"USB-C 数据线 (DWC3/USBIP): {'已插入' if cable else '已拔出'}")

                            elif kind == "bayer_default":
                                g.qmp.command("qom-set", path="/machine", property="bayer-live-file", value=str(self.raw_path))
                                self.bayer_scene = "default"
                                self.log_event("bayer", f"传感器图源已恢复原生彩条 ({self.raw_path.name})")

                            elif kind == "standby_ev":
                                # Authentic standby/wake event injection via native 0x40D60E94 (ev=7/8/15)
                                ev = int(cmd["ev"])
                                import z8_native_call
                                if g.data.get("firmware_sha256") != z8_native_call.MAIN_SHA:
                                    self.log_event("warn", f"改版固件不支持直接 native_call 注入 ev={ev}（请使用半按快门或机身按键）")
                                else:
                                    z8_native_call.invoke(g, 0x40D60E94, [ev, 0], cpu=0, stack_top=0xA116F7000, isolated=True, timeout=15.0)
                                    self.log_event("power", f"已注入系统电源事件 ev={ev} (7=息屏 8=取消 15=唤醒)")
                        except Exception as cmd_exc:
                            self.log_event("error", f"命令 {kind} 执行失败: {type(cmd_exc).__name__}: {cmd_exc}")
                        finally:
                            g.qmp.command("cont")

                    channels = state("serial-state")
                    # Drain SPI ch8/ch9 bursts tightly BEFORE sleeping or handling slow paths
                    # so TFTEVFSR (tid 13) completes multi-word LCD SPI transactions within < 1 VSYNC.
                    spi_worked = False
                    if spi8.clock_if_ready(channels[8]):
                        spi_worked = True
                    if spi9.clock_if_ready(channels[9]):
                        spi_worked = True
                    if spi_worked:
                        idle_polls = 0
                        for _ in range(48):
                            channels = state("serial-state")
                            step_ok = False
                            if spi8.clock_if_ready(channels[8]):
                                step_ok = True
                            if spi9.clock_if_ready(channels[9]):
                                step_ok = True
                            if step_ok:
                                idle_polls = 0
                            else:
                                idle_polls += 1
                                if idle_polls >= 4:
                                    break
                                time.sleep(0.0003)
                    if peer.clock_if_ready(channels):
                        explicit_stop = True
                        continue
                    if not spi_worked:
                        time.sleep(0.001 if mic.rx_enabled else 0.002)

                g.qmp.command("stop")
                peer.close()
                with self.lock:
                    self.status["phase"] = "已停止"
                    self.status["ready"] = False
                self.log_event("run", "QEMU 会话已安全停止")
        except InterruptedError:
            with self.lock:
                self.status["phase"] = "已停止"
        except Exception as exc:
            traceback.print_exc()
            with self.lock:
                self.status["phase"] = f"出错: {type(exc).__name__}: {exc}"
                self.status["error"] = repr(exc)
            self.log_event("error", f"{type(exc).__name__}: {exc}")
        finally:
            self.guest = None


def make_handler(ctrl: InteractiveController):
    web_dir = LAB_ROOT / "web"

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, *args):
            pass

        def _send_bytes(self, code: int, ctype: str, body: bytes, extra_headers: dict[str, str] | None = None) -> None:
            self.close_connection = True
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_HEAD(self):
            self.close_connection = True
            self.send_response(200)
            self.send_header("Connection", "close")
            self.end_headers()

        def _send_json(self, code: int, obj: Any) -> None:
            self._send_bytes(code, "application/json; charset=utf-8", json.dumps(obj, ensure_ascii=False).encode("utf-8"))

        def _read_json_body(self) -> dict[str, Any]:
            n = int(self.headers.get("Content-Length") or "0")
            if n <= 0:
                return {}
            if n > 8 * 1024 * 1024:
                raise ValueError("Request body too large")
            raw = self.rfile.read(n)
            return json.loads(raw.decode("utf-8"))

        def do_GET(self):
            parsed = urlparse(self.path)
            route = parsed.path

            if route == "/" or route == "/index.html":
                self._send_bytes(200, "text/html; charset=utf-8", (web_dir / "index.html").read_bytes())
                return
            if route == "/style.css":
                self._send_bytes(200, "text/css; charset=utf-8", (web_dir / "style.css").read_bytes())
                return
            if route == "/app.js":
                self._send_bytes(200, "text/javascript; charset=utf-8", (web_dir / "app.js").read_bytes())
                return

            if route == "/api/status":
                with ctrl.lock:
                    payload = dict(ctrl.status)
                    payload["events"] = list(ctrl.events)[-30:]
                    if ctrl.hub:
                        payload["hub"] = dict(ctrl.hub.meta)
                self._send_json(200, payload)
                return

            if route == "/api/frame.jpg":
                jpg = ctrl.hub.jpeg if ctrl.hub else b""
                self._send_bytes(200, "image/jpeg", jpg)
                return

            if route == "/api/screenshot.png":
                png = ctrl.hub.get_png() if ctrl.hub else b""
                if not png:
                    self._send_json(404, {"error": "尚无画面"})
                    return
                fname = time.strftime("z8-screen-%Y%m%d-%H%M%S.png")
                self._send_bytes(
                    200,
                    "image/png",
                    png,
                    {"Content-Disposition": f'attachment; filename="{fname}"'},
                )
                return

            if route == "/stream":
                self.close_connection = True
                self.connection.settimeout(10)
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self.send_header("Connection", "close")
                self.end_headers()
                last_hub_id = None
                last_seq = 0
                try:
                    while not ctrl.global_stop.is_set():
                        hub = ctrl.hub
                        if hub is None:
                            time.sleep(0.1)
                            continue
                        if id(hub) != last_hub_id:
                            last_hub_id = id(hub)
                            last_seq = 0
                        with hub.cond:
                            if not hub.jpeg or hub.seq == last_seq:
                                hub.cond.wait(timeout=0.3)
                            jpg = hub.jpeg
                            cur_seq = hub.seq
                        if not jpg or cur_seq == last_seq:
                            continue
                        last_seq = cur_seq
                        hdr = (
                            b"--frame\r\n"
                            b"Content-Type: image/jpeg\r\n"
                            + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
                        )
                        self.wfile.write(hdr)
                        self.wfile.write(jpg)
                        self.wfile.write(b"\r\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
                    pass
                return

            if route == "/api/audio.wav":
                wav_p = ctrl.audio_wav_path
                if not wav_p or not wav_p.exists() or wav_p.stat().st_size < 44:
                    self._send_json(404, {"error": "暂无音频输出（播放视频或触发机身音效后生成）"})
                    return
                data = wav_p.read_bytes()
                fname = time.strftime("z8-audio-%Y%m%d-%H%M%S.wav")
                self._send_bytes(200, "audio/wav", data, {"Content-Disposition": f'attachment; filename="{fname}"'})
                return

            if route == "/api/toplcd.png":
                tl_p = ctrl.toplcd_shm_path
                if not tl_p or not tl_p.exists() or tl_p.stat().st_size < 64 + 144 * 168 * 4:
                    self._send_json(404, {"error": "肩屏尚无内容（需启用原生 STM32 EX MCU）"})
                    return
                raw_tl = tl_p.read_bytes()
                magic, ver, seq, w, h, stride, *_ = struct.unpack("<IIIIIIIIQQQQ", raw_tl[:64])
                if magic != SCANOUT_LIVE_MAGIC or not w or not h:
                    self._send_json(404, {"error": "肩屏缓冲未就绪"})
                    return
                im = Image.frombuffer("RGB", (w, h), raw_tl[64 : 64 + stride * h], "raw", "BGRX", stride, 1)
                buf = io.BytesIO()
                im.save(buf, format="PNG")
                self._send_bytes(200, "image/png", buf.getvalue())
                return

            if route == "/api/card/files":
                try:
                    files = exfat_card.catalog(ctrl.card_path) if ctrl.card_path.exists() else []
                    self._send_json(200, {"card": str(ctrl.card_path), "files": files})
                except Exception as exc:
                    self._send_json(500, {"error": str(exc)})
                return

            if route == "/api/card/download":
                qs = parse_qs(parsed.query)
                rel = unquote((qs.get("path") or [""])[0])
                if not rel:
                    self._send_json(400, {"error": "missing path"})
                    return
                try:
                    data = exfat_card.extract_file(ctrl.card_path, rel)
                    ctype = mimetypes.guess_type(rel)[0] or "application/octet-stream"
                    fname = Path(rel).name
                    self._send_bytes(
                        200,
                        ctype,
                        data,
                        {"Content-Disposition": f'attachment; filename="{fname}"'},
                    )
                except Exception as exc:
                    self._send_json(404, {"error": str(exc)})
                return

            self._send_json(404, {"error": "not found"})

        def do_POST(self):
            parsed = urlparse(self.path)
            route = parsed.path

            try:
                if route == "/api/key":
                    body = self._read_json_body()
                    key = body.get("key")
                    raw_off = body.get("raw_offset")
                    if raw_off is None and key not in BUTTON_OFFSETS:
                        self._send_json(400, {"error": f"unknown key: {key}"})
                        return
                    ctrl.enqueue({"kind": "tap", "key": key, "raw_offset": raw_off, "hold_s": float(body.get("hold_s", 0.25))})
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/key-dial":
                    body = self._read_json_body()
                    key = body.get("key")
                    if key is not None and key not in BUTTON_OFFSETS:
                        self._send_json(400, {"error": f"unknown key: {key}"})
                        return
                    action = body.get("action", "dial")
                    if action not in ("hold", "dial", "release"):
                        self._send_json(400, {"error": f"invalid action: {action}"})
                        return
                    ctrl.enqueue({
                        "kind": "key_dial",
                        "action": action,
                        "key": key,
                        "main_delta": int(body.get("main_delta", 0)),
                        "sub_delta": int(body.get("sub_delta", 0)),
                        "keep_held": bool(body.get("keep_held", False)),
                        "pulse_s": float(body.get("pulse_s", 0.30)),
                    })
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/half":
                    body = self._read_json_body()
                    ctrl.enqueue({"kind": "half", "down": bool(body.get("down", True))})
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/shutter":
                    ctrl.enqueue({"kind": "shutter"})
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/exposure-mode":
                    body = self._read_json_body()
                    delta = -1 if int(body.get("delta", -1)) < 0 else 1
                    ctrl.enqueue({"kind": "exposure_mode_step", "delta": delta})
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/mode":
                    body = self._read_json_body()
                    mode = body.get("mode")
                    if mode not in ("photo", "movie"):
                        self._send_json(400, {"error": "mode must be photo or movie"})
                        return
                    ctrl.enqueue({"kind": "mode", "mode": mode})
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/lang":
                    body = self._read_json_body()
                    lang = body.get("lang")
                    if lang not in LANG_VALUES:
                        self._send_json(400, {"error": f"unsupported lang: {lang}"})
                        return
                    ctrl.enqueue({"kind": "lang", "lang": lang})
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/card/hotplug":
                    body = self._read_json_body()
                    ctrl.enqueue({"kind": "card_present", "present": bool(body.get("present", True))})
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/eye":
                    body = self._read_json_body()
                    ctrl.enqueue({"kind": "eye", "evf": bool(body.get("evf", False))})
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/imu":
                    body = self._read_json_body()
                    ctrl.enqueue({"kind": "imu", "mg": body.get("mg"), "dps": body.get("dps")})
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/lens":
                    body = self._read_json_body()
                    cmd_l: dict[str, Any] = {"kind": "lens"}
                    if "mounted" in body:
                        cmd_l["mounted"] = bool(body["mounted"])
                    if "focal_mm" in body:
                        cmd_l["focal_mm"] = max(10, min(1000, int(body["focal_mm"])))
                    ctrl.enqueue(cmd_l)
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/usb":
                    body = self._read_json_body()
                    ctrl.enqueue({"kind": "usb", "cable": bool(body.get("cable", False))})
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/bayer/scene":
                    body = self._read_json_body()
                    scene = str(body.get("scene", "colorchecker"))
                    if scene == "default":
                        ctrl.enqueue({"kind": "bayer_default"})
                        self._send_json(200, {"ok": True, "scene": "default"})
                        return
                    if scene not in bayer_feed.SCENES:
                        self._send_json(400, {"error": f"unknown scene: {scene}"})
                        return
                    if ctrl.bayer_feed is None:
                        self._send_json(503, {"error": "Dynamic Bayer shm 未启动"})
                        return
                    w = int(body.get("width", 320))
                    h = int(body.get("height", 214))
                    fid = ctrl.bayer_feed.publish_scene(scene, w, h)
                    ctrl.bayer_scene = scene
                    ctrl.log_event("bayer", f"动态传感器图源已切换为场景 {scene} ({w}×{h} RGGB, frame #{fid})")
                    self._send_json(200, {"ok": True, "scene": scene, "frame_id": fid})
                    return

                if route == "/api/bayer/upload":
                    if ctrl.bayer_feed is None:
                        self._send_json(503, {"error": "Dynamic Bayer shm 未启动"})
                        return
                    qs = parse_qs(parsed.query)
                    raw_name = unquote((qs.get("name") or ["photo.png"])[0])
                    n = int(self.headers.get("Content-Length") or "0")
                    if n <= 0 or n > 24 * 1024 * 1024:
                        self._send_json(400, {"error": "invalid image size"})
                        return
                    data = self.rfile.read(n)
                    with Image.open(io.BytesIO(data)) as im:
                        samples, w, h = bayer_feed.rgb_image_to_rggb_u16(im, 320, 214)
                    fid = ctrl.bayer_feed.publish_rggb(samples, w, h)
                    ctrl.bayer_scene = f"upload:{Path(raw_name).name}"
                    ctrl.log_event("bayer", f"已将真实图片直灌传感器: {Path(raw_name).name} → {w}×{h} 12-bit RGGB (frame #{fid})")
                    self._send_json(200, {"ok": True, "scene": ctrl.bayer_scene, "width": w, "height": h, "frame_id": fid})
                    return

                if route == "/api/power/event":
                    body = self._read_json_body()
                    ev = int(body.get("ev", 7))
                    if ev not in (7, 8, 15):
                        self._send_json(400, {"error": "ev must be 7 (standby), 8 (cancel), or 15 (wake)"})
                        return
                    ctrl.enqueue({"kind": "standby_ev", "ev": ev})
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/reboot":
                    body = self._read_json_body()
                    if body.get("main"):
                        cand = Path(body["main"]).expanduser().resolve()
                        if not cand.is_file():
                            self._send_json(400, {"error": f"固件文件不存在: {cand}"})
                            return
                        ctrl.main_path = cand
                    if body.get("card_mode"):
                        if body["card_mode"] not in ("nofenestra", "fenestra", "blank", "safeflag", "none"):
                            self._send_json(400, {"error": "invalid card_mode"})
                            return
                        ctrl.card_mode = body["card_mode"]
                    if body.get("lang") in LANG_VALUES:
                        ctrl.lang = body["lang"]
                    reuse = bool(body.get("reuse_card", False))
                    threading.Thread(target=ctrl.start_session, kwargs={"reuse_card": reuse}, daemon=True).start()
                    self._send_json(200, {"ok": True, "reuse_card": reuse})
                    return

                if route == "/api/card/upload-lut":
                    # Upload a custom .cube LUT file into FENESTRA/LUTS/Custom/<name>
                    qs = parse_qs(parsed.query)
                    raw_name = unquote((qs.get("name") or ["Custom.cube"])[0])
                    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(raw_name).name)
                    if not safe_name.lower().endswith(".cube"):
                        safe_name += ".cube"
                    n = int(self.headers.get("Content-Length") or "0")
                    if n <= 0 or n > 16 * 1024 * 1024:
                        self._send_json(400, {"error": "invalid upload size"})
                        return
                    data = self.rfile.read(n)
                    ctrl.extra_card_files[f"LUTS/Custom/{safe_name}"] = data
                    ctrl.log_event("card", f"已暂存自定义 LUT: FENESTRA/LUTS/Custom/{safe_name} ({len(data)} B)，点击“冷重启”生效")
                    self._send_json(200, {"ok": True, "path": f"FENESTRA/LUTS/Custom/{safe_name}", "bytes": len(data)})
                    return

                if route == "/api/stop":
                    threading.Thread(target=ctrl.stop_session, daemon=True).start()
                    self._send_json(200, {"ok": True})
                    return

                self._send_json(404, {"error": "not found"})
            except queue.Full:
                self._send_json(429, {"error": "命令队列已满，请稍候"})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})

    return Handler


def main() -> None:
    defaults = detect_default_paths()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--main", type=Path, default=defaults["main"], help="Path to Z8 MAIN firmware (stock or patched)")
    ap.add_argument("--qemu", type=Path, default=defaults["qemu"], help="Path to qemu-system-aarch64")
    ap.add_argument("--raw", type=Path, default=defaults["raw"], help="Path to synthetic NZ9RAW1 input.raw")
    ap.add_argument("--output", type=Path, default=LAB_ROOT / "runs" / time.strftime("lab-%Y%m%d-%H%M%S"))
    ap.add_argument("--card", type=Path, help="Optional explicit virtual exFAT card .raw path")
    ap.add_argument(
        "--card-mode",
        choices=("nofenestra", "fenestra", "blank", "safeflag", "none"),
        default="nofenestra",
        help="Virtual card seeding mode",
    )
    ap.add_argument("--reuse-card", action="store_true", help="Reuse --card without reformatting")
    ap.add_argument("--grain", type=Path, default=defaults["grain"], help="Path to ZF_GRAIN.BIN")
    ap.add_argument("--fenestra-dir", type=Path, default=defaults["fenestra_dir"], help="Host dir for fenestra mode")
    ap.add_argument("--lut-dir", type=Path, help="Optional host folder of .cube LUT files to seed into FENESTRA/LUTS/")
    ap.add_argument("--profile", choices=("full", "minimal"), default="full")
    ap.add_argument("--lang", choices=tuple(LANG_VALUES.keys()), default="zh-CN")
    ap.add_argument("--no-icount-sleep", dest="icount_sleep", action="store_false", default=True, help="Disable icount sleep=on (may cause menu key stalls)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8788)
    args = ap.parse_args()

    if not args.qemu or not args.qemu.is_file():
        ap.error("QEMU binary not found; run build_qemu.py first.")
    if not args.main or not args.main.is_file():
        ap.error("Firmware MAIN file not found; pass --main /path/to/main.main")
    if not args.raw or not args.raw.is_file():
        ap.error("Synthetic RAW file not found; pass --raw /path/to/input.raw")

    ctrl = InteractiveController(args)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(ctrl))
    server.daemon_threads = True

    ctrl.start_session(reuse_card=args.reuse_card)
    url = f"http://{args.host}:{server.server_port}/"
    print(f"\n==========================================", flush=True)
    print(f"  Nikon Z8 实时交互测试台已启动", flush=True)
    print(f"  浏览器访问: {url}", flush=True)
    print(f"  当前固件:   {args.main}", flush=True)
    print(f"  虚拟卡模式: {args.card_mode}", flush=True)
    print(f"==========================================\n", flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\n正在关闭 QEMU 与测试台...", flush=True)
    finally:
        ctrl.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
