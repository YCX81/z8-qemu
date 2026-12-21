#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Dynamic real-time RGGB Bayer feeder for Nikon Z8 QEMU 11.1.1 (-machine bayer-live=).

Converts any PNG / JPEG / BMP / WebP image, directory slideshow, or built-in
calibrated scene (colorchecker, portrait, bird_sky, resolution_chart, gradient)
into linear 12-bit/14-bit RGGB Bayer samples and publishes them lock-free into
QEMU's mmap'd seqlock buffer (magic "NZ8B") or writes a standard NZ9RAW1 file.

CLI examples:
  python3 bayer_feed.py --shm /tmp/z8-bayer.shm --image photo.jpg --width 640 --height 428
  python3 bayer_feed.py --shm /tmp/z8-bayer.shm --scene colorchecker
  python3 bayer_feed.py --shm /tmp/z8-bayer.shm --dir ./frames/ --fps 5 --loop
  python3 bayer_feed.py --out-raw /tmp/scene.raw --image photo.jpg
"""
from __future__ import annotations

import argparse
import io
import math
import mmap
import os
from pathlib import Path
import struct
import time
from typing import Iterable

from PIL import Image, ImageDraw

NZ8B_MAGIC = 0x42385A4E  # "NZ8B"
NZ8B_VERSION = 1
NZ8B_HDR_SIZE = 64
NZ8B_MAX_BYTES = 16 * 1024 * 1024
SCENES: tuple[str, ...] = ("colorchecker", "portrait", "night_hdf", "bird_sky", "gradient")
NZ8B_HDR_FMT = "<IIIIIIIIQQQQ"  # 8*4 + 4*8 = 64 bytes

# Precompute exact inverse sRGB LUT (0..255 -> linear 0.0..1.0)
_SRGB_TO_LIN = [
    (i / 255.0) / 12.92 if (i / 255.0) <= 0.04045 else (((i / 255.0) + 0.055) / 1.055) ** 2.4
    for i in range(256)
]


def rgb_image_to_rggb_u16(
    img: Image.Image,
    width: int = 640,
    height: int = 428,
    black: int = 0,
    white: int = 4095,
) -> tuple[bytes, int, int]:
    """Convert a PIL Image to packed little-endian uint16 linear RGGB Bayer."""
    w = max(2, int(width) & ~1)
    h = max(2, int(height) & ~1)
    rgb = img.convert("RGB")
    if rgb.size != (w, h):
        # Preserve aspect ratio via center crop to match sensor aspect (3:2)
        sw, sh = rgb.size
        target_ratio = w / h
        src_ratio = sw / sh
        if src_ratio > target_ratio:
            nw = int(round(sh * target_ratio))
            left = (sw - nw) // 2
            rgb = rgb.crop((left, 0, left + nw, sh))
        elif src_ratio < target_ratio:
            nh = int(round(sw / target_ratio))
            top = (sh - nh) // 2
            rgb = rgb.crop((0, top, sw, top + nh))
        rgb = rgb.resize((w, h), Image.Resampling.LANCZOS)

    raw_rgb = rgb.tobytes()
    span = float(white - black)
    lut = [max(0, min(65535, int(round(black + v * span)))) for v in _SRGB_TO_LIN]

    out = bytearray(w * h * 2)
    pack_into = struct.pack_into
    # RGGB layout:
    #   even y: even x -> R (ch 0), odd x -> G (ch 1)
    #   odd  y: even x -> G (ch 1), odd x -> B (ch 2)
    for y in range(h):
        row_rgb = y * w * 3
        row_out = y * w * 2
        if (y & 1) == 0:
            c0, c1 = 0, 1
        else:
            c0, c1 = 1, 2
        for x in range(0, w, 2):
            p0 = row_rgb + x * 3
            s0 = lut[raw_rgb[p0 + c0]]
            s1 = lut[raw_rgb[p0 + 3 + c1]]
            pack_into("<HH", out, row_out + x * 2, s0, s1)
    return bytes(out), w, h


def generate_scene_image(scene: str, width: int = 640, height: int = 428) -> Image.Image:
    """Generate deterministic calibrated test scenes for ISP, metering, and live-view verification."""
    w = max(2, int(width) & ~1)
    h = max(2, int(height) & ~1)
    img = Image.new("RGB", (w, h), (28, 32, 38))
    d = ImageDraw.Draw(img)

    if scene == "colorchecker":
        # Classic 6x4 Macbeth-inspired patches + bottom gray ramp for 3D LUT verification
        patches = [
            (115, 82, 68), (194, 150, 130), (98, 122, 157), (87, 108, 67), (133, 128, 177), (103, 189, 170),
            (214, 126, 44), (80, 91, 166), (193, 90, 99), (94, 60, 108), (157, 188, 64), (224, 163, 46),
            (56, 61, 150), (70, 148, 73), (175, 54, 60), (231, 199, 31), (187, 86, 149), (8, 133, 161),
            (243, 243, 242), (200, 200, 200), (160, 160, 160), (122, 122, 121), (85, 85, 85), (52, 52, 52),
        ]
        margin_x, margin_y = w // 12, h // 10
        cell_w = (w - 2 * margin_x) // 6
        cell_h = (h - 2 * margin_y) // 4
        gap = max(4, cell_w // 14)
        for idx, col in enumerate(patches):
            r, c = divmod(idx, 6)
            x0 = margin_x + c * cell_w + gap
            y0 = margin_y + r * cell_h + gap
            d.rectangle([x0, y0, x0 + cell_w - gap * 2, y0 + cell_h - gap * 2], fill=col)
    elif scene == "portrait":
        # Warm studio backdrop + two stylized face ovals & bright highlights for HDF/skin-tone tests
        for y in range(h):
            t = y / max(1, h - 1)
            bg = (int(42 + 48 * t), int(38 + 34 * t), int(56 + 26 * t))
            d.line([(0, y), (w, y)], fill=bg)
        # Bright specular key-light disks (tests HDF bloom!)
        d.ellipse([int(w * 0.78), int(h * 0.08), int(w * 0.92), int(h * 0.28)], fill=(255, 248, 225))
        d.ellipse([int(w * 0.07), int(h * 0.10), int(w * 0.16), int(h * 0.24)], fill=(255, 220, 165))
        # Subject 1 (center-left)
        d.ellipse([int(w * 0.24), int(h * 0.22), int(w * 0.48), int(h * 0.72)], fill=(216, 168, 138))
        d.ellipse([int(w * 0.30), int(h * 0.39), int(w * 0.35), int(h * 0.45)], fill=(38, 30, 26))
        d.ellipse([int(w * 0.39), int(h * 0.39), int(w * 0.44), int(h * 0.45)], fill=(38, 30, 26))
        d.arc([int(w * 0.31), int(h * 0.50), int(w * 0.42), int(h * 0.62)], 15, 165, fill=(165, 76, 74), width=4)
        # Subject 2 (center-right)
        d.ellipse([int(w * 0.54), int(h * 0.28), int(w * 0.74), int(h * 0.74)], fill=(198, 146, 118))
        d.ellipse([int(w * 0.59), int(h * 0.43), int(w * 0.63), int(h * 0.48)], fill=(34, 28, 24))
        d.ellipse([int(w * 0.66), int(h * 0.43), int(w * 0.70), int(h * 0.48)], fill=(34, 28, 24))
        d.arc([int(w * 0.60), int(h * 0.53), int(w * 0.69), int(h * 0.63)], 15, 165, fill=(150, 68, 66), width=4)
    elif scene == "night_hdf":
        # High-contrast night street lights specifically for Black Mist / HDF halation testing
        img = Image.new("RGB", (w, h), (10, 14, 24))
        d = ImageDraw.Draw(img)
        d.rectangle([0, int(h * 0.68), w, h], fill=(22, 24, 30))
        lamps = [
            (0.18, 0.25, 22, (255, 240, 190)),
            (0.45, 0.22, 28, (255, 255, 250)),
            (0.72, 0.26, 20, (255, 160, 95)),
            (0.86, 0.42, 16, (120, 220, 255)),
            (0.32, 0.52, 14, (255, 85, 90)),
        ]
        for fx, fy, rad, col in lamps:
            cx, cy = int(w * fx), int(h * fy)
            d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=col)
    elif scene == "bird_sky":
        # Sky gradient + dark silhouette bird + warm sun
        for y in range(h):
            t = y / max(1, h - 1)
            d.line([(0, y), (w, y)], fill=(int(54 + 120 * t), int(124 + 85 * t), int(218 + 25 * t)))
        d.ellipse([int(w * 0.76), int(h * 0.12), int(w * 0.90), int(h * 0.33)], fill=(255, 246, 205))
        # Stylized perched/flying bird shape
        d.polygon([
            (int(w * 0.26), int(h * 0.44)),
            (int(w * 0.44), int(h * 0.32)),
            (int(w * 0.58), int(h * 0.42)),
            (int(w * 0.68), int(h * 0.38)),
            (int(w * 0.56), int(h * 0.52)),
            (int(w * 0.40), int(h * 0.56)),
        ], fill=(44, 52, 62))
        d.ellipse([int(w * 0.56), int(h * 0.37), int(w * 0.63), int(h * 0.46)], fill=(38, 44, 54))
        d.polygon([
            (int(w * 0.63), int(h * 0.40)),
            (int(w * 0.69), int(h * 0.42)),
            (int(w * 0.63), int(h * 0.44)),
        ], fill=(228, 168, 42))
    else:
        # Smooth HSV-like horizontal color + vertical luminance gradient
        for y in range(h):
            lum = 0.15 + 0.85 * (1.0 - y / max(1, h - 1))
            for x in range(0, w, 4):
                ang = (x / max(1, w)) * 2.0 * math.pi
                r = int(255 * lum * (0.5 + 0.5 * math.cos(ang)))
                g = int(255 * lum * (0.5 + 0.5 * math.cos(ang - 2.094)))
                b = int(255 * lum * (0.5 + 0.5 * math.cos(ang + 2.094)))
                d.line([(x, y), (min(w - 1, x + 3), y)], fill=(r, g, b))
    return img


def write_nz9raw1(path: Path, samples_u16: bytes, width: int, height: int, black: int = 0, white: int = 4095) -> None:
    """Write standard 32-byte-header NZ9RAW1 file compatible with -M raw-input= & bayer-live-file."""
    hdr = b"NZ9RAW1\x00" + struct.pack("<IIIIII", width, height, 12 if white <= 4095 else 14, black, white, 0)
    assert len(hdr) == 32
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(hdr + samples_u16)


class BayerFeedShm:
    """Lock-free seqlock publisher for QEMU -machine bayer-live=<path>."""

    def __init__(self, path: Path, max_sample_bytes: int = 4 * 1024 * 1024) -> None:
        self.path = path.resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.map_size = NZ8B_HDR_SIZE + min(max_sample_bytes, NZ8B_MAX_BYTES)
        self.fd = os.open(str(self.path), os.O_RDWR | os.O_CREAT, 0o644)
        os.ftruncate(self.fd, self.map_size)
        self.mm = mmap.mmap(self.fd, self.map_size, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
        self.seq = 0
        self.frame_id = 0

    def close(self) -> None:
        if getattr(self, "mm", None) is not None:
            self.mm.close()
            self.mm = None
        if getattr(self, "fd", -1) >= 0:
            os.close(self.fd)
            self.fd = -1

    def publish_rggb(
        self,
        samples_u16: bytes,
        width: int,
        height: int,
        black: int = 0,
        white: int = 4095,
    ) -> int:
        if len(samples_u16) != width * height * 2:
            raise ValueError(f"Expected {width * height * 2} sample bytes, got {len(samples_u16)}")
        if len(samples_u16) > self.map_size - NZ8B_HDR_SIZE:
            raise ValueError(f"Frame {len(samples_u16)} B exceeds shm capacity {self.map_size - NZ8B_HDR_SIZE} B")

        odd_seq = self.seq + 1
        # Mark odd (writer in progress)
        struct.pack_into("<I", self.mm, 8, odd_seq)
        self.mm[NZ8B_HDR_SIZE : NZ8B_HDR_SIZE + len(samples_u16)] = samples_u16
        self.frame_id += 1
        even_seq = odd_seq + 1
        hdr = struct.pack(
            NZ8B_HDR_FMT,
            NZ8B_MAGIC,
            NZ8B_VERSION,
            even_seq,
            width,
            height,
            black,
            white,
            0,  # RGGB
            self.frame_id,
            time.time_ns(),
            0,
            0,
        )
        self.mm[0:NZ8B_HDR_SIZE] = hdr
        self.seq = even_seq
        return self.frame_id

    def publish_image(self, img: Image.Image, width: int = 640, height: int = 428) -> int:
        samples, w, h = rgb_image_to_rggb_u16(img, width=width, height=height)
        return self.publish_rggb(samples, w, h)

    def publish_image_bytes(self, data: bytes, width: int = 640, height: int = 428) -> int:
        img = Image.open(io.BytesIO(data))
        return self.publish_image(img, width=width, height=height)

    def publish_scene(self, scene: str, width: int = 640, height: int = 428) -> int:
        img = generate_scene_image(scene, width=width, height=height)
        return self.publish_image(img, width=width, height=height)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shm", type=Path, help="Target bayer-live shm path")
    ap.add_argument("--out-raw", type=Path, help="Optional NZ9RAW1 output file")
    ap.add_argument("--image", type=Path, help="Single input image (PNG/JPG/WebP)")
    ap.add_argument("--dir", type=Path, help="Directory of images to stream")
    ap.add_argument("--scene", choices=("colorchecker", "portrait", "night_hdf", "bird_sky", "gradient"))
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=428)
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--loop", action="store_true")
    args = ap.parse_args()

    if args.out_raw:
        img = Image.open(args.image) if args.image else generate_scene_image(args.scene or "colorchecker", args.width, args.height)
        samples, w, h = rgb_image_to_rggb_u16(img, args.width, args.height)
        write_nz9raw1(args.out_raw, samples, w, h)
        print(f"Wrote NZ9RAW1 {args.out_raw} ({w}x{h}, {len(samples) + 32} B)")
        return

    if not args.shm:
        ap.error("Specify --shm or --out-raw")

    feed = BayerFeedShm(args.shm)
    try:
        if args.dir:
            files = sorted(p for p in args.dir.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".bmp", ".webp"})
            if not files:
                raise SystemExit(f"No images found in {args.dir}")
            while True:
                for fp in files:
                    fid = feed.publish_image(Image.open(fp), args.width, args.height)
                    print(f"[bayer_feed] frame #{fid} <- {fp.name} ({args.width}x{args.height})", flush=True)
                    time.sleep(1.0 / max(0.1, args.fps))
                if not args.loop:
                    break
        elif args.image:
            fid = feed.publish_image(Image.open(args.image), args.width, args.height)
            print(f"[bayer_feed] published frame #{fid} from {args.image} -> {args.shm}")
        else:
            scene = args.scene or "colorchecker"
            fid = feed.publish_scene(scene, args.width, args.height)
            print(f"[bayer_feed] published scene '{scene}' frame #{fid} -> {args.shm}")
    finally:
        feed.close()


if __name__ == "__main__":
    main()
