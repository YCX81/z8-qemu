# SPDX-License-Identifier: GPL-2.0-or-later
"""Firmware-free unit tests for the unified QEMU 11.1.1 overlay and lab/ workstation."""
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'lab'))
sys.path.insert(0, str(ROOT / 'qemu'))

import bayer_feed
import exfat_card
import prepare_source
import apply_unified_11


class OverlayHeaderUnitTests(unittest.TestCase):
    def test_c11_imu_and_lens_headers(self):
        with tempfile.TemporaryDirectory(prefix='z8-c11-units-') as folder:
            out_dir = Path(folder)
            c_src = out_dir / 'test_overlay_units.c'
            c_bin = out_dir / 'test_overlay_units'
            c_src.write_text(r'''
#include <assert.h>
#include <inttypes.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <glib.h>

typedef struct Error { char msg[256]; } Error;
static int64_t g_fake_vns = 1000000000LL;
#define QEMU_CLOCK_VIRTUAL 0
static int64_t qemu_clock_get_ns(int clk) { (void)clk; return g_fake_vns; }
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
#ifndef MIN
#define MIN(a,b) ((a)<(b)?(a):(b))
#endif
#ifndef MAX
#define MAX(a,b) ((a)>(b)?(a):(b))
#endif
typedef struct QEMUTimer { int64_t expire; } QEMUTimer;
static QEMUTimer *timer_new_ns(int clk, void (*cb)(void *), void *op) {
    (void)clk; (void)cb; (void)op; return g_new0(QEMUTimer, 1);
}
static void timer_mod(QEMUTimer *t, int64_t ns) { if (t) t->expire = ns; }
static void timer_del(QEMUTimer *t) { if (t) t->expire = 0; }
static void timer_free(QEMUTimer *t) { g_free(t); }
static int qemu_strtoi64(const char *s, const char **ep, int base, int64_t *res) {
    char *end = NULL; long long v = strtoll(s, &end, base);
    if (ep) *ep = end;
    if (!s || !*s || (ep == NULL && *end != '\0')) return -1;
    *res = (int64_t)v; return 0;
}
static int qemu_strtoul(const char *s, const char **ep, int base, unsigned long *res) {
    char *end = NULL; unsigned long v = strtoul(s, &end, base);
    if (ep) *ep = end;
    if (!s || !*s || (ep == NULL && *end != '\0')) return -1;
    *res = v; return 0;
}
#define error_setg(errp, fmt, ...) do { if (errp) { *errp = g_new0(Error, 1); snprintf((*errp)->msg, sizeof((*errp)->msg), fmt, ##__VA_ARGS__); } } while (0)
#define error_report(fmt, ...) do { } while (0)

#define QEMU_TIMER_H
#define QEMU_CUTILS_H
#define QEMU_ERROR_REPORT_H
#include "nikon-z8-imu.h"
#include "nikon-z8-lens.h"

static bool g_lens_rdy_seen = true;
static void test_rdy_cb(void *op, bool high) { (void)op; g_lens_rdy_seen = high; }

int main(void) {
    /* 1. Z8Imu (ICM-42688-P) */
    Z8Imu imu;
    memset(&imu, 0, sizeof(imu));
    imu.enabled = true;
    z8_imu_init(&imu);
    assert(imu.regs[0][Z8_IMU_WHO_AM_I] == 0x47);
    assert(imu.mg[2] == 1000);

    Error *err = NULL;
    assert(z8_imu_set_mg(&imu, "0:1000:0", &err));
    assert(imu.mg[1] == 1000 && imu.mg[2] == 0);
    assert(z8_imu_set_dps(&imu, "10000:0:-5000", &err));
    assert(imu.mdps_set && imu.mdps[0] == 10000 && imu.mdps[2] == -5000);

    imu.pointer_set = false; z8_imu_write_byte(&imu, Z8_IMU_PWR_MGMT0); z8_imu_write_byte(&imu, 0x0f);
    imu.pointer_set = false; z8_imu_write_byte(&imu, Z8_IMU_FIFO_CONFIG1); z8_imu_write_byte(&imu, 0x03);
    imu.pointer_set = false; z8_imu_write_byte(&imu, Z8_IMU_FIFO_CONFIG); z8_imu_write_byte(&imu, 0x40);
    z8_imu_fifo_advance(&imu);
    g_fake_vns += 40000000LL;
    z8_imu_fifo_advance(&imu);
    assert(imu.fifo_packets >= 35);
    assert(imu.fifo_len >= 35 * 16);
    imu.pointer = Z8_IMU_FIFO_DATA;
    assert(z8_imu_read_byte(&imu) == 0x68);
    g_autofree char *imu_json = z8_imu_state_json(&imu);
    assert(strstr(imu_json, "\"enabled\":true") != NULL);

    /* 2. Z8Lens (EXPEED 7 Z-mount synthetic lens protocol) */
    Z8Lens lens;
    memset(&lens, 0, sizeof(lens));
    lens.enabled = true;
    lens.mounted = true;
    lens.focal_mm = 85;
    z8_lens_init(&lens, test_rdy_cb, NULL);
    assert(lens.powered);
    z8_lens_request(&lens, true, true, true);
    z8_lens_rdy_tick(&lens);
    assert(lens.awake && !g_lens_rdy_seen);

    uint8_t h[8] = { 0x55, 0x01, 0x01, 0x70, 0x28, 0x0e, 0x00, 0x00 };
    uint8_t s = 0; for (int i = 0; i < 7; i++) s += h[i];
    h[7] = (uint8_t)(-s);
    for (int i = 0; i < 4; i++) {
        uint16_t w = (uint16_t)(h[2*i] | (h[2*i+1] << 8));
        z8_lens_clock_word(&lens, false, 0, w);
    }
    assert(lens.headers == 1 && lens.code == 0x2870);
    uint8_t rx[30];
    for (int i = 0; i < 15; i++) {
        uint16_t w = z8_lens_clock_word(&lens, true, 15, i == 0 ? 0x0055 : 0x0000);
        rx[2*i] = (uint8_t)(w & 0xff);
        rx[2*i+1] = (uint8_t)(w >> 8);
    }
    assert(rx[0] == 0x55);
    uint8_t csum = 0; for (int i = 0; i < 30; i++) csum += rx[i];
    assert(csum == 0);
    assert(rx[1 + 4 + 0x10] == z8_lens_focal_code(85));
    assert(lens.frames == 1 && lens.bad == 0);
    g_autofree char *lens_json = z8_lens_state_json(&lens);
    assert(strstr(lens_json, "\"focal_mm\":85") != NULL);

    timer_free(lens.rdy_timer);
    printf("OVERLAY_UNITS_OK imu_packets=%llu lens_frames=%llu\n",
           (unsigned long long)imu.fifo_packets, (unsigned long long)lens.frames);
    return 0;
}
''', encoding='utf-8')
            shim_dir = out_dir / 'shim' / 'qemu'
            shim_dir.mkdir(parents=True, exist_ok=True)
            for hname in ('timer.h', 'cutils.h', 'error-report.h'):
                (shim_dir / hname).write_text('/* standalone test shim */\n', encoding='utf-8')
            glib_cflags = subprocess.check_output(['pkg-config', '--cflags', 'glib-2.0'], text=True).split()
            glib_libs = subprocess.check_output(['pkg-config', '--libs', 'glib-2.0'], text=True).split()
            base_cmd = [
                'cc', '-std=c11', '-O1', '-g',
                f'-I{out_dir / "shim"}',
                f'-I{ROOT / "qemu" / "overlay"}',
                *glib_cflags,
                str(c_src), '-o', str(c_bin), *glib_libs, '-lm',
            ]
            # Prefer ASan+UBSan; fall back gracefully if a stripped toolchain lacks sanitizer libs.
            san_cmd = [base_cmd[0], '-fsanitize=address,undefined', *base_cmd[1:]]
            built = subprocess.run(san_cmd, capture_output=True, text=True)
            if built.returncode != 0:
                subprocess.run(base_cmd, check=True)
            res = subprocess.run([str(c_bin)], capture_output=True, text=True, check=True)
            self.assertIn('OVERLAY_UNITS_OK', res.stdout)

    def test_prepare_source_and_unified_overlay_headers_exist(self):
        self.assertTrue(callable(prepare_source.prepare))
        self.assertTrue(callable(apply_unified_11.apply))
        for base in ('nikon-z8-lab.c', 'nikon-z8-pixels.h', 'nikon-z8-raw-pixels.h',
                     'nikon-expeed-lossless.h', 'nikon-z8-stm32.h', 'nikon-z8-toplcd.h'):
            self.assertTrue((ROOT / 'qemu' / base).is_file(), base)
        for hdr in (
            'nikon-z8-scanout-live.h', 'nikon-z8-dynamic-bayer.h',
            'nikon-z8-imu.h', 'nikon-z8-lens.h',
            'nikon-z8-dwc3.h', 'nikon-z8-usb.h',
            'nikon-z8-usbhost.h',
        ):
            self.assertTrue((ROOT / 'qemu' / 'overlay' / hdr).is_file(), hdr)


class LabModulesUnitTests(unittest.TestCase):
    def test_bayer_feed_scenes_shm_and_nz9raw1(self):
        with tempfile.TemporaryDirectory(prefix='z8-bayer-unit-') as folder:
            root = Path(folder).resolve()
            shm_path = root / 'bayer.shm'
            raw_path = root / 'scene.raw'
            feed = bayer_feed.BayerFeedShm(shm_path)
            try:
                self.assertIn('colorchecker', bayer_feed.SCENES)
                self.assertIn('night_hdf', bayer_feed.SCENES)
                fid = feed.publish_scene('colorchecker', 64, 48)
                self.assertEqual(fid, 1)
                hdr = shm_path.read_bytes()[:64]
                magic, ver, seq, w, h, black, white = struct.unpack_from('<4sIIIIII', hdr, 0)
                self.assertEqual(magic, b'NZ8B')
                self.assertEqual(ver, 1)
                self.assertGreaterEqual(seq, 2)
                self.assertEqual(seq % 2, 0)
                self.assertEqual((w, h, black, white), (64, 48, 0, 4095))
                img = bayer_feed.generate_scene_image('portrait', 64, 48)
                samples, rw, rh = bayer_feed.rgb_image_to_rggb_u16(img, 64, 48)
                bayer_feed.write_nz9raw1(raw_path, samples, rw, rh)
                raw_hdr = struct.unpack('<8s6I', raw_path.read_bytes()[:32])
                self.assertEqual(raw_hdr[0], b'NZ9RAW1\0')
                self.assertEqual((raw_hdr[1], raw_hdr[2], raw_hdr[3]), (64, 48, 12))
            finally:
                feed.close()

    def test_exfat_card_creation_has_valid_mbr_and_exfat_boot_sector(self):
        with tempfile.TemporaryDirectory(prefix='z8-exfat-unit-') as folder:
            card = Path(folder) / 'card.raw'
            exfat_card.create_exfat_card(card, size_bytes=64 * 1024 * 1024, label='NIKON Z8')
            self.assertEqual(card.stat().st_size, 64 * 1024 * 1024)
            data = card.read_bytes()
            self.assertEqual(data[510:512], b'\x55\xaa')
            part_lba = struct.unpack_from('<I', data, 446 + 8)[0]
            self.assertGreater(part_lba, 0)
            vbr = data[part_lba * 512: part_lba * 512 + 512]
            self.assertEqual(vbr[3:11], b'EXFAT   ')
            self.assertEqual(vbr[510:512], b'\x55\xaa')


if __name__ == '__main__':
    unittest.main()
