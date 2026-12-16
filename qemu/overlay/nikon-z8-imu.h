/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Nikon Z8 body IMU (ICM-426xx compatible accel + gyro + 2048 B FIFO + timestamps).
 *
 * Ported from WonderLantern/z63-qemu patch 0050 (hw/arm/nikon-z63-imu.h) for
 * Z8 EXPEED 7 I2C bank 3 address 0x68, plus live tilt synchronization to Z8's
 * orientation register bank (0x1d) when orientation-fixture=on.
 *
 * Properties:
 *   -machine imu-model=on
 *   -machine imu-mg=x:y:z          (milligravity, default 0:0:1000)
 *   -machine imu-dps=x:y:z|sine    (millidegrees/s or synthetic sine motion)
 *   -machine imu-clock-ppm=<int>   (sensor ODR clock drift vs virtual clock)
 *   qom-get /machine imu-state     (JSON telemetry)
 */
#ifndef HW_ARM_NIKON_Z8_IMU_H
#define HW_ARM_NIKON_Z8_IMU_H

#include <inttypes.h>
#include <math.h>
#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
#include "qemu/timer.h"
#include "qemu/cutils.h"

#define Z8_IMU_BANK            3
#define Z8_IMU_ADDRESS         0x68
#define Z8_IMU_FIFO            2048
#define Z8_IMU_GYRO_START_NS   (30 * 1000 * 1000)

#define Z8_IMU_DEVICE_CONFIG     0x11
#define Z8_IMU_FIFO_CONFIG       0x16
#define Z8_IMU_TEMP_DATA1        0x1d
#define Z8_IMU_ACCEL_DATA_X1     0x1f
#define Z8_IMU_GYRO_DATA_X1      0x25
#define Z8_IMU_INT_STATUS        0x2d
#define Z8_IMU_FIFO_COUNTH       0x2e
#define Z8_IMU_FIFO_COUNTL       0x2f
#define Z8_IMU_FIFO_DATA         0x30
#define Z8_IMU_SIGNAL_PATH_RESET 0x4b
#define Z8_IMU_INTF_CONFIG0      0x4c
#define Z8_IMU_PWR_MGMT0         0x4e
#define Z8_IMU_GYRO_CONFIG0      0x4f
#define Z8_IMU_ACCEL_CONFIG0     0x50
#define Z8_IMU_TMST_CONFIG       0x54
#define Z8_IMU_FIFO_CONFIG1      0x5f
#define Z8_IMU_WHO_AM_I          0x75

typedef struct Z8Imu {
    bool enabled;
    uint8_t regs[8][128];
    unsigned bank_sel;
    uint8_t pointer;
    bool selected, receive, pointer_set;
    int32_t mg[3];
    bool mg_set;
    int32_t mdps[3];
    bool mdps_set;
    int32_t clock_ppm;
    uint64_t writes, reads;
    uint8_t fifo[Z8_IMU_FIFO];
    unsigned fifo_head, fifo_len;
    unsigned head_left;
    uint32_t fifo_key;
    int64_t next_ns;
    int64_t gyro_on_ns;
    uint64_t fifo_packets, fifo_dropped;
} Z8Imu;

static int64_t z8_imu_now(void)
{
    return qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
}

static int64_t z8_imu_sensor_ns(const Z8Imu *m, int64_t vns)
{
    return vns + (int64_t)(((double)vns * m->clock_ppm) / 1e6);
}

static int16_t z8_imu_clamp16(double v)
{
    if (v >= 32767.0) {
        return 32767;
    }
    if (v <= -32767.0) {
        return -32767;
    }
    return (int16_t)llround(v);
}

static bool z8_imu_accel_on(const Z8Imu *m)
{
    return (m->regs[0][Z8_IMU_PWR_MGMT0] & 0x03) >= 2;
}

static bool z8_imu_gyro_on(const Z8Imu *m)
{
    return ((m->regs[0][Z8_IMU_PWR_MGMT0] >> 2) & 0x03) >= 2;
}

static double z8_imu_accel_fs_mg(const Z8Imu *m)
{
    static const double fs[8] = { 16000, 8000, 4000, 2000, 2000, 2000, 2000, 2000 };
    return fs[(m->regs[0][Z8_IMU_ACCEL_CONFIG0] >> 5) & 7];
}

static double z8_imu_gyro_fs_mdps(const Z8Imu *m)
{
    static const double fs[8] = {
        2000000, 1000000, 500000, 250000, 125000, 62500, 31250, 15625
    };
    return fs[(m->regs[0][Z8_IMU_GYRO_CONFIG0] >> 5) & 7];
}

static int64_t z8_imu_odr_period_ns(unsigned code)
{
    switch (code & 0x0f) {
    case 1:  return 31250;       /* 32 kHz */
    case 2:  return 62500;       /* 16 kHz */
    case 3:  return 125000;      /* 8 kHz */
    case 4:  return 250000;      /* 4 kHz */
    case 5:  return 500000;      /* 2 kHz */
    case 6:  return 1000000;     /* 1 kHz */
    case 7:  return 5000000;     /* 200 Hz */
    case 8:  return 10000000;    /* 100 Hz */
    case 9:  return 20000000;    /* 50 Hz */
    case 10: return 40000000;    /* 25 Hz */
    case 11: return 80000000;    /* 12.5 Hz */
    case 15: return 2000000;     /* 500 Hz */
    default: return 1000000;
    }
}

static void z8_imu_put16(uint8_t *p, int16_t v, bool big_endian)
{
    uint16_t u = (uint16_t)v;
    if (big_endian) {
        p[0] = (uint8_t)(u >> 8);
        p[1] = (uint8_t)u;
    } else {
        p[0] = (uint8_t)u;
        p[1] = (uint8_t)(u >> 8);
    }
}

static void z8_imu_sample_at(const Z8Imu *m, int64_t vns, int16_t accel[3], int16_t gyro[3])
{
    double afs = z8_imu_accel_fs_mg(m);
    double gfs = z8_imu_gyro_fs_mdps(m);
    double t = (double)vns / 1e9;
    bool g_ready = z8_imu_gyro_on(m) && (vns - m->gyro_on_ns >= Z8_IMU_GYRO_START_NS);

    for (unsigned i = 0; i < 3; i++) {
        if (z8_imu_accel_on(m)) {
            accel[i] = z8_imu_clamp16((double)m->mg[i] * 32768.0 / afs);
        } else {
            accel[i] = (int16_t)-32768;
        }
        if (!g_ready) {
            gyro[i] = (int16_t)-32768;
        } else {
            double mdps;
            if (m->mdps_set) {
                mdps = (double)m->mdps[i];
            } else if (i == 0) {
                mdps = 20000.0 * sin(2.0 * M_PI * 1.3 * t);
            } else if (i == 1) {
                mdps = 12000.0 * sin(2.0 * M_PI * 0.7 * t);
            } else {
                mdps = 6000.0 * sin(2.0 * M_PI * 2.9 * t) + 500.0;
            }
            gyro[i] = z8_imu_clamp16(mdps * 32768.0 / gfs);
        }
    }
}

static void z8_imu_fill(Z8Imu *m)
{
    bool be = (m->regs[0][Z8_IMU_INTF_CONFIG0] & 0x10) != 0;
    int16_t accel[3], gyro[3];
    z8_imu_sample_at(m, z8_imu_now(), accel, gyro);
    z8_imu_put16(&m->regs[0][Z8_IMU_TEMP_DATA1], 0, be); /* 25 C */
    for (unsigned i = 0; i < 3; i++) {
        z8_imu_put16(&m->regs[0][Z8_IMU_ACCEL_DATA_X1 + i * 2], accel[i], be);
        z8_imu_put16(&m->regs[0][Z8_IMU_GYRO_DATA_X1 + i * 2], gyro[i], be);
    }
}

static unsigned z8_imu_packet_bytes(uint8_t hdr)
{
    return (hdr & 0x60) == 0x60 ? 16u : 8u;
}

static void z8_imu_fifo_flush(Z8Imu *m)
{
    m->fifo_head = 0;
    m->fifo_len = 0;
    m->head_left = 0;
    m->next_ns = 0;
    m->regs[0][Z8_IMU_INT_STATUS] &= ~0x02u;
}

static void z8_imu_fifo_push(Z8Imu *m, const uint8_t *pkt, unsigned n)
{
    unsigned mode = (m->regs[0][Z8_IMU_FIFO_CONFIG] >> 6) & 3;
    if (mode == 0 || n > Z8_IMU_FIFO) {
        return;
    }
    if (m->fifo_len + n > Z8_IMU_FIFO) {
        if (mode == 2 || mode == 3) {
            m->regs[0][Z8_IMU_INT_STATUS] |= 0x02u;
            m->fifo_dropped++;
            return; /* stop-on-full */
        }
        /* stream mode: drop oldest complete packets */
        while (m->fifo_len + n > Z8_IMU_FIFO && m->fifo_len > 0) {
            unsigned drop = m->head_left ? m->head_left : z8_imu_packet_bytes(m->fifo[m->fifo_head]);
            if (drop > m->fifo_len) {
                drop = m->fifo_len;
            }
            m->fifo_head = (m->fifo_head + drop) % Z8_IMU_FIFO;
            m->fifo_len -= drop;
            m->head_left = 0;
            m->fifo_dropped++;
        }
        m->regs[0][Z8_IMU_INT_STATUS] |= 0x02u;
    }
    unsigned tail = (m->fifo_head + m->fifo_len) % Z8_IMU_FIFO;
    for (unsigned i = 0; i < n; i++) {
        m->fifo[(tail + i) % Z8_IMU_FIFO] = pkt[i];
    }
    m->fifo_len += n;
    m->fifo_packets++;
}

static void z8_imu_fifo_advance(Z8Imu *m)
{
    unsigned mode = (m->regs[0][Z8_IMU_FIFO_CONFIG] >> 6) & 3;
    unsigned fcfg1 = m->regs[0][Z8_IMU_FIFO_CONFIG1];
    bool want_a = (fcfg1 & 0x01) && z8_imu_accel_on(m);
    bool want_g = (fcfg1 & 0x02) && z8_imu_gyro_on(m);
    if (mode == 0 || (!want_a && !want_g)) {
        m->next_ns = 0;
        return;
    }
    int64_t period = INT64_MAX;
    if (want_a) {
        period = MIN(period, z8_imu_odr_period_ns(m->regs[0][Z8_IMU_ACCEL_CONFIG0]));
    }
    if (want_g) {
        period = MIN(period, z8_imu_odr_period_ns(m->regs[0][Z8_IMU_GYRO_CONFIG0]));
    }
    if (period <= 0 || period == INT64_MAX) {
        return;
    }
    uint32_t key = ((uint32_t)mode << 24) | ((uint32_t)fcfg1 << 16) |
                   ((uint32_t)m->regs[0][Z8_IMU_ACCEL_CONFIG0] << 8) |
                   (uint32_t)m->regs[0][Z8_IMU_GYRO_CONFIG0];
    int64_t now = z8_imu_now();
    if (!m->next_ns || m->fifo_key != key) {
        m->fifo_key = key;
        m->next_ns = now + period;
        return;
    }
    bool be = (m->regs[0][Z8_IMU_INTF_CONFIG0] & 0x10) != 0;
    bool tmst_16us = (m->regs[0][Z8_IMU_TMST_CONFIG] & 0x08) != 0;
    unsigned max_steps = 256;
    if (now - m->next_ns > period * (int64_t)max_steps) {
        m->next_ns = now - period * (int64_t)max_steps;
    }
    while (m->next_ns <= now && max_steps--) {
        int16_t a[3], g[3];
        z8_imu_sample_at(m, m->next_ns, a, g);
        uint8_t pkt[16];
        memset(pkt, 0, sizeof(pkt));
        if (want_a && want_g) {
            pkt[0] = 0x68;
            for (unsigned i = 0; i < 3; i++) {
                z8_imu_put16(pkt + 1 + i * 2, a[i], be);
                z8_imu_put16(pkt + 7 + i * 2, g[i], be);
            }
            pkt[13] = 0; /* temp */
            int64_t sns = z8_imu_sensor_ns(m, m->next_ns);
            uint16_t ts = (uint16_t)((sns / (tmst_16us ? 16000 : 1000)) & 0xffff);
            z8_imu_put16(pkt + 14, (int16_t)ts, be);
            z8_imu_fifo_push(m, pkt, 16);
        } else if (want_a) {
            pkt[0] = 0x40;
            for (unsigned i = 0; i < 3; i++) {
                z8_imu_put16(pkt + 1 + i * 2, a[i], be);
            }
            pkt[7] = 0;
            z8_imu_fifo_push(m, pkt, 8);
        } else {
            pkt[0] = 0x20;
            for (unsigned i = 0; i < 3; i++) {
                z8_imu_put16(pkt + 1 + i * 2, g[i], be);
            }
            pkt[7] = 0;
            z8_imu_fifo_push(m, pkt, 8);
        }
        m->next_ns += period;
    }
}

static void z8_imu_reset_bank0(Z8Imu *m)
{
    memset(m->regs, 0, sizeof(m->regs));
    m->bank_sel = 0;
    m->regs[0][Z8_IMU_INTF_CONFIG0] = 0x30;
    m->regs[0][Z8_IMU_GYRO_CONFIG0] = 0x06;
    m->regs[0][Z8_IMU_ACCEL_CONFIG0] = 0x06;
    m->regs[0][Z8_IMU_TMST_CONFIG] = 0x23;
    m->regs[0][Z8_IMU_WHO_AM_I] = 0x47; /* ICM-42688-P */
    z8_imu_fifo_flush(m);
}

static void z8_imu_latch_count(Z8Imu *m)
{
    bool count_be = (m->regs[0][Z8_IMU_INTF_CONFIG0] & 0x20) != 0;
    bool in_records = (m->regs[0][Z8_IMU_INTF_CONFIG0] & 0x40) != 0;
    unsigned fcfg1 = m->regs[0][Z8_IMU_FIFO_CONFIG1];
    unsigned pkt_sz = ((fcfg1 & 0x03) == 0x03) ? 16u : 8u;
    uint16_t val = (uint16_t)(in_records ? (m->fifo_len / pkt_sz) : m->fifo_len);
    z8_imu_put16(&m->regs[0][Z8_IMU_FIFO_COUNTH], (int16_t)val, count_be);
}

static void z8_imu_write_byte(Z8Imu *m, uint8_t byte)
{
    if (!m->pointer_set) {
        m->pointer = byte & 0x7f;
        m->pointer_set = true;
        return;
    }
    if (m->pointer == 0x76) {
        m->bank_sel = byte & 7;
        m->writes++;
        return;
    }
    bool gyro_was = z8_imu_gyro_on(m);
    m->regs[m->bank_sel][m->pointer] = byte;
    if (m->bank_sel == 0) {
        switch (m->pointer) {
        case Z8_IMU_DEVICE_CONFIG:
            if (byte & 1) {
                z8_imu_reset_bank0(m);
                m->regs[0][Z8_IMU_DEVICE_CONFIG] = 0;
            }
            break;
        case Z8_IMU_SIGNAL_PATH_RESET:
            if (byte & 0x02) {
                z8_imu_fifo_flush(m);
            }
            m->regs[0][Z8_IMU_SIGNAL_PATH_RESET] = 0;
            break;
        case Z8_IMU_FIFO_CONFIG:
            if ((byte >> 6) == 0) {
                z8_imu_fifo_flush(m);
            }
            break;
        case Z8_IMU_PWR_MGMT0:
            if (!gyro_was && z8_imu_gyro_on(m)) {
                m->gyro_on_ns = z8_imu_now();
            }
            break;
        }
    }
    m->pointer = (m->pointer + 1) & 0x7f;
    m->writes++;
}

static uint8_t z8_imu_read_byte(Z8Imu *m)
{
    if (m->bank_sel == 0 && m->pointer == Z8_IMU_FIFO_DATA) {
        uint8_t out = 0xff;
        if (m->fifo_len) {
            if (!m->head_left) {
                m->head_left = z8_imu_packet_bytes(m->fifo[m->fifo_head]);
            }
            out = m->fifo[m->fifo_head];
            m->fifo_head = (m->fifo_head + 1) % Z8_IMU_FIFO;
            m->fifo_len--;
            m->head_left--;
        }
        m->reads++;
        return out;
    }
    uint8_t out = m->regs[m->bank_sel][m->pointer];
    if (m->bank_sel == 0 && m->pointer == Z8_IMU_INT_STATUS) {
        m->regs[0][Z8_IMU_INT_STATUS] = 0;
    }
    m->pointer = (m->pointer + 1) & 0x7f;
    m->reads++;
    return out;
}

static bool z8_imu_parse3(const char *text, int64_t lo, int64_t hi,
                          const char *what, int32_t out[3], Error **errp)
{
    g_auto(GStrv) parts = g_strsplit_set(text ? text : "", ":,", -1);
    int64_t v[3];
    if (g_strv_length(parts) != 3) {
        error_setg(errp, "%s wants x:y:z", what);
        return false;
    }
    for (unsigned i = 0; i < 3; i++) {
        if (qemu_strtoi64(parts[i], NULL, 0, &v[i]) || v[i] < lo || v[i] > hi) {
            error_setg(errp, "%s: '%s' out of range [%" PRId64 "..%" PRId64 "]",
                       what, parts[i], lo, hi);
            return false;
        }
    }
    for (unsigned i = 0; i < 3; i++) {
        out[i] = (int32_t)v[i];
    }
    return true;
}

static bool z8_imu_set_mg(Z8Imu *m, const char *text, Error **errp)
{
    if (!z8_imu_parse3(text, -16000, 16000, "imu-mg", m->mg, errp)) {
        return false;
    }
    m->mg_set = true;
    z8_imu_fill(m);
    return true;
}

static bool z8_imu_set_dps(Z8Imu *m, const char *text, Error **errp)
{
    if (text && !strcmp(text, "sine")) {
        m->mdps_set = false;
        return true;
    }
    if (!z8_imu_parse3(text, -2000000, 2000000, "imu-dps", m->mdps, errp)) {
        return false;
    }
    m->mdps_set = true;
    return true;
}

static void z8_imu_init(Z8Imu *m)
{
    z8_imu_reset_bank0(m);
    m->regs[0][Z8_IMU_INT_STATUS] = 0;
    if (!m->mg_set) {
        m->mg[0] = 0;
        m->mg[1] = 0;
        m->mg[2] = 1000;
    }
    z8_imu_fill(m);
}

static char *z8_imu_state_json(const Z8Imu *m)
{
    return g_strdup_printf(
        "{\"enabled\":%s,\"bank\":%u,\"mg\":[%d,%d,%d],\"dps_mode\":\"%s\","
        "\"mdps\":[%d,%d,%d],\"clock_ppm\":%d,\"pwr_mgmt0\":%u,"
        "\"fifo_len\":%u,\"fifo_packets\":%" PRIu64 ",\"fifo_dropped\":%" PRIu64 ","
        "\"reads\":%" PRIu64 ",\"writes\":%" PRIu64 "}",
        m->enabled ? "true" : "false",
        m->bank_sel, m->mg[0], m->mg[1], m->mg[2],
        m->mdps_set ? "const" : "sine",
        m->mdps[0], m->mdps[1], m->mdps[2], m->clock_ppm,
        m->regs[0][Z8_IMU_PWR_MGMT0],
        m->fifo_len, m->fifo_packets, m->fifo_dropped,
        m->reads, m->writes);
}

#endif /* HW_ARM_NIKON_Z8_IMU_H */
