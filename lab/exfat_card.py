#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure-Python MBR + exFAT virtual CFexpress card builder, seeder, and reader.

Works identically on macOS and Linux with zero external formatting binaries.
"""
from __future__ import annotations

import os
from pathlib import Path
import struct
import time
from typing import Any


def _boot_checksum(region_11_sectors: bytes | bytearray) -> int:
    assert len(region_11_sectors) == 11 * 512
    chk = 0
    for i, b in enumerate(region_11_sectors):
        if i in (106, 107, 112):
            continue
        chk = (((chk >> 1) | ((chk & 1) << 31)) + b) & 0xFFFFFFFF
    return chk


def _table_checksum(data: bytes) -> int:
    chk = 0
    for b in data:
        chk = (((chk >> 1) | ((chk & 1) << 31)) + b) & 0xFFFFFFFF
    return chk


def _build_upcase_table() -> bytes:
    """Standard compressed exFAT up-case table (ASCII + Latin/BMP uppercase)."""
    out = bytearray()
    cp = 0
    while cp <= 0xFFFF:
        # Find next codepoint that differs from its simple BMP uppercase
        if 0x61 <= cp <= 0x7A:
            up = cp - 0x20
        elif 0xE0 <= cp <= 0xF6 or 0xF8 <= cp <= 0xFE:
            up = cp - 0x20
        else:
            ch = chr(cp)
            u = ch.upper()
            up = ord(u) if len(u) == 1 and ord(u) <= 0xFFFF else cp
        if up != cp:
            out += struct.pack("<H", up)
            cp += 1
            continue
        # Count run of identity mappings
        start = cp
        while cp <= 0xFFFF:
            if 0x61 <= cp <= 0x7A or 0xE0 <= cp <= 0xF6 or 0xF8 <= cp <= 0xFE:
                break
            ch = chr(cp)
            u = ch.upper()
            if len(u) == 1 and ord(u) <= 0xFFFF and ord(u) != cp:
                break
            cp += 1
        run = cp - start
        if run >= 4:
            # 0xFFFF followed by run length (max 0xFFFF)
            rem = run
            while rem > 0:
                step = min(rem, 0xFFFF)
                if step >= 4:
                    out += struct.pack("<HH", 0xFFFF, step)
                else:
                    for k in range(step):
                        out += struct.pack("<H", start + (run - rem) + k)
                rem -= step
        else:
            for k in range(run):
                out += struct.pack("<H", start + k)
    return bytes(out)


def _exfat_name_hash(name: str) -> int:
    h = 0
    for b in name.upper().encode("utf-16le"):
        h = ((h << 15) | (h >> 1)) & 0xFFFF
        h = (h + b) & 0xFFFF
    return h


def _dos_timestamp() -> int:
    lt = time.localtime()
    yr = max(0, min(127, lt.tm_year - 1980))
    return (
        (yr << 25)
        | (lt.tm_mon << 21)
        | (lt.tm_mday << 16)
        | (lt.tm_hour << 11)
        | (lt.tm_min << 5)
        | (lt.tm_sec // 2)
    )


def _entry_set(name: str, attr: int, cluster: int, size: int, no_fat_chain: bool = True) -> bytes:
    chunks = [name[i : i + 15] for i in range(0, len(name), 15)]
    e0 = bytearray(32)
    e0[0] = 0x85
    e0[1] = 1 + len(chunks)
    struct.pack_into("<H", e0, 4, attr)
    ts = struct.pack("<I", _dos_timestamp())
    e0[8:12] = ts
    e0[12:16] = ts
    e0[16:20] = ts

    e1 = bytearray(32)
    e1[0] = 0xC0
    e1[1] = 0x03 if no_fat_chain else 0x01
    e1[3] = len(name)
    struct.pack_into("<H", e1, 4, _exfat_name_hash(name))
    struct.pack_into("<QIIQ", e1, 8, size, 0, cluster, size)

    rows = [e0, e1]
    for ch in chunks:
        r = bytearray(32)
        r[0] = 0xC1
        enc = ch.encode("utf-16le")
        r[2 : 2 + len(enc)] = enc
        rows.append(r)

    blob = bytearray(b"".join(bytes(r) for r in rows))
    chk = 0
    for idx, b in enumerate(blob):
        if idx in (2, 3):
            continue
        chk = ((chk << 15) | (chk >> 1)) & 0xFFFF
        chk = (chk + b) & 0xFFFF
    struct.pack_into("<H", blob, 2, chk)
    return bytes(blob)


def create_exfat_card(path: Path, size_bytes: int = 8 * 1024 * 1024 * 1024, label: str = "Z8LAB") -> dict[str, Any]:
    """Create a fresh sparse MBR + exFAT virtual CFexpress card image."""
    path = Path(path).resolve()
    sector_size = 512
    sec_per_cluster = 256  # 128 KiB cluster
    cluster_bytes = sector_size * sec_per_cluster
    part_offset_sec = 2048  # 1 MiB
    part_offset = part_offset_sec * sector_size
    total_sec = size_bytes // sector_size
    part_sec = total_sec - part_offset_sec
    fat_offset_sec = 24
    heap_offset_sec = 2048
    cluster_count = (part_sec - heap_offset_sec) // sec_per_cluster
    fat_length_sec = (((cluster_count + 2) * 4) + sector_size - 1) // sector_size
    # Round fat_length_sec up to a neat multiple of 8
    fat_length_sec = ((fat_length_sec + 7) // 8) * 8
    assert fat_offset_sec + fat_length_sec <= heap_offset_sec

    upcase = _build_upcase_table()
    upcase_chk = _table_checksum(upcase)
    bitmap_bytes = (cluster_count + 7) // 8
    bitmap = bytearray(bitmap_bytes)
    # Mark clusters 2 (bitmap), 3 (upcase), 4 (root dir) allocated
    bitmap[0] = 0b00000111

    # Build 11-sector boot region
    boot = bytearray(11 * sector_size)
    boot[0:3] = b"\xEB\x76\x90"
    boot[3:11] = b"EXFAT   "
    struct.pack_into("<QQ", boot, 64, part_offset_sec, part_sec)
    struct.pack_into(
        "<IIIIII",
        boot,
        80,
        fat_offset_sec,
        fat_length_sec,
        heap_offset_sec,
        cluster_count,
        4,  # root dir first cluster
        0x5A38C311,  # serial
    )
    struct.pack_into("<HHBBBB", boot, 104, 0x0100, 0x0000, 9, 8, 1, 0x80)
    boot[112] = 0xFF  # PercentInUse unknown
    boot[510:512] = b"\x55\xAA"
    for s in range(1, 9):
        boot[s * 512 + 510 : s * 512 + 512] = b"\x55\xAA"

    chk = _boot_checksum(boot)
    chk_sector = struct.pack("<I", chk) * 128
    boot_region = bytes(boot) + chk_sector

    # Build Root Directory (cluster 4)
    root = bytearray(cluster_bytes)
    pos = 0
    # 0x83 Volume Label
    lbl = label[:11]
    e_lbl = bytearray(32)
    e_lbl[0] = 0x83
    e_lbl[1] = len(lbl)
    e_lbl[2 : 2 + len(lbl) * 2] = lbl.encode("utf-16le")
    root[pos : pos + 32] = e_lbl
    pos += 32

    # 0x81 Allocation Bitmap
    e_bm = bytearray(32)
    e_bm[0] = 0x81
    struct.pack_into("<IQ", e_bm, 20, 2, bitmap_bytes)
    root[pos : pos + 32] = e_bm
    pos += 32

    # 0x82 Up-case Table
    e_up = bytearray(32)
    e_up[0] = 0x82
    struct.pack_into("<I", e_up, 4, upcase_chk)
    struct.pack_into("<IQ", e_up, 20, 3, len(upcase))
    root[pos : pos + 32] = e_up
    pos += 32

    # MBR
    mbr = bytearray(512)
    struct.pack_into("<B3sB3sII", mbr, 446, 0, b"\x20\x21\x00", 7, b"\xFE\xFF\xFF", part_offset_sec, part_sec)
    mbr[510:512] = b"\x55\xAA"

    def cluster_off(c: int) -> int:
        return part_offset + (heap_offset_sec * sector_size) + (c - 2) * cluster_bytes

    if path.exists():
        path.unlink()
    with path.open("wb") as f:
        f.truncate(size_bytes)
        f.seek(0)
        f.write(mbr)
        # Main & backup boot regions
        f.seek(part_offset)
        f.write(boot_region)
        f.write(boot_region)
        # FAT entries 0..4
        f.seek(part_offset + fat_offset_sec * sector_size)
        f.write(struct.pack("<5I", 0xFFFFFFF8, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF))
        # Cluster 2: bitmap
        f.seek(cluster_off(2))
        f.write(bitmap)
        # Cluster 3: upcase
        f.seek(cluster_off(3))
        f.write(upcase)
        # Cluster 4: root dir
        f.seek(cluster_off(4))
        f.write(root)

    return {
        "path": str(path),
        "bytes": size_bytes,
        "filesystem": "exfat",
        "cluster_bytes": cluster_bytes,
        "cluster_count": cluster_count,
    }


def _open_exfat_meta(f) -> dict[str, int]:
    f.seek(0)
    mbr = f.read(512)
    if mbr[510:512] != b"\x55\xAA":
        raise ValueError("Invalid MBR signature")
    part_sec = struct.unpack_from("<I", mbr, 0x1C6)[0]
    part = part_sec * 512
    f.seek(part)
    vbr = f.read(512)
    if vbr[3:11] != b"EXFAT   ":
        raise ValueError("Partition is not exFAT")
    fat_off, fat_len, heap_off, cluster_count, root_cluster = struct.unpack_from("<IIIII", vbr, 80)
    ss = 1 << vbr[108]
    sc = ss << vbr[109]
    return {
        "part": part,
        "fat_off": part + fat_off * ss,
        "fat_len": fat_len * ss,
        "heap_off": part + heap_off * ss,
        "cluster_count": cluster_count,
        "root_cluster": root_cluster,
        "ss": ss,
        "sc": sc,
    }


def _cluster_off(meta: dict[str, int], c: int) -> int:
    return meta["heap_off"] + (c - 2) * meta["sc"]


def _read_fat_entry(f, meta: dict[str, int], c: int) -> int:
    f.seek(meta["fat_off"] + c * 4)
    return struct.unpack("<I", f.read(4))[0]


def _write_fat_entry(f, meta: dict[str, int], c: int, val: int) -> None:
    f.seek(meta["fat_off"] + c * 4)
    f.write(struct.pack("<I", val))


def _read_cluster_chain(f, meta: dict[str, int], start: int, length: int, no_fat_chain: bool) -> bytes:
    if start < 2 or length == 0:
        return b""
    sc = meta["sc"]
    n_clusters = (length + sc - 1) // sc
    out = bytearray()
    if no_fat_chain:
        f.seek(_cluster_off(meta, start))
        out += f.read(length)
        return bytes(out)
    c = start
    seen = 0
    while 2 <= c < meta["cluster_count"] + 2 and seen < n_clusters + 4:
        f.seek(_cluster_off(meta, c))
        chunk = f.read(min(sc, length - len(out)))
        out += chunk
        if len(out) >= length:
            break
        nxt = _read_fat_entry(f, meta, c)
        if nxt >= 0xFFFFFFF8 or nxt < 2:
            break
        c = nxt
        seen += 1
    return bytes(out[:length])


def _read_dir_bytes(f, meta: dict[str, int], start: int, no_fat_chain: bool = False) -> bytes:
    sc = meta["sc"]
    if no_fat_chain:
        f.seek(_cluster_off(meta, start))
        return f.read(sc)
    out = bytearray()
    c = start
    for _ in range(1024):
        if not (2 <= c < meta["cluster_count"] + 2):
            break
        f.seek(_cluster_off(meta, c))
        out += f.read(sc)
        nxt = _read_fat_entry(f, meta, c)
        if nxt >= 0xFFFFFFF8 or nxt < 2:
            break
        c = nxt
    return bytes(out)


def _parse_dir_entries(buf: bytes) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    i = 0
    n = len(buf)
    while i + 32 <= n:
        etype = buf[i]
        if etype == 0x00:
            break
        if etype == 0x85:
            sec_cnt = buf[i + 1]
            if i + (1 + sec_cnt) * 32 > n:
                break
            attr = struct.unpack_from("<H", buf, i + 4)[0]
            if sec_cnt >= 2 and buf[i + 32] == 0xC0:
                flags = buf[i + 33]
                name_len = buf[i + 35]
                cluster, data_len = struct.unpack_from("<IQ", buf, i + 52)
                name_bytes = bytearray()
                for k in range(2, 1 + sec_cnt):
                    off = i + k * 32
                    if buf[off] == 0xC1:
                        name_bytes += buf[off + 2 : off + 32]
                name = name_bytes[: name_len * 2].decode("utf-16le", errors="replace")
                items.append({
                    "name": name,
                    "directory": bool(attr & 0x10),
                    "attr": attr,
                    "cluster": cluster,
                    "size": data_len,
                    "no_fat_chain": bool(flags & 0x02),
                })
            i += (1 + sec_cnt) * 32
        else:
            i += 32
    return items


def put_tree(card_path: Path, top_dirname: str, tree: dict[str, Any]) -> dict[str, Any]:
    """Write a directory tree under /<top_dirname> on an existing MBR+exFAT card."""
    card_path = Path(card_path)
    with card_path.open("r+b") as f:
        meta = _open_exfat_meta(f)
        sc = meta["sc"]
        f.seek(_cluster_off(meta, meta["root_cluster"]))
        rd_buf = bytearray(f.read(sc))

        bm = None
        i = 0
        while i < sc and rd_buf[i]:
            if rd_buf[i] == 0x81:
                bm = struct.unpack_from("<IQ", rd_buf, i + 20)
            i += 32
        if bm is None:
            raise ValueError("exFAT allocation bitmap not found in root directory")
        bm_cluster, bm_len = bm
        f.seek(_cluster_off(meta, bm_cluster))
        bitmap = bytearray(f.read(bm_len))

        nxt = 2

        def alloc(n_clusters: int) -> int:
            nonlocal nxt
            max_c = meta["cluster_count"] + 2
            while nxt + n_clusters <= max_c:
                if all(not (bitmap[(nxt + k - 2) // 8] & (1 << ((nxt + k - 2) % 8))) for k in range(n_clusters)):
                    start = nxt
                    for k in range(n_clusters):
                        c = start + k
                        bitmap[(c - 2) // 8] |= 1 << ((c - 2) % 8)
                        _write_fat_entry(f, meta, c, c + 1 if k + 1 < n_clusters else 0xFFFFFFFF)
                    nxt = start + n_clusters
                    return start
                nxt += 1
            raise OSError("Virtual exFAT card out of free clusters")

        summary: dict[str, int] = {}

        def write_dir(entries: dict[str, Any], prefix: str) -> int:
            dc = alloc(1)
            db = bytearray(sc)
            pos = 0
            for name, val in entries.items():
                if isinstance(val, dict):
                    sub_dc = write_dir(val, f"{prefix}/{name}")
                    es = _entry_set(name, 0x10, sub_dc, sc, no_fat_chain=True)
                else:
                    data = bytes(val)
                    if len(data) > 0:
                        ncl = (len(data) + sc - 1) // sc
                        c = alloc(ncl)
                        f.seek(_cluster_off(meta, c))
                        f.write(data)
                    else:
                        c = 0
                    es = _entry_set(name, 0x20, c, len(data), no_fat_chain=True)
                    summary[f"{prefix}/{name}"] = len(data)
                if pos + len(es) > sc:
                    raise OSError(f"Directory cluster overflow in {prefix}")
                db[pos : pos + len(es)] = es
                pos += len(es)
            f.seek(_cluster_off(meta, dc))
            f.write(db)
            return dc

        # If top_dirname already exists in root, mark its old entry deleted (0x05/0x40/0x41)
        scan = 0
        while scan < sc and rd_buf[scan]:
            if rd_buf[scan] == 0x85:
                sec_cnt = rd_buf[scan + 1]
                if scan + (1 + sec_cnt) * 32 <= sc and rd_buf[scan + 32] == 0xC0:
                    nlen = rd_buf[scan + 35]
                    nb = bytearray()
                    for k in range(2, 1 + sec_cnt):
                        off = scan + k * 32
                        if rd_buf[off] == 0xC1:
                            nb += rd_buf[off + 2 : off + 32]
                    nm = nb[: nlen * 2].decode("utf-16le", errors="replace")
                    if nm.upper() == top_dirname.upper():
                        for k in range(1 + sec_cnt):
                            rd_buf[scan + k * 32] &= 0x7F
                scan += (1 + sec_cnt) * 32
            else:
                scan += 32

        top_dc = write_dir(tree, top_dirname)
        es_top = _entry_set(top_dirname, 0x10, top_dc, sc, no_fat_chain=True)
        if i + len(es_top) > sc:
            raise OSError("Root directory cluster full")
        rd_buf[i : i + len(es_top)] = es_top
        f.seek(_cluster_off(meta, meta["root_cluster"]))
        f.write(rd_buf)
        f.seek(_cluster_off(meta, bm_cluster))
        f.write(bitmap)
    return {"directory": top_dirname, "first_cluster": top_dc, "files": summary}


def catalog(card_path: Path) -> list[dict[str, Any]]:
    """Return recursive list of files and directories on the exFAT virtual card."""
    card_path = Path(card_path)
    if not card_path.exists():
        return []
    out: list[dict[str, Any]] = []
    with card_path.open("rb") as f:
        meta = _open_exfat_meta(f)

        def walk(cluster: int, no_fat_chain: bool, prefix: str, depth: int) -> None:
            if depth > 8 or cluster < 2:
                return
            buf = _read_dir_bytes(f, meta, cluster, no_fat_chain=no_fat_chain)
            for item in _parse_dir_entries(buf):
                rel = f"{prefix}/{item['name']}" if prefix else item["name"]
                out.append({
                    "path": rel,
                    "directory": item["directory"],
                    "size": item["size"],
                    "cluster": item["cluster"],
                    "no_fat_chain": item["no_fat_chain"],
                })
                if item["directory"]:
                    walk(item["cluster"], item["no_fat_chain"], rel, depth + 1)

        walk(meta["root_cluster"], False, "", 0)
    return out


def extract_file(card_path: Path, rel_path: str) -> bytes:
    """Read a file by case-insensitive relative path from the exFAT virtual card."""
    target = rel_path.strip("/").upper()
    with Path(card_path).open("rb") as f:
        meta = _open_exfat_meta(f)
        for item in catalog(card_path):
            if not item["directory"] and item["path"].upper() == target:
                return _read_cluster_chain(f, meta, item["cluster"], item["size"], item["no_fat_chain"])
    raise FileNotFoundError(f"File not found on virtual card: {rel_path}")


def make_sample_cube(title: str = "WarmFilm 3D Lab", grid: int = 9) -> bytes:
    def clamp01(x: float) -> float:
        return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)

    lines = [
        f'TITLE "{title}"',
        f"LUT_3D_SIZE {grid}",
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
    ]
    denom = float(grid - 1)
    for bi in range(grid):
        b = bi / denom
        for gi in range(grid):
            g = gi / denom
            for ri in range(grid):
                r = ri / denom
                ro = clamp01(r * 1.12 + g * 0.10 + 0.06)
                go = clamp01(g * 0.96 + r * 0.05 + 0.02)
                bo = clamp01(b * 0.72 - r * 0.06)
                lines.append(f"{ro:.6f} {go:.6f} {bo:.6f}")
    return ("\n".join(lines) + "\n").encode("ascii")


def load_host_dir_tree(host_dir: Path) -> dict[str, Any]:
    tree: dict[str, Any] = {}
    for entry in sorted(host_dir.iterdir()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            sub = load_host_dir_tree(entry)
            if sub:
                tree[entry.name] = sub
        elif entry.is_file():
            tree[entry.name] = entry.read_bytes()
    return tree


if __name__ == "__main__":
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        card = Path(td) / "test.raw"
        info = create_exfat_card(card, size_bytes=64 * 1024 * 1024)
        put_tree(card, "FENESTRA", {
            "WarmFilm.cube": make_sample_cube(),
            "LUTS": {"Film": {"Warm.cube": make_sample_cube("Warm")}},
        })
        cat = catalog(card)
        print("Created & seeded OK:", info, "files:", len(cat))
        for row in cat:
            print(" ", row["path"], row["size"])
        data = extract_file(card, "FENESTRA/WarmFilm.cube")
        assert b"LUT_3D_SIZE 9" in data
        print("Extract verified:", len(data), "bytes")
