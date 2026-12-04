/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Nikon Z8 synthetic Z-mount lens peer (EXPEED 7 8 MHz 16-bit serial link).
 *
 * Ported from WonderLantern/z63-qemu patch 0057 (hw/arm/nikon-z63-lens.h).
 * Implements the EXPEED 7 Z-mount lens command/reply framing (0x55 header +
 * checksum, connect handshake 0x1F/0x10/0x11/0x74/0x2870/0x76 + 0x2670 poll),
 * reporting a synthetic Z-mount zoom lens ("10-1000mm f/1") with runtime
 * configurable mount presence, focal length (mm), and custom reply overrides.
 */
#ifndef HW_ARM_NIKON_Z8_LENS_H
#define HW_ARM_NIKON_Z8_LENS_H

#include <inttypes.h>
#include <math.h>
#include "qemu/timer.h"
#include "qemu/cutils.h"
#include "qemu/error-report.h"

#define Z8_LENS_SIO          3
#define Z8_LENS_RDY_BIT      10      /* GPIO bank 3 bit 10 (EXT_INT_10) */
#define Z8_LENS_REQ_BIT      11      /* GPIO bank 4 bit 11 (request) */
#define Z8_LENS_BLOCK_MAX    8192
#define Z8_LENS_USER_MAX     32
#define Z8_LENS_LOG          32
#define Z8_LENS_WAKE_NS      (2 * 1000 * 1000)
#define Z8_LENS_PREP_NS      (100 * 1000)
#define Z8_LENS_DONE_NS      (100 * 1000)

typedef struct Z8LensReply {
    uint16_t code;
    uint16_t len;
    uint8_t bytes[64];
} Z8LensReply;

static const Z8LensReply z8_lens_default_replies[] = {
    { 0x001f, 2,  { 0x00, 0x00 } },
    { 0x0010, 9,  { 0, 0, 0, 0, 0, 0, 0, 0, 0x80 } },
    { 0x0015, 3,  { 0x40, 0x00, 0x00 } },
    { 0x0074, 6,  { 0x00, 0x01, 0x00, 0x00, 0x00, 0x00 } },
    { 0x0076, 10, { 0x00, 0x00, 0x00, 0x40, 0, 0, 0, 0, 0, 0 } },
    /* 0x2870: focal code now=80 (50mm), min=24 (10mm), max=183 (1000mm), f/1 */
    { 0x2870, 26, { [4 + 0x10] = 80, [4 + 0x14] = 24, [4 + 0x15] = 183 } },
};

typedef void (*Z8LensRdyCb)(void *opaque, bool high);

typedef struct Z8Lens {
    Z8LensReply user[Z8_LENS_USER_MAX];
    unsigned n_user;
    bool enabled;
    bool mounted;       /* runtime QOM mount switch (default true when enabled) */
    unsigned focal_mm;  /* runtime focal length 10..1000 mm (default 50 mm) */
    bool powered, awake, req;
    bool rdy;           /* true = high (not ready), false = low (ready) */
    QEMUTimer *rdy_timer;
    Z8LensRdyCb rdy_cb;
    void *rdy_opaque;
    enum { Z8_LENS_IDLE, Z8_LENS_HEADER, Z8_LENS_DATA } phase;
    bool swap;
    uint8_t hdr[8];
    unsigned hdr_at;
    uint16_t code;
    unsigned len, at;
    unsigned dphase;
    uint8_t out[Z8_LENS_BLOCK_MAX], in[Z8_LENS_BLOCK_MAX];
    uint64_t frames, bad, headers;
    uint16_t last_cmd;
    unsigned named;
} Z8Lens;

/* Encode focal length (mm) into Nikon's 5mm * 2^(code/24) table byte. */
static uint8_t z8_lens_focal_code(unsigned mm)
{
    if (mm < 10) {
        mm = 10;
    }
    if (mm > 1000) {
        mm = 1000;
    }
    long c = lrint(24.0 * log2((double)mm / 5.0));
    if (c < 24) {
        c = 24;
    }
    if (c > 183) {
        c = 183;
    }
    return (uint8_t)c;
}

static void z8_lens_set_rdy(Z8Lens *l, bool high)
{
    if (l->rdy != high) {
        l->rdy = high;
        if (l->rdy_cb) {
            l->rdy_cb(l->rdy_opaque, high);
        }
    }
}

static void z8_lens_pulse(Z8Lens *l, int64_t ns)
{
    z8_lens_set_rdy(l, true);
    if (l->rdy_timer) {
        timer_mod(l->rdy_timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + ns);
    }
}

static void z8_lens_rdy_tick(void *opaque)
{
    Z8Lens *l = opaque;
    if (l->powered && l->mounted) {
        l->awake = true;
        z8_lens_set_rdy(l, false);
    }
}

static void z8_lens_reset(Z8Lens *l)
{
    l->awake = false;
    l->phase = Z8_LENS_IDLE;
    l->hdr_at = 0;
    if (l->rdy_timer) {
        timer_del(l->rdy_timer);
    }
    z8_lens_set_rdy(l, true);
}

static void z8_lens_update_power(Z8Lens *l, bool mcu_power_on, bool mcu_present)
{
    bool on = l->enabled && l->mounted && mcu_power_on && mcu_present;
    if (on != l->powered) {
        l->powered = on;
        if (l->named < 16) {
            l->named++;
            error_report("Z8_LENS: power %s (mounted=%u focal=%umm)",
                         on ? "on" : "off", l->mounted, l->focal_mm);
        }
        if (!on) {
            z8_lens_reset(l);
        }
    }
}

static void z8_lens_request(Z8Lens *l, bool req, bool mcu_power_on, bool mcu_present)
{
    if (!l->enabled || req == l->req) {
        return;
    }
    l->req = req;
    z8_lens_update_power(l, mcu_power_on, mcu_present);
    if (req && l->powered) {
        z8_lens_pulse(l, Z8_LENS_WAKE_NS);
    }
}

static void z8_lens_header_done(Z8Lens *l)
{
    uint8_t sum = 0;
    for (unsigned i = 0; i < 8; i++) {
        sum += l->hdr[i];
    }
    l->code = (uint16_t)(l->hdr[3] | (l->hdr[4] << 8));
    l->len = 2u * (unsigned)(l->hdr[5] | (l->hdr[6] << 8)) + 2u;
    if (l->hdr[0] != 0x55 || sum || l->len > Z8_LENS_BLOCK_MAX) {
        l->bad++;
        l->hdr_at = 0;
        return;
    }
    l->last_cmd = l->code;
    l->phase = Z8_LENS_IDLE;
    l->dphase = 0;
    l->headers++;
    z8_lens_pulse(l, Z8_LENS_PREP_NS);
}

static void z8_lens_prepare_data(Z8Lens *l, unsigned len)
{
    const Z8LensReply *r = NULL;
    for (size_t i = 0; i < ARRAY_SIZE(z8_lens_default_replies); i++) {
        if (z8_lens_default_replies[i].code == l->code) {
            r = &z8_lens_default_replies[i];
        }
    }
    for (unsigned i = 0; i < l->n_user; i++) {
        if (l->user[i].code == l->code) {
            r = &l->user[i];
        }
    }
    l->len = MIN(MAX(len, 2u), (unsigned)Z8_LENS_BLOCK_MAX);
    memset(l->in, 0, l->len);
    memset(l->out, 0, l->len);
    l->in[0] = 0x55;
    if (r) {
        memcpy(l->in + 1, r->bytes, MIN((unsigned)r->len, l->len - 2u));
    }
    /* Apply live focal_mm on 0x2870 lens data block unless user overrode it. */
    if (l->code == 0x2870 && l->len > 1 + 4 + 0x15) {
        bool user_override = false;
        for (unsigned i = 0; i < l->n_user; i++) {
            if (l->user[i].code == 0x2870) {
                user_override = true;
            }
        }
        if (!user_override) {
            l->in[1 + 4 + 0x10] = z8_lens_focal_code(l->focal_mm);
        }
    }
    uint8_t sum = 0;
    for (unsigned i = 0; i < l->len - 1; i++) {
        sum += l->in[i];
    }
    l->in[l->len - 1] = (uint8_t)(-sum);
    l->at = 0;
    l->dphase++;
    l->phase = Z8_LENS_DATA;
}

/* Clock one 16-bit full-duplex word (is_dma=false for 4-word header, true for data phase). */
static uint16_t z8_lens_clock_word(Z8Lens *l, bool is_dma, unsigned dma_units, uint16_t word)
{
    uint16_t back = 0;
    if (!l->enabled || !l->awake) {
        return 0;
    }
    if (!is_dma) {
        if (l->phase != Z8_LENS_HEADER) {
            l->phase = Z8_LENS_HEADER;
            l->hdr_at = 0;
            l->swap = (word & 0xff) != 0x55 && (word >> 8) == 0x55;
        }
        uint8_t lo = l->swap ? (uint8_t)(word >> 8) : (uint8_t)word;
        uint8_t hi = l->swap ? (uint8_t)word : (uint8_t)(word >> 8);
        if (l->hdr_at + 2 <= 8) {
            l->hdr[l->hdr_at++] = lo;
            l->hdr[l->hdr_at++] = hi;
        }
        if (l->hdr_at == 8) {
            z8_lens_header_done(l);
        }
        return 0;
    }
    if (l->phase != Z8_LENS_DATA) {
        z8_lens_prepare_data(l, 2u * dma_units);
    }
    uint8_t lo = l->swap ? (uint8_t)(word >> 8) : (uint8_t)word;
    uint8_t hi = l->swap ? (uint8_t)word : (uint8_t)(word >> 8);
    if (l->at + 1 < l->len) {
        l->out[l->at] = lo;
        l->out[l->at + 1] = hi;
        back = l->swap ? (uint16_t)((l->in[l->at] << 8) | l->in[l->at + 1])
                       : (uint16_t)(l->in[l->at] | (l->in[l->at + 1] << 8));
        l->at += 2;
    }
    if (l->at + 1 >= l->len) {
        l->frames++;
        l->phase = Z8_LENS_IDLE;
        z8_lens_pulse(l, Z8_LENS_DONE_NS);
    }
    return back;
}

static bool z8_lens_set_replies(Z8Lens *l, const char *spec, Error **errp)
{
    g_auto(GStrv) items = g_strsplit(spec ? spec : "", "+", -1);
    l->n_user = 0;
    for (char **it = items; *it; it++) {
        const char *hex;
        unsigned long code;
        if (!**it) {
            continue;
        }
        if (l->n_user == Z8_LENS_USER_MAX ||
            qemu_strtoul(*it, &hex, 0, &code) || *hex != ':' || code > 0xffff) {
            error_setg(errp, "lens-replies: '%s' must be <code>:<hex>", *it);
            return false;
        }
        Z8LensReply *r = &l->user[l->n_user++];
        memset(r, 0, sizeof(*r));
        r->code = (uint16_t)code;
        hex++;
        while (hex[0] && hex[1] && r->len < sizeof(r->bytes)) {
            char b[3] = { hex[0], hex[1], 0 };
            if (!g_ascii_isxdigit(b[0]) || !g_ascii_isxdigit(b[1])) {
                error_setg(errp, "lens-replies: '%s': invalid hex", *it);
                return false;
            }
            r->bytes[r->len++] = (uint8_t)strtoul(b, NULL, 16);
            hex += 2;
        }
    }
    return true;
}

static void z8_lens_init(Z8Lens *l, Z8LensRdyCb rdy_cb, void *rdy_opaque)
{
    if (!l->focal_mm) {
        l->focal_mm = 50;
    }
    l->rdy_cb = rdy_cb;
    l->rdy_opaque = rdy_opaque;
    l->rdy_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, z8_lens_rdy_tick, l);
    l->rdy = false;
    z8_lens_set_rdy(l, true);
    if (l->enabled) {
        z8_lens_update_power(l, true, true);
    }
}

static char *z8_lens_state_json(const Z8Lens *l)
{
    return g_strdup_printf(
        "{\"enabled\":%s,\"mounted\":%s,\"powered\":%s,\"awake\":%s,\"rdy\":%u,"
        "\"focal_mm\":%u,\"focal_code\":%u,\"headers\":%" PRIu64 ",\"frames\":%" PRIu64
        ",\"bad\":%" PRIu64 ",\"last_cmd\":\"0x%04x\",\"name\":\"10-1000mm f/1\"}",
        l->enabled ? "true" : "false",
        l->mounted ? "true" : "false",
        l->powered ? "true" : "false",
        l->awake ? "true" : "false",
        l->rdy ? 1u : 0u,
        l->focal_mm, z8_lens_focal_code(l->focal_mm),
        l->headers, l->frames, l->bad, l->last_cmd);
}

#endif /* HW_ARM_NIKON_Z8_LENS_H */
