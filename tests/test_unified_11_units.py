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

    def test_c11_wave5_ring_wrap(self):
        with tempfile.TemporaryDirectory(prefix='z8-wave5-ring-unit-') as folder:
            out_dir = Path(folder)
            c_src = out_dir / 'test_wave5_ring.c'
            c_bin = out_dir / 'test_wave5_ring'
            c_src.write_text(r'''
#define WAVE5_UNIT_TEST 1
#include <assert.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <glib.h>
#include <zlib.h>

#define MiB (1024U * 1024U)
typedef uint64_t hwaddr;
typedef int MemTxResult;
#define MEMTX_OK 0
typedef struct { int dummy; } MemTxAttrs;
#define MEMTXATTRS_UNSPECIFIED ((MemTxAttrs){0})
typedef void *qemu_irq;
typedef struct QemuMutex { int dummy; } QemuMutex;
typedef struct QemuThread { void *(*fn)(void *); void *arg; } QemuThread;
typedef void (*QEMUTimerCB)(void *);
typedef struct QEMUTimer { QEMUTimerCB cb; void *opaque; int64_t expire; bool armed; } QEMUTimer;
#define QEMU_CLOCK_VIRTUAL 0
#define QEMU_THREAD_DETACHED 1

static int64_t g_vclock_ns = 1000000;
static int64_t qemu_clock_get_ns(int c) { (void)c; return g_vclock_ns; }
static void qemu_mutex_lock(QemuMutex *m) { (void)m; }
static void qemu_mutex_unlock(QemuMutex *m) { (void)m; }
static void qemu_thread_create(QemuThread *t, const char *n, void *(*fn)(void *), void *arg, int mode) {
    (void)n; (void)mode; t->fn = fn; t->arg = arg; fn(arg);
}
static void timer_mod(QEMUTimer *t, int64_t exp) { t->expire = exp; t->armed = true; }
static int g_irq_level = 0;
static void qemu_set_irq(qemu_irq q, int lvl) { (void)q; g_irq_level = lvl; }

static uint8_t g_ram[16 * MiB];
#define RAM_BASE UINT64_C(0xa00000000)
#define BUS_BASE UINT32_C(0x40000000)

typedef struct AddressSpace { int dummy; } AddressSpace;
static AddressSpace address_space_memory;
static MemTxResult address_space_read(AddressSpace *as, hwaddr addr, MemTxAttrs a, void *buf, hwaddr len) {
    (void)as; (void)a;
    if (addr < RAM_BASE || addr + len > RAM_BASE + sizeof(g_ram)) return -1;
    memcpy(buf, g_ram + (addr - RAM_BASE), len);
    return MEMTX_OK;
}
static MemTxResult address_space_write(AddressSpace *as, hwaddr addr, MemTxAttrs a, const void *buf, hwaddr len) {
    (void)as; (void)a;
    if (addr < RAM_BASE || addr + len > RAM_BASE + sizeof(g_ram)) return -1;
    memcpy(g_ram + (addr - RAM_BASE), buf, len);
    return MEMTX_OK;
}
static void stl_le_p(void *p, uint32_t v) { memcpy(p, &v, 4); }
static uint16_t lduw_le_p(const void *p) { uint16_t v; memcpy(&v, p, 2); return v; }
static uint16_t lduw_be_p(const void *p) { const uint8_t *b = p; return ((uint16_t)b[0]<<8)|b[1]; }
static uint32_t ldl_le_p(const void *p) { uint32_t v; memcpy(&v, p, 4); return v; }
static uint32_t ldl_be_p(const void *p) { const uint8_t *b = p; return ((uint32_t)b[0]<<24)|((uint32_t)b[1]<<16)|((uint32_t)b[2]<<8)|b[3]; }
static void stw_le_p(void *p, uint16_t v) { memcpy(p, &v, 2); }

typedef struct WlVideoMainSurface { uint32_t source_format; } WlVideoMainSurface;
typedef struct WlVideoMain { WlVideoMainSurface surface[4]; } WlVideoMain;
typedef struct WlHevcCodec { int dummy; } WlHevcCodec;
typedef struct WlVideoDecode { int dummy; } WlVideoDecode;

typedef struct NikonZ8State {
    bool wave5_model, wave5_host_codec_diagnostic, wave5_host_decoder_diagnostic, wave5_busy;
    unsigned wave5_irq_number;
    uint32_t video_processing_global[8];
    WlVideoMain *video_main;
    struct WlWave5State *wave5;
} NikonZ8State;

static int g_main_surface_refs = 0;
static int video_main_resolve(NikonZ8State *s, uint32_t y, uint32_t uv, unsigned w, unsigned h,
                              unsigned dw, unsigned dh, unsigned sy, unsigned sc, uint32_t fmt,
                              uint64_t addr[3], unsigned *token) {
    (void)s;(void)y;(void)uv;(void)w;(void)h;(void)dw;(void)dh;(void)sy;(void)sc;(void)fmt;(void)addr;
    *token = 1;
    return 0;
}
static uint64_t video_main_physical_bytes(NikonZ8State *s, unsigned token, unsigned p) {
    (void)s;(void)token;(void)p; return 0;
}
static bool video_main_read(NikonZ8State *s, unsigned token, unsigned p, uint8_t **out) {
    (void)s;(void)token;(void)p;(void)out; return false;
}
static void video_main_acquire(NikonZ8State *s, unsigned token) {
    (void)s; if (token) g_main_surface_refs++;
}
static void video_main_release(NikonZ8State *s, unsigned token) {
    (void)s; if (token) g_main_surface_refs--;
}

static bool raw_pipeline_address(NikonZ8State *s, uint32_t addr, uint32_t len, uint64_t *phys) {
    (void)s;
    if (addr < BUS_BASE || (addr - BUS_BASE) + len > sizeof(g_ram)) return false;
    *phys = RAM_BASE + (addr - BUS_BASE);
    return true;
}
static bool dma_ram_range(NikonZ8State *s, hwaddr addr, hwaddr len) {
    (void)s;
    return addr >= RAM_BASE && len <= sizeof(g_ram) && (addr - RAM_BASE) <= sizeof(g_ram) - len;
}
static bool graphics_spans_overlap(uint64_t a, uint64_t n, uint64_t b, uint64_t m) {
    return a < b + m && b < a + n;
}

static unsigned g_mock_len = 0;
static uint8_t g_mock_seed = 0;
static WlHevcCodec g_mock_codec;
static WlHevcCodec *wl_video_open(unsigned m, unsigned w, unsigned h, unsigned d, unsigned fn, unsigned fd,
                                  bool l, const unsigned c[4], unsigned kp, unsigned hl, bool ht) {
    (void)m;(void)w;(void)h;(void)d;(void)fn;(void)fd;(void)l;(void)c;(void)kp;(void)hl;(void)ht;
    return &g_mock_codec;
}
static void wl_hevc_close(WlHevcCodec *c) { (void)c; }
static bool wl_hevc_headers(WlHevcCodec *c, GByteArray *out, unsigned opt, uint32_t lens[4]) {
    (void)c;(void)opt;
    static const uint8_t hdr[16] = {0,0,0,1,0x40,1,2,3,0,0,0,1,0x42,1,4,5};
    g_byte_array_append(out, hdr, sizeof(hdr));
    lens[0] = 4; lens[1] = 4; lens[2] = 0; lens[3] = 0;
    return true;
}
static bool wl_hevc_picture(WlHevcCodec *c, uint8_t *p[3], unsigned s[3], uint64_t pts, GByteArray *out, unsigned *nal) {
    (void)c;(void)p;(void)s;(void)pts;
    *nal = 19;
    if (!g_mock_len) return false;
    uint8_t *tmp = g_malloc(g_mock_len);
    for (unsigned k = 0; k < g_mock_len; k++) tmp[k] = (uint8_t)((k * 131U + g_mock_seed * 37U + 17U) & 0xffU);
    g_byte_array_append(out, tmp, g_mock_len);
    g_free(tmp);
    return true;
}

#include "nikon-z8-wave5.h"

static bool wr32(NikonZ8State *s, uint32_t off, uint32_t val) {
    uint64_t v = val;
    return wave5_access(s, WL_W5_BASE + off, &v, 4, true);
}
static uint32_t rd32(NikonZ8State *s, uint32_t off) {
    uint64_t v = 0;
    assert(wave5_access(s, WL_W5_BASE + off, &v, 4, false));
    return (uint32_t)v;
}
static void clear_irq(NikonZ8State *s, uint32_t bits) {
    assert(wr32(s, 0x34, bits));
    assert(wr32(s, 0x3c, 1));
}
static void fire_timer(WlWave5State *w) {
    assert(w->timer->armed);
    w->timer->armed = false;
    g_vclock_ns = w->timer->expire;
    w->timer->cb(w->timer->opaque);
}

int main(void) {
    NikonZ8State board = {0};
    WlWave5State w = {0};
    QEMUTimer tmr = { .cb = wave5_tick, .opaque = &w };
    w.board = &board;
    w.timer = &tmr;
    board.wave5 = &w;
    board.wave5_model = true;
    board.wave5_host_codec_diagnostic = true;
    board.wave5_irq_number = 120;

    memset(g_ram, 0x55, 4096);
    /* 1. Boot Wave5 */
    assert(wr32(&board, 0x48, 0xffff));
    assert(wr32(&board, 0x110, BUS_BASE));
    assert(wr32(&board, 0x114, 4096));
    assert(wr32(&board, 0x11c, BUS_BASE + 0x10000));
    assert(wr32(&board, 0x120, 4096));
    assert(wr32(&board, 0x100, 1));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x6c, 1));
    assert(w.booted);

    /* 2. CREATE HEVC ring instance with 64 KiB R_BS0 & R_BS1 */
    const uint32_t WORK_BUS = BUS_BASE + 0x100000;
    const uint32_t BS0_BUS  = BUS_BASE + 0x200000;
    const uint32_t BS1_BUS  = BUS_BASE + 0x210000;
    const uint32_t BS_CAP   = 65536;
    const uint32_t SRC_Y    = BUS_BASE + 0x300000;
    const uint32_t SRC_UV   = BUS_BASE + 0x320000;
    assert(wr32(&board, 0x110, (1U << 16) | 0));
    assert(wr32(&board, 0x114, WORK_BUS));
    assert(wr32(&board, 0x118, 0x10000));
    assert(wr32(&board, 0x11c, BS0_BUS));
    assert(wr32(&board, 0x120, BS_CAP));
    assert(wr32(&board, 0x124, 1U << 9));
    assert(wr32(&board, 0x100, 8));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    clear_irq(&board, 1U << 3);

    /* 3. SET_PARAM (64x64, 8-bit, 30 fps) + GET_RESULT + SET_FB */
    assert(wr32(&board, 0x104, 0));
    assert(wr32(&board, 0x11c, (64U << 16) | 64U));
    assert(wr32(&board, 0x124, 8U << 14));
    assert(wr32(&board, 0x130, 30U << 16));
    assert(wr32(&board, 0x134, 0));
    assert(wr32(&board, 0x138, 0));
    assert(wr32(&board, 0x150, 30));
    assert(wr32(&board, 0x170, 0));
    assert(wr32(&board, 0x174, 1));
    assert(wr32(&board, 0x178, 30));
    assert(wr32(&board, 0x100, 0x200));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    clear_irq(&board, 1U << 9);
    assert(wr32(&board, 0x104, 2));
    assert(wr32(&board, 0x100, 0x4000));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    assert(wr32(&board, 0x100, 0x80));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));

#define SUBMIT_PIC() do { \
    assert(wr32(&board, 0x110, (1U << 16) | 0)); \
    assert(wr32(&board, 0x128, 4)); \
    assert(wr32(&board, 0x144, 0)); \
    assert(wr32(&board, 0x148, SRC_Y)); \
    assert(wr32(&board, 0x14c, SRC_UV)); \
    assert(wr32(&board, 0x154, (64U << 16) | 64U)); \
    assert(wr32(&board, 0x158, 2)); \
    assert(wr32(&board, 0x164, 2)); \
    assert(wr32(&board, 0x100, 0x100)); \
    assert(wr32(&board, 0x70, 1)); \
    assert(wr32(&board, 0x38, 1)); \
} while (0)

    /* TEST 1: Normal 40 KiB picture inside R_BS0 */
    g_mock_len = 40960; g_mock_seed = 1;
    SUBMIT_PIC();
    fire_timer(&w);
    assert(w.pending & (1U << 8));
    assert(rd32(&board, 0x1e8) & 1U);
    assert(wr32(&board, 0x1e8, 0));
    clear_irq(&board, 1U << 8);
    assert(wr32(&board, 0x104, 2));
    assert(wr32(&board, 0x100, 0x4000));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    uint32_t prev_wr = rd32(&board, 0x118);
    assert(prev_wr == BS0_BUS + 40960 && rd32(&board, 0x14c) == 40960 && g_main_surface_refs == 0);

    /* TEST 2: 36 KiB picture splits across R_BS0 (24 KiB) + R_BS1 (12 KiB) */
    g_mock_len = 36864; g_mock_seed = 2;
    SUBMIT_PIC();
    fire_timer(&w);
    assert((w.pending & (1U << 15)) && !(w.pending & (1U << 8)));
    assert((rd32(&board, 0x1e4) & 1U) && g_main_surface_refs == 1);
    assert(wr32(&board, 0x1e4, 0));
    clear_irq(&board, 1U << 15);
    assert(wr32(&board, 0x104, 6));
    assert(wr32(&board, 0x100, 0x4000));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    uint32_t q6_rd = rd32(&board, 0x114), q6_wr = rd32(&board, 0x118);
    assert(q6_rd == BS0_BUS && q6_wr == BS0_BUS + BS_CAP);
    assert(wr32(&board, 0x118, BS1_BUS));
    assert(wr32(&board, 0x11c, BS_CAP));
    assert(wr32(&board, 0x120, 0));
    assert(wr32(&board, 0x100, 0x8000));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    assert(rd32(&board, 0x108) == 1 && w.deferred_enc_pic);
    fire_timer(&w);
    assert((w.pending & (1U << 8)) && (rd32(&board, 0x1e8) & 1U));
    assert(wr32(&board, 0x1e8, 0));
    clear_irq(&board, 1U << 8);
    assert(wr32(&board, 0x104, 2));
    assert(wr32(&board, 0x100, 0x4000));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    uint32_t r2_rd = rd32(&board, 0x114), r2_wr = rd32(&board, 0x118), r2_sz = rd32(&board, 0x14c);
    assert((int64_t)r2_wr - (int64_t)r2_sz < (int64_t)BS1_BUS);
    uint32_t n1 = q6_wr - prev_wr, n2 = r2_wr - r2_rd;
    assert(n1 == 24576 && n2 == 12288 && n1 + n2 == r2_sz && r2_sz == 36864);
    assert(r2_rd == BS1_BUS && w.instance[0].ring_switches == 1 && g_main_surface_refs == 0);
    for (unsigned k = 0; k < 36864; k++) {
        uint8_t got = (k < n1) ? g_ram[0x200000 + (prev_wr - BS0_BUS) + k]
                               : g_ram[0x210000 + (k - n1)];
        uint8_t exp = (uint8_t)((k * 131U + 2U * 37U + 17U) & 0xffU);
        assert(got == exp);
    }

    /* TEST 3: Exact boundary fill (avail==0) then wrap R_BS1 -> R_BS0 */
    g_mock_len = BS_CAP - n2; g_mock_seed = 3;
    SUBMIT_PIC();
    fire_timer(&w);
    assert(wr32(&board, 0x1e8, 0));
    clear_irq(&board, 1U << 8);
    assert(wr32(&board, 0x104, 2));
    assert(wr32(&board, 0x100, 0x4000));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    assert(w.instance[0].ring_written == BS_CAP && g_main_surface_refs == 0);

    g_mock_len = 8192; g_mock_seed = 4;
    SUBMIT_PIC();
    fire_timer(&w);
    assert(w.pending & (1U << 15));
    assert(wr32(&board, 0x1e4, 0));
    clear_irq(&board, 1U << 15);
    assert(wr32(&board, 0x104, 6));
    assert(wr32(&board, 0x100, 0x4000));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    assert(rd32(&board, 0x118) == BS1_BUS + BS_CAP);
    assert(wr32(&board, 0x118, BS0_BUS));
    assert(wr32(&board, 0x11c, BS_CAP));
    assert(wr32(&board, 0x120, 0));
    assert(wr32(&board, 0x100, 0x8000));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    fire_timer(&w);
    assert(wr32(&board, 0x1e8, 0));
    clear_irq(&board, 1U << 8);
    assert(wr32(&board, 0x104, 2));
    assert(wr32(&board, 0x100, 0x4000));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    assert(rd32(&board, 0x114) == BS0_BUS && rd32(&board, 0x118) == BS0_BUS + 8192 && rd32(&board, 0x14c) == 8192);
    assert(w.instance[0].ring_switches == 2 && g_main_surface_refs == 0);
    for (unsigned k = 0; k < 8192; k++) {
        assert(g_ram[0x200000 + k] == (uint8_t)((k * 131U + 4U * 37U + 17U) & 0xffU));
    }

    /* TEST 4: Genuine AU > ring_capacity overflow rejected & surface released */
    uint64_t rej_before = w.rejections;
    g_mock_len = BS_CAP + 1024; g_mock_seed = 5;
    SUBMIT_PIC();
    fire_timer(&w);
    assert(rd32(&board, 0x108) == 0 && rd32(&board, 0x10c) == 0x100);
    assert(w.rejections == rej_before + 1 && !w.instance[0].bsfull_pending && !(w.pending & (1U << 8)));
    assert(g_main_surface_refs == 0);

    /* TEST 5: Undersized W5_UPDATE_BS rejected cleanly, close releases bsfull_tail & surface */
    g_mock_len = 61440; g_mock_seed = 6;
    SUBMIT_PIC();
    fire_timer(&w);
    assert(w.pending & (1U << 15));
    assert(wr32(&board, 0x1e4, 0));
    clear_irq(&board, 1U << 15);
    rej_before = w.rejections;
    assert(wr32(&board, 0x118, BS1_BUS));
    assert(wr32(&board, 0x11c, 2048));
    assert(wr32(&board, 0x100, 0x8000));
    assert(wr32(&board, 0x70, 1));
    assert(!wr32(&board, 0x38, 1));
    assert(rd32(&board, 0x108) == 0 && w.rejections == rej_before + 1);
    assert(wr32(&board, 0x100, 0x20));
    assert(wr32(&board, 0x70, 1));
    assert(wr32(&board, 0x38, 1));
    assert(g_main_surface_refs == 0 && w.instances == 0);
    assert(wave5_external_reset(&board, 0x0d154244, 0x007f0000));
    assert(!w.booted && w.external_resets == 1);
    assert(wave5_external_reset(&board, 0x0d154248, 0x007f0000));
    assert(w.external_reset_held == 0);
    printf("WAVE5_RING_WRAP_UNITS_OK\n");
    return 0;
}
''')
            glib_cflags = subprocess.check_output(['pkg-config', '--cflags', 'glib-2.0'], text=True).split()
            glib_libs = subprocess.check_output(['pkg-config', '--libs', 'glib-2.0'], text=True).split()
            base_cmd = [
                'cc', '-std=c11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                f'-I{ROOT / "qemu"}',
                *glib_cflags,
                str(c_src), '-o', str(c_bin), *glib_libs, '-lz',
            ]
            san_cmd = [base_cmd[0], '-fsanitize=address,undefined', *base_cmd[1:]]
            built = subprocess.run(san_cmd, capture_output=True, text=True)
            if built.returncode != 0:
                subprocess.run(base_cmd, check=True)
            res = subprocess.run([str(c_bin)], capture_output=True, text=True, check=True)
            self.assertIn('WAVE5_RING_WRAP_UNITS_OK', res.stdout)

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
