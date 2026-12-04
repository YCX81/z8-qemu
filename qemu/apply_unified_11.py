# SPDX-License-Identifier: GPL-2.0-or-later
"""Apply Step 1-3 Unified Nikon Z8 QEMU 11.1.1 overlays onto a prepared QEMU 11.1.1 tree.

Integrates:
  - Step 1: scanout-live v2 (LCD + Top-LCD), eye-gpio/eye-peer (GPIO44/INTID 68/I2C 0x38),
    CFexpress cold-reset hotplug, TX16 ring/SFX, CPU-RAM 45MP JPEG admission,
    Wave5 YUVJ420P & 16-aligned coded height fix, icount_set_warp_inhibit,
    and nikon-z8-bringup machine alias (inheriting nikon-z8-full-lab).
  - Step 2 (WonderLantern/z63-qemu EXPEED 7 peripherals):
    0058 STM32 configurable sysclk + TIM10 throttle, 0050 ICM-426xx body IMU,
    0057 synthetic Z-mount lens peer, 0046 device-mode DWC3 USB + USB/IP server.
  - Step 3: Dynamic Bayer live seqlock shm/file hot-swap.
"""
from __future__ import annotations

from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
OVERLAY_DIR = HERE / "overlay"
OVERLAY_HEADERS = (
    "nikon-z8-scanout-live.h",
    "nikon-z8-dynamic-bayer.h",
    "nikon-z8-imu.h",
    "nikon-z8-lens.h",
    "nikon-z8-dwc3.h",
    "nikon-z8-usb.h",
    "nikon-z8-usbhost.h",
)


def replace_once(text: str, old: str, new: str, label: str) -> str:
    if new in text:
        return text
    cnt = text.count(old)
    if cnt != 1:
        raise RuntimeError(f"Patch anchor '{label}' expected 1 match, got {cnt}:\n{old[:180]}")
    return text.replace(old, new, 1)


def patch_icount_warp_inhibit(source: Path) -> None:
    icount_h = source / "include/exec/icount.h"
    ih = icount_h.read_text()
    if "icount_set_warp_inhibit" not in ih:
        ih = replace_once(
            ih,
            "void icount_start_warp_timer(void);\n",
            "void icount_start_warp_timer(void);\nvoid icount_set_warp_inhibit(bool inhibit);\n",
            "icount.h warp inhibit",
        )
        icount_h.write_text(ih)

    icount_c = source / "accel/tcg/icount-common.c"
    ic = icount_c.read_text()
    if "icount_set_warp_inhibit" not in ic:
        helper = (
            "static bool icount_warp_inhibited;\n\n"
            "void icount_set_warp_inhibit(bool inhibit)\n"
            "{\n"
            "    icount_warp_inhibited = inhibit;\n"
            "}\n\n"
        )
        ic = replace_once(
            ic,
            "void icount_start_warp_timer(void)\n{\n",
            helper + "void icount_start_warp_timer(void)\n{\n    if (icount_warp_inhibited) {\n        return;\n    }\n",
            "icount-common.c warp inhibit",
        )
        icount_c.write_text(ic)


def patch_stm32_tim10_throttle(source: Path) -> None:
    """Port z63-qemu patch 0058 TIM10 CC throttle to stm32f2xx_timer.c."""
    p = source / "hw/timer/stm32f2xx_timer.c"
    text = p.read_text()
    if "Z8_TIM10_DEFAULT_CC_MIN_NS" in text:
        return
    helper = """#define Z8_TIM10_DEFAULT_CC_MIN_NS 1000000

static int64_t stm32f2xx_timer_cc_min_ns(STM32F2XXTimerState *s)
{
    static int64_t global_min_ns = -1;
    static int64_t tim10_min_ns = -1;

    if (global_min_ns < 0) {
        const char *env = getenv("Z8_TIM_CC_MIN_NS");
        long long v = env && *env ? strtoll(env, NULL, 0) : 0;
        global_min_ns = v >= STM32F2XX_CC_MIN_NS ? (int64_t)v : STM32F2XX_CC_MIN_NS;
    }
    if (tim10_min_ns < 0) {
        const char *env = getenv("Z8_TIM10_CC_MIN_NS");
        long long v = env && *env ? strtoll(env, NULL, 0) : 0;
        tim10_min_ns = v >= STM32F2XX_CC_MIN_NS ? (int64_t)v : Z8_TIM10_DEFAULT_CC_MIN_NS;
    }
    g_autofree char *path = object_get_canonical_path(OBJECT(s));
    if (path && (g_str_has_suffix(path, "/z8-mcu-tim10") ||
                 g_str_has_suffix(path, "/tim10"))) {
        return tim10_min_ns;
    }
    return global_min_ns;
}

static void stm32f2xx_timer_set_cc_alarm(STM32F2XXTimerState *s)"""
    text = replace_once(
        text,
        "static void stm32f2xx_timer_set_cc_alarm(STM32F2XXTimerState *s)",
        helper,
        "stm32f2xx_timer.c helper",
    )
    text = replace_once(
        text,
        "        int64_t at = stm32f2xx_ticks_to_ns(s, now_t + best);\n\n"
        "        if (at - s->cc_seen_ns < STM32F2XX_CC_MIN_NS) {",
        "        int64_t at = stm32f2xx_ticks_to_ns(s, now_t + best);\n"
        "        int64_t min_ns = stm32f2xx_timer_cc_min_ns(s);\n\n"
        "        if (at - s->cc_seen_ns < min_ns) {",
        "stm32f2xx_timer.c min_ns check",
    )
    text = replace_once(
        text,
        "            at = s->cc_seen_ns + STM32F2XX_CC_MIN_NS;",
        "            at = s->cc_seen_ns + min_ns;",
        "stm32f2xx_timer.c min_ns clamp",
    )
    p.write_text(text)


def patch_stm32_sysclk(hw_arm: Path) -> None:
    """Port z63-qemu patch 0058 configurable Z8_MCU_SYSCLK_HZ clock override."""
    p = hw_arm / "nikon-z8-stm32.h"
    text = p.read_text()
    if "z8_stm32_sysclk_hz(" in text:
        return
    helper = """#define Z8_STM32_SYSCLK_HZ     180000000ULL
static uint64_t z8_stm32_sysclk_hz(void)
{
    static uint64_t cached = 0;
    if (!cached) {
        const char *env = getenv("Z8_MCU_SYSCLK_HZ");
        unsigned long long v = env && *env ? strtoull(env, NULL, 0) : 0;
        cached = (v >= 1000000ULL && v <= 240000000ULL) ? (uint64_t)v : Z8_STM32_SYSCLK_HZ;
    }
    return cached;
}"""
    text = replace_once(text, "#define Z8_STM32_SYSCLK_HZ     180000000ULL", helper, "stm32 sysclk helper")
    text = replace_once(
        text,
        "    clock_update_hz(m->sysclk, stopped ? 0 : Z8_STM32_SYSCLK_HZ);",
        "    clock_update_hz(m->sysclk, stopped ? 0 : z8_stm32_sysclk_hz());",
        "stm32 stop clock update",
    )
    text = replace_once(
        text,
        "    clock_set_hz(m->sysclk, Z8_STM32_SYSCLK_HZ);",
        "    clock_set_hz(m->sysclk, z8_stm32_sysclk_hz());",
        "stm32 init clock set",
    )
    p.write_text(text)


def patch_pcie_hotplug(hw_arm: Path) -> None:
    """Upgrade nikon-z8-pcie.h with link gating and NVMe endpoint cold-reset on pull."""
    p = hw_arm / "nikon-z8-pcie.h"
    text = p.read_text()
    if "z8_cfexpress_set_present(" in text:
        return
    text = replace_once(
        text,
        "    bool endpoint = pci_find_device(bus, pci_bus_num(bus), PCI_DEVFN(0, 0));",
        "    bool endpoint = !s->cfexpress_card_out &&\n"
        "                    pci_find_device(bus, pci_bus_num(bus), PCI_DEVFN(0, 0));",
        "pcie link gate",
    )
    hotplug_fn = """static void z8_cfexpress_set_present(NikonZ8State *s, bool present)
{
    PCIBus *bus = &PCI_BRIDGE(z8_pcie_root(s))->sec_bus;
    PCIDevice *ep = pci_find_device(bus, pci_bus_num(bus), PCI_DEVFN(0, 0));
    if (present == !s->cfexpress_card_out) {
        return;
    }
    s->cfexpress_events++;
    if (!present) {
        s->cfexpress_card_out = true;
        if (ep) {
            device_cold_reset(DEVICE(ep));
        }
    } else {
        s->cfexpress_card_out = false;
    }
    s->pcie_link_status_reads = 0;
    fprintf(stderr, "Z8_CFEXPRESS %s endpoint=%u event=%" PRIu64 "\\n",
            present ? "inserted" : "removed", ep != NULL, s->cfexpress_events);
}

static uint64_t z8_pcie_dbi_read("""
    text = replace_once(text, "static uint64_t z8_pcie_dbi_read(", hotplug_fn, "pcie cold-reset fn")
    p.write_text(text)


def patch_audio_tx16(hw_arm: Path) -> None:
    """Add narrow-16 TX16 ring (192000 B) and finite SFX (4800/9600/19200/28800 B) to nikon-z8-audio-tx.h."""
    p = hw_arm / "nikon-z8-audio-tx.h"
    text = p.read_text()
    if "serial5_tx16_sfx_bytes" in text:
        return
    sfx_fn = """#define Z8_AUDIO_TX_BUDGET (16u * 1024u * 1024u)

static bool serial5_tx16_sfx_bytes(unsigned bytes)
{
    return bytes == 4800 || bytes == 9600 || bytes == 19200 || bytes == 28800;
}"""
    text = replace_once(text, "#define Z8_AUDIO_TX_BUDGET (16u * 1024u * 1024u)", sfx_fn, "audio tx16 sfx helper")
    old_req = """    bool paired=(s->serial5_config[0][0]&2)!=0;
    int lanes[2]={-1,-1};uint64_t addresses[2]={0};unsigned lengths[2]={0};
    for (unsigned ch=0;ch<24;ch++) {
        uint32_t *r=s->peripheral24[ch];
        if(!(r[0]&0x80000000) || r[6]!=(paired?0x0e20013c:0x0e200104)) { continue; }
        unsigned request=(r[0]>>24)&0x3f;
        if(request!=27 && !(paired && request==28)) { return -1; }
        unsigned lane=request-27,length=((r[0]&0xffff)+1)*4;uint64_t source;
        if(lanes[lane]>=0 || (r[0]&0x40ff0000) || (r[1]&0x70000) ||
            (r[1]&~0x001f0000u)!=0x29e00000 || (r[2]&~0x404u) || r[3] ||
            !(s->peripheral_global[ch/8]&0x80000000) || (r[4]&3) ||
            !pdma_ram_address(s,0,r[4],length,&source)) { return -1; }
        lanes[lane]=ch;addresses[lane]=source;lengths[lane]=length;
    }
    unsigned lane=paired?s->serial5_tx_drain_phase:0;
    if(lanes[lane]<0) { return -1; }"""
    new_req = """    bool paired = (s->serial5_config[0][0] & 2) != 0;
    bool narrow16 = !paired && (s->serial5_tx16_ring_model || s->serial5_tx16_sfx_model);
    int lanes[2] = { -1, -1 }; uint64_t addresses[2] = { 0 }; unsigned lengths[2] = { 0 };
    for (unsigned ch = 0; ch < 24; ch++) {
        uint32_t *r = s->peripheral24[ch];
        if (!(r[0] & 0x80000000) || r[6] != ((paired || narrow16) ? 0x0e20013c : 0x0e200104)) { continue; }
        unsigned request = (r[0] >> 24) & 0x3f;
        if (request != 27 && !((paired || narrow16) && request == 28)) { return -1; }
        unsigned lane = request - 27, length = ((r[0] & 0xffff) + 1) * 4; uint64_t source;
        bool tx16_ok = (s->serial5_tx16_ring_model && length == 192000) ||
                       (s->serial5_tx16_sfx_model && request == 27 && serial5_tx16_sfx_bytes(length));
        if (lanes[lane] >= 0 || (narrow16 && !tx16_ok) || (r[0] & 0x40ff0000) || (r[1] & 0x70000) ||
            (r[1] & ~0x001f0000u) != 0x29e00000 || (r[2] & ~0x404u) || r[3] ||
            !(s->peripheral_global[ch / 8] & 0x80000000) || (r[4] & 3) ||
            !pdma_ram_address(s, 0, r[4], length, &source)) { return -1; }
        lanes[lane] = ch; addresses[lane] = source; lengths[lane] = length;
    }
    bool sfx = narrow16 && s->serial5_tx16_sfx_model && lanes[0] >= 0 && serial5_tx16_sfx_bytes(lengths[0]);
    if (sfx && lanes[1] >= 0) { return -1; }
    unsigned lane = sfx ? 0 : ((paired || narrow16) ? s->serial5_tx_drain_phase : 0);
    if (lanes[lane] < 0) { return -1; }"""
    text = replace_once(text, old_req, new_req, "audio tx16 drain request")
    text = replace_once(
        text,
        "    bool paired=(s->serial5_config[0][0]&2)!=0;\n"
        "    pdma_progress(s, channel, 0);\n"
        "    if(paired) { s->serial5_tx_drain_phase^=1;s->serial5_tx_drain_prefilled=true; }",
        "    bool paired = (s->serial5_config[0][0] & 2) != 0;\n"
        "    bool sfx = !paired && s->serial5_tx16_sfx_model && serial5_tx16_sfx_bytes(bytes);\n"
        "    if (sfx) { s->serial5_tx16_sfx_jobs++; }\n"
        "    else if (!paired && s->serial5_tx16_ring_model) { s->serial5_tx16_ring_jobs++; }\n"
        "    pdma_progress(s, channel, 0);\n"
        "    if (!sfx && (paired || s->serial5_tx16_ring_model)) { s->serial5_tx_drain_phase ^= 1; s->serial5_tx_drain_prefilled = true; }",
        "audio tx16 phase tracking",
    )
    p.write_text(text)


def patch_wave5_decode_fixes(hw_arm: Path) -> None:
    """Apply HANDOVER.zh-CN.md §3.4 fixes: AV_PIX_FMT_YUVJ420P and 16-aligned coded height."""
    dec = hw_arm / "nikon-wave5-decode.h"
    dt = dec.read_text()
    if "AV_PIX_FMT_YUVJ420P" not in dt:
        dt = replace_once(
            dt,
            "d->scratch->format!=AV_PIX_FMT_YUV420P ||",
            "(d->scratch->format!=AV_PIX_FMT_YUV420P && d->scratch->format!=AV_PIX_FMT_YUVJ420P) ||",
            "wave5 decode YUVJ420P",
        )
        dec.write_text(dt)

    w5 = hw_arm / "nikon-z8-wave5.h"
    wt = w5.read_text()
    if "coded_height_align" not in wt:
        wt = replace_once(
            wt,
            "            r[WL_W5_REG(0x14c)]=(i->width<<16)|i->height;",
            "            NikonZ8State *z8s = d->owner;\n"
            "            unsigned rep_h = (z8s && z8s->wave5_coded_height_align) ? ((i->height + 15u) & ~15u) : i->height;\n"
            "            r[WL_W5_REG(0x14c)] = (i->width << 16) | rep_h;",
            "wave5 16-aligned height",
        )
        w5.write_text(wt)


def patch_toplcd_live_hook(hw_arm: Path) -> None:
    """Wire toplcd-live shared-memory publishing inside nikon-z8-toplcd.h & nikon-z8-mcu.h."""
    tp = hw_arm / "nikon-z8-toplcd.h"
    tt = tp.read_text()
    if "live_shm" not in tt:
        tt = replace_once(
            tt,
            "    QEMUTimer *ready_timer;\n",
            "    QEMUTimer *ready_timer;\n    NikonScanoutLive *live_shm;\n",
            "toplcd struct live_shm",
        )
        tt = replace_once(
            tt,
            "static void z8_toplcd_publish(Z8TopLcd *t) { t->dirty=false; }",
            "static void z8_toplcd_publish(Z8TopLcd *t)\n"
            "{\n"
            "    t->dirty = false;\n"
            "    if (t->live_shm) {\n"
            "        nikon_toplcd_live_publish(t->live_shm, t->mem, t->disp, t->packets,\n"
            "                                  qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));\n"
            "    }\n"
            "}",
            "toplcd publish live",
        )
        tp.write_text(tt)

    mp = hw_arm / "nikon-z8-mcu.h"
    mt = mp.read_text()
    if "panel.live_shm = &s->toplcd_live;" not in mt:
        mt = replace_once(
            mt,
            "    z8_toplcd_init(&m->panel,NULL,&m->chip.gpio[0],1);",
            "    z8_toplcd_init(&m->panel,NULL,&m->chip.gpio[0],1);\n"
            "    m->panel.live_shm = &s->toplcd_live;",
            "mcu wire toplcd live_shm",
        )
        mp.write_text(mt)


def patch_board_c(hw_arm: Path) -> None:
    """Wire all Step 1 + Step 2 + Step 3 overlays cleanly into nikon-z8-lab.c."""
    p = hw_arm / "nikon-z8-lab.c"
    text = p.read_text()
    if "/* Z8_UNIFIED_11_OVERLAY_WIRED */" in text:
        return

    # 1. Include our overlay headers right after nikon-z8-raw-pixels.h
    text = replace_once(
        text,
        '#include "nikon-z8-raw-pixels.h"\n',
        '#include "nikon-z8-raw-pixels.h"\n'
        '/* Z8_UNIFIED_11_OVERLAY_WIRED */\n'
        '#include "nikon-z8-scanout-live.h"\n'
        '#include "nikon-z8-dynamic-bayer.h"\n'
        '#include "nikon-z8-imu.h"\n'
        '#include "nikon-z8-lens.h"\n'
        '#include "nikon-z8-usb.h"\n'
        '#include "nikon-z8-usbhost.h"\n',
        "board includes",
    )

    # 2. Add state fields to NikonZ8State right after engine1548_scanout_height
    text = replace_once(
        text,
        "    uint32_t engine1548_scanout_width, engine1548_scanout_height;\n",
        "    uint32_t engine1548_scanout_width, engine1548_scanout_height;\n"
        "    NikonScanoutLive scanout_live;\n"
        "    NikonScanoutLive toplcd_live;\n"
        "    NikonBayerLive bayer_live;\n"
        "    bool serial5_tx16_ring_model, serial5_tx16_sfx_model;\n"
        "    uint64_t serial5_tx16_ring_jobs, serial5_tx16_sfx_jobs;\n"
        "    bool engine15e2_cpu_ram_source_model;\n"
        "    uint64_t engine15e2_cpu_ram_jobs;\n"
        "    bool wave5_coded_height_align;\n"
        "    uint64_t cfexpress_events;\n"
        "    Z8Imu imu;\n"
        "    Z8Lens lens;\n"
        "    qemu_irq lens_rdy_irq;\n"
        "    QEMUTimer *lens_serial_timer;\n"
        "    Z8Usb usb;\n"
        "    Z8UsbHost *usbhost;\n"
        "    char *usbip;\n"
        "    bool usb_dwc3_model, usb_cable, usb_cable_set;\n"
        "    uint32_t usb_vbus_port, usb_vbus_bit;\n",
        "board state fields",
    )

    # 3. Eye GPIO fields right after capture_gpio_irq[2]
    text = replace_once(
        text,
        "    qemu_irq capture_gpio_irq[2];",
        "    qemu_irq capture_gpio_irq[2];\n"
        "    qemu_irq eye_gpio_irq;\n"
        "    bool eye_gpio_enabled, eye_gpio_level, eye_peer_model;\n"
        "    uint8_t eye_peer_regs[256];\n"
        "    uint64_t eye_gpio_edges, eye_gpio_acks, eye_peer_monitors, eye_peer_writes;",
        "eye gpio fields",
    )

    # 4. scanout-live publish right before qemu_console_update in engine1548_scanout_fetch
    text = replace_once(
        text,
        "    qemu_console_update(s->engine1548_console, 0, 0, width, height);",
        "    nikon_scanout_live_publish(&s->scanout_live, surface, width, height,\n"
        "                               s->engine1548_scanout_frames, s->engine1548_video_frames,\n"
        "                               qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),\n"
        "                               s->engine1548_last_frame_has_video,\n"
        "                               engine1548_scanout_active(s),\n"
        "                               s->eye_gpio_enabled, !s->eye_gpio_level);\n"
        "    qemu_console_update(s->engine1548_console, 0, 0, width, height);",
        "scanout-live publish",
    )

    # 5. Dynamic Bayer refresh right before nikon_raw_pixels_yuv & secondary sensor reads
    text = replace_once(
        text,
        "    uint8_t *yuv = nikon_raw_pixels_yuv(s->raw_pixels, width, height, stride, true);",
        "    nikon_bayer_live_refresh(&s->bayer_live, &s->raw_pixels);\n"
        "    uint8_t *yuv = nikon_raw_pixels_yuv(s->raw_pixels, width, height, stride, true);",
        "dynamic bayer refresh yuv",
    )
    text = replace_once(
        text,
        "    const NikonRawPixels *input=s->raw_pixels;",
        "    nikon_bayer_live_refresh(&s->bayer_live, &s->raw_pixels);\n"
        "    const NikonRawPixels *input=s->raw_pixels;",
        "dynamic bayer refresh capture",
    )

    # 6. Eye peer + IMU I2C ch3 (0x38 & 0x68) right before orientation_transfer
    i2c_peers = """static bool eye_peer_transfer(NikonZ8State *s, unsigned ch)
{
    uint32_t *r = s->i2c[ch];
    unsigned n = s->i2c_tx_count[ch];
    if (r[0] & 1) { return false; }
    if (!n) {
        s->i2c_monitor[ch] = true;
        s->eye_peer_monitors++;
        r[4] |= 0x10;
        return true;
    }
    unsigned start = s->i2c_tx[ch][0];
    if (n < 2 || n > 6 || !((start == 0x40 && n == 2) ||
        (start == 0x41 && (n == 2 || n == 4)) ||
        (start == 0x43 && n == 2) || (start == 0x4a && n == 6) ||
        (start == 0x53 && n == 3))) { return false; }
    for (unsigned i = 1; i < n; i++) { s->eye_peer_regs[start + i - 1] = s->i2c_tx[ch][i]; }
    s->eye_peer_writes++;
    s->i2c_tx_count[ch] = 0;
    r[4] |= 1;
    return true;
}

static bool imu_i2c_transfer(NikonZ8State *s, unsigned ch)
{
    uint32_t *r = s->i2c[ch];
    Z8Imu *m = &s->imu;
    if ((r[0] & 0x21) == 0x20 && !s->i2c_tx_count[ch]) {
        s->i2c_monitor[ch] = true;
        r[4] |= 0x10;
        return true;
    }
    z8_imu_fifo_advance(m);
    if (r[0] & 1) {
        unsigned n = r[5];
        if (!n || n > 16 || s->i2c_rx_count[ch]) { return false; }
        z8_imu_fill(m);
        if (m->bank_sel == 0 && (m->pointer == Z8_IMU_FIFO_COUNTH || m->pointer == Z8_IMU_FIFO_COUNTL)) {
            z8_imu_latch_count(m);
        }
        for (unsigned i = 0; i < n; i++) {
            s->i2c_rx[ch][i] = z8_imu_read_byte(m);
        }
        s->i2c_rx_count[ch] = n;
        s->i2c_rx_head[ch] = 0;
        r[5] = 0;
    } else {
        unsigned n = s->i2c_tx_count[ch];
        if (!n) { return false; }
        m->pointer_set = false;
        for (unsigned i = 0; i < n; i++) {
            z8_imu_write_byte(m, s->i2c_tx[ch][i]);
        }
        s->i2c_tx_count[ch] = 0;
    }
    r[4] |= 1;
    return true;
}

static void z8_imu_sync_orientation(NikonZ8State *s)
{
    /* Mirror imu-mg tilt onto Z8's 0x1d orientation sensor registers (12-bit +/-2g). */
    if (!s->orientation_fixture) { return; }
    for (unsigned axis = 0; axis < 3; axis++) {
        int32_t raw = (s->imu.mg[axis] * 1024) / 1000;
        if (raw > 2047) { raw = 2047; }
        if (raw < -2048) { raw = -2048; }
        uint16_t u = (uint16_t)(raw << 4);
        s->orientation_regs[1 + axis * 2] = (uint8_t)(u >> 8);
        s->orientation_regs[2 + axis * 2] = (uint8_t)(u & 0xf0);
    }
}

static bool orientation_transfer(NikonZ8State *s, unsigned ch)"""
    text = replace_once(text, "static bool orientation_transfer(NikonZ8State *s, unsigned ch)", i2c_peers, "i2c eye+imu peers")

    text = replace_once(
        text,
        "    if (((s->orientation_fixture && ch == 3 && s->i2c[ch][2] == 0x1d) ||\n"
        "         (zr_orientation_enabled(s) && ch == 3 && s->i2c[ch][2] == 0x68) ||\n"
        "         (zr_lcd_control_enabled(s) && ch == 0 && s->i2c[ch][2] == 0x11)) &&",
        "    if (((s->orientation_fixture && ch == 3 && s->i2c[ch][2] == 0x1d) ||\n"
        "         ((s->imu.enabled || zr_orientation_enabled(s)) && ch == 3 && s->i2c[ch][2] == 0x68) ||\n"
        "         (s->eye_peer_model && ch == 3 && s->i2c[ch][2] == 0x38) ||\n"
        "         (zr_lcd_control_enabled(s) && ch == 0 && s->i2c[ch][2] == 0x11)) &&",
        "i2c read allow imu+eye",
    )
    text = replace_once(
        text,
        "        if (value > ((r[0] & 4) ? 0x7f : 0x3ff) ||\n"
        "            (((r[0] & 0x23) == 0x23) &&\n"
        "             !(s->orientation_fixture && ch == 3 && value == 0x1d) &&\n"
        "             !(zr_orientation_enabled(s) && ch == 3 && value == 0x68))) {",
        "        if (value > ((r[0] & 4) ? 0x7f : 0x3ff) ||\n"
        "            (((r[0] & 0x23) == 0x23) &&\n"
        "             !(s->orientation_fixture && ch == 3 && value == 0x1d) &&\n"
        "             !((s->imu.enabled || zr_orientation_enabled(s)) && ch == 3 && value == 0x68))) {",
        "i2c write allow imu rx",
    )
    text = replace_once(
        text,
        "            } else if (zr_orientation_enabled(s) && ch == 3 && value == 0x68) {\n"
        "                if (!zr_orientation_transfer(s, ch)) {\n"
        "                    return false;\n"
        "                }\n"
        "            } else if (r[0] & 0x20) {",
        "            } else if (s->imu.enabled && ch == 3 && value == 0x68) {\n"
        "                if (!imu_i2c_transfer(s, ch)) {\n"
        "                    return false;\n"
        "                }\n"
        "            } else if (zr_orientation_enabled(s) && ch == 3 && value == 0x68) {\n"
        "                if (!zr_orientation_transfer(s, ch)) {\n"
        "                    return false;\n"
        "                }\n"
        "            } else if (s->eye_peer_model && ch == 3 && value == 0x38) {\n"
        "                if (!eye_peer_transfer(s, ch)) {\n"
        "                    return false;\n"
        "                }\n"
        "            } else if (r[0] & 0x20) {",
        "i2c write dispatch imu+eye",
    )

    # 7. Synthetic Z-mount Lens serial ch3 clocking right before serial8_write_peer_schedule
    lens_serial_code = """static void z8_lens_rdy_cb(void *opaque, bool high)
{
    NikonZ8State *s = opaque;
    /* EXT_INT_10: IRQ bank1 bit1 (0x02), INTID 65 (falling-edge active-low ready). */
    if (!high && (s->gpio_irq_config[1][6] & 0x02)) {
        s->gpio_irq_config[1][2] |= 0x02;
    }
    if (s->lens_rdy_irq) {
        qemu_set_irq(s->lens_rdy_irq, s->lens.enabled &&
                     !!(s->gpio_irq_config[1][2] & ~s->gpio_irq_config[1][0] & 0x02));
    }
}

static void z8_lens_serial_tick(void *opaque)
{
    NikonZ8State *s = opaque;
    if (!s->lens.enabled || !s->lens.awake) { return; }
    unsigned ch = Z8_LENS_SIO;
    Z8SerialTransfer *t = &s->serial_transfer[ch];
    if (t->linked && t->queued) {
        unsigned budget = 256;
        while (t->linked && t->queued && budget--) {
            uint16_t out = t->tx_fifo[t->head];
            uint16_t in = z8_lens_clock_word(&s->lens, true, t->units, out);
            uint8_t bytes[2] = { (uint8_t)(in & 0xff), (uint8_t)(in >> 8) };
            address_space_write(&address_space_memory, t->dst + 2 * t->received,
                                MEMTXATTRS_UNSPECIFIED, bytes, 2);
            t->head = (t->head + 1) % ARRAY_SIZE(t->tx_fifo);
            t->queued--;
            t->received++;
            pdma_progress(s, t->rxch, t->units - t->received);
            if (!serial_refill(s, ch)) { break; }
        }
        return;
    }
    Z8SerialPIO *p = &s->serial_pio[ch];
    while (p->active && p->tx_queued && p->rx_queued < ARRAY_SIZE(p->rx)) {
        uint16_t out = p->tx[p->tx_head];
        p->tx_head = (p->tx_head + 1) % ARRAY_SIZE(p->tx);
        p->tx_queued--;
        uint16_t in = z8_lens_clock_word(&s->lens, false, 0, out);
        p->rx[(p->rx_head + p->rx_queued) % ARRAY_SIZE(p->rx)] = in;
        p->rx_queued++;
        p->clocked++;
        serial_pio_update(s, ch);
    }
}

static void z8_lens_serial_schedule(NikonZ8State *s, unsigned ch)
{
    if (ch == Z8_LENS_SIO && s->lens.enabled && s->lens_serial_timer &&
        !timer_pending(s->lens_serial_timer)) {
        timer_mod(s->lens_serial_timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 1000);
    }
}

static void serial8_write_peer_schedule(NikonZ8State *s, unsigned ch)"""
    text = replace_once(text, "static void serial8_write_peer_schedule(NikonZ8State *s, unsigned ch)", lens_serial_code, "lens serial helper")
    text = replace_once(
        text,
        "    serial8_write_peer_schedule(s, ch);",
        "    serial8_write_peer_schedule(s, ch);\n    z8_lens_serial_schedule(s, ch);",
        "lens serial schedule hook",
    )

    # 9. CPU-RAM 45MP JPEG admission in engine15e2
    text = replace_once(
        text,
        "static unsigned engine15e2_source_chroma_divisor(NikonZ8State *s,int owner)\n"
        "{ return owner>=4 && owner<=6 ? s->video_preview_sub[owner-4] : 1; }",
        "static bool engine15e2_cpu_ram_candidate(NikonZ8State *s, unsigned b)\n"
        "{\n"
        "    if (!s->engine15e2_cpu_ram_source_model) { return false; }\n"
        "    const uint32_t *c = s->engine15e2_config[b];\n"
        "    if (c[0] != 0x31 && c[0] != 0x32) { return false; }\n"
        "    unsigned w = c[0x418 / 4], h = c[0x41c / 4], stride = c[0x410 / 4];\n"
        "    if (!w || !h || (w & 1) || stride < w || stride > 16384 || c[0x414 / 4] != stride) { return false; }\n"
        "    uint64_t plane = (uint64_t)stride * h;\n"
        "    uint64_t uv_plane = (c[0] == 0x32) ? (plane / 2) : plane;\n"
        "    uint64_t y = (uint64_t)c[0x430 / 4] << 4, uv = (uint64_t)c[0x434 / 4] << 4;\n"
        "    if (!plane || plane > 64 * MiB) { return false; }\n"
        "    return dma_ram_range(s, y, plane) && dma_ram_range(s, uv, uv_plane) &&\n"
        "           !graphics_spans_overlap(y, plane, uv, uv_plane);\n"
        "}\n\n"
        "static unsigned engine15e2_source_chroma_divisor(NikonZ8State *s,int owner)\n"
        "{ return owner>=4 && owner<=6 ? s->video_preview_sub[owner-4] : 1; }",
        "cpu-ram jpeg candidate helper",
    )
    text = replace_once(
        text,
        "    return engine15e2_liveview_source(s, b) || owner >= 0 || (s->engine151_capture_jobs &&",
        "    return engine15e2_liveview_source(s, b) || owner >= 0 || engine15e2_cpu_ram_candidate(s, b) || (s->engine151_capture_jobs &&",
        "cpu-ram jpeg source ready",
    )
    text = replace_once(
        text,
        "    } else { s->engine15e2_jpeg_consumed_job = s->engine151_capture_jobs; }",
        "    } else if (capture_owner < 0 && s->engine15e2_cpu_ram_source_model && engine15e2_cpu_ram_candidate(s, b)) {\n"
        "        s->engine15e2_cpu_ram_jobs++;\n"
        "    } else { s->engine15e2_jpeg_consumed_job = s->engine151_capture_jobs; }",
        "cpu-ram jpeg job counter",
    )

    # 10. Eye GPIO + Lens GPIO + USB VBUS GPIO in syscon read/write and IRQ update
    eye_gpio_helpers = """static void eye_gpio_update(NikonZ8State *s)
{
    if (s->eye_gpio_irq) {
        qemu_set_irq(s->eye_gpio_irq, s->eye_gpio_enabled &&
            !!(s->gpio_irq_config[1][2] & ~s->gpio_irq_config[1][0] & 0x10));
    }
    if (s->lens_rdy_irq) {
        qemu_set_irq(s->lens_rdy_irq, s->lens.enabled &&
            !!(s->gpio_irq_config[1][2] & ~s->gpio_irq_config[1][0] & 0x02));
    }
}

static bool get_eye_peer_model(Object *obj, Error **errp)
{ return NIKON_Z8_LAB(obj)->eye_peer_model; }

static void set_eye_peer_model(Object *obj, bool value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    if (s->eye_gpio_irq) { error_setg(errp, "eye-peer-model immutable after realization"); return; }
    s->eye_peer_model = value;
    if (value) {
        s->eye_gpio_enabled = true;
        s->eye_gpio_level = true; /* active-low GPIO44: 1=far (Rear LCD), 0=near (EVF) */
    }
}

static void set_eye_gpio_input(Object *obj, const char *value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    if (!s->bootstrap_fixtures || !s->eye_gpio_irq || !value ||
        strlen(value) != 1 || (value[0] != '0' && value[0] != '1')) {
        error_setg(errp, "eye-gpio-input requires realized bootstrap and 0/1");
        return;
    }
    bool next = value[0] == '1';
    bool old = s->eye_gpio_enabled ? s->eye_gpio_level :
               !!(s->syscon[0x100c / 4] & 0x2000);
    s->eye_gpio_enabled = true;
    s->eye_gpio_level = next;
    if (next != old && !!(s->gpio_irq_config[1][5] & 0x10) == next &&
        (s->gpio_irq_config[1][6] & 0x10)) {
        s->gpio_irq_config[1][2] |= 0x10;
        s->eye_gpio_edges++;
    }
    fprintf(stderr, "Z8_EYE_INPUT ns=%" PRId64 " old=%u level=%u matched=%" PRIu64
        " mask=%x polarity=%x type=%x pending=%x\\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), old, next, s->eye_gpio_edges,
        s->gpio_irq_config[1][0], s->gpio_irq_config[1][5],
        s->gpio_irq_config[1][6], s->gpio_irq_config[1][2]);
    eye_gpio_update(s);
}

static char *get_eye_gpio_state(Object *obj, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    return g_strdup_printf("{\\"enabled\\":%s,\\"level\\":%u,\\"edges\\":%" PRIu64
        ",\\"acks\\":%" PRIu64 ",\\"mask\\":%u,\\"polarity\\":%u,\\"type\\":%u,"
        "\\"pending\\":%u,\\"peer_model\\":%s,\\"peer_writes\\":%" PRIu64 "}",
        s->eye_gpio_enabled ? "true" : "false", s->eye_gpio_level,
        s->eye_gpio_edges, s->eye_gpio_acks, s->gpio_irq_config[1][0],
        s->gpio_irq_config[1][5], s->gpio_irq_config[1][6], s->gpio_irq_config[1][2],
        s->eye_peer_model ? "true" : "false", s->eye_peer_writes);
}

static void capture_gpio_update(NikonZ8State *s)"""
    text = replace_once(text, "static void capture_gpio_update(NikonZ8State *s)", eye_gpio_helpers, "eye gpio helpers")

    text = replace_once(
        text,
        "        return z8_mcu_gpio_read(s,addr,s->syscon[(addr - 0x0d150000) / 4]);",
        "        uint32_t value = z8_mcu_gpio_read(s, addr, s->syscon[(addr - 0x0d150000) / 4]);\n"
        "        if (s->eye_gpio_enabled && addr == 0x0d15100c) {\n"
        "            value = (value & ~0x2000u) | (s->eye_gpio_level ? 0x2000u : 0);\n"
        "        }\n"
        "        if (s->lens.enabled && addr == 0x0d15100c) {\n"
        "            value = (value & ~(1u << Z8_LENS_RDY_BIT)) | ((uint32_t)s->lens.rdy << Z8_LENS_RDY_BIT);\n"
        "        }\n"
        "        if (s->usb.enabled && addr == (0x0d151000u + s->usb_vbus_port * 4u)) {\n"
        "            value = (value & ~(1u << s->usb_vbus_bit)) | ((uint32_t)s->usb_cable << s->usb_vbus_bit);\n"
        "        }\n"
        "        return value;",
        "syscon gpio read overlay",
    )
    text = replace_once(
        text,
        "        value=z8_mcu_gpio_write(s,addr,value);\n"
        "        s->syscon[(addr - 0x0d150000) / 4] = value;",
        "        value = z8_mcu_gpio_write(s, addr, value);\n"
        "        s->syscon[(addr - 0x0d150000) / 4] = value;\n"
        "        if (s->lens.enabled && addr == 0x0d151210) {\n"
        "            bool req = (value & (1u << Z8_LENS_REQ_BIT)) != 0;\n"
        "            bool mcu_pwr = !s->native_mcu || (s->native_mcu->chip.gpio[1].odr & 1) || (s->native_mcu->chip.gpio[0].odr & (1u << 9));\n"
        "            bool mcu_pres = !s->native_mcu || !(z8_stm32_gpio_idr(&s->native_mcu->chip.gpio[6]) & 1);\n"
        "            z8_lens_request(&s->lens, req, mcu_pwr, mcu_pres);\n"
        "        }",
        "syscon gpio write lens req",
    )
    text = replace_once(
        text,
        "            s->gpio_irq_config[(addr >> 12) & 1][2] &= ~value;",
        "            if (s->eye_gpio_enabled && ((addr >> 12) & 1)) {\n"
        "                s->eye_gpio_acks += !!(s->gpio_irq_config[1][2] & value & 0x10);\n"
        "            }\n"
        "            s->gpio_irq_config[(addr >> 12) & 1][2] &= ~value;",
        "eye gpio w1c ack",
    )
    text = replace_once(
        text,
        "        capture_gpio_update(s);\n        ccomp_gpio_update(s);",
        "        eye_gpio_update(s);\n        capture_gpio_update(s);\n        ccomp_gpio_update(s);",
        "eye gpio update call",
    )

    # 11. Initialize all new subsystems inside nikon_z8_init
    text = replace_once(
        text,
        "static void nikon_z8_init(MachineState *machine)\n{\n    NikonZ8State *s = NIKON_Z8_LAB(machine);\n",
        "static void nikon_z8_init(MachineState *machine)\n{\n    NikonZ8State *s = NIKON_Z8_LAB(machine);\n"
        "    s->scanout_live.fd = -1;\n"
        "    s->toplcd_live.fd = -1;\n"
        "    s->bayer_live.fd = -1;\n"
        "    if (!s->usb_vbus_port && !s->usb_vbus_bit) {\n"
        "        s->usb_vbus_port = 14;\n"
        "        s->usb_vbus_bit = 10;\n"
        "    }\n",
        "nikon_z8_init pre-setup",
    )
    init_block = """    z8_pcie_init(s, mem, gic);
    s->eye_gpio_irq = qdev_get_gpio_in(gic, 68 - 32);
    s->lens_rdy_irq = qdev_get_gpio_in(gic, 65 - 32);
    if (s->imu.enabled) {
        z8_imu_init(&s->imu);
        z8_imu_sync_orientation(s);
    }
    if (s->lens.enabled) {
        s->lens_serial_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, z8_lens_serial_tick, s);
        z8_lens_init(&s->lens, z8_lens_rdy_cb, s);
    }
    if (s->usb_dwc3_model || (s->usbip && s->usbip[0])) {
        z8_usb_init(OBJECT(machine), mem, &s->usb,
                    qdev_get_gpio_in(gic, 108), qdev_get_gpio_in(gic, 109));
        s->usbhost = g_new0(Z8UsbHost, 1);
        z8_usbhost_init(s->usbhost, s->usb.ctl, s->usbip, &error_fatal);
        if (!s->usb_cable_set && s->usbip && s->usbip[0]) {
            s->usb_cable = true;
        }
    }"""
    text = replace_once(text, "    z8_pcie_init(s, mem, gic);", init_block, "nikon_z8_init devices")

    # 12. Upgrade cfexpress-card-present setter to call z8_cfexpress_set_present when realized
    text = replace_once(
        text,
        "static void set_cfexpress_card_present(Object *obj, bool value, Error **errp)\n"
        "{\n"
        "    NikonZ8State *s = NIKON_Z8_LAB(obj);\n"
        "    if ((s->image_ram.ram || s->image_ram.rom_device) && !s->pcie_dbi_model) {\n"
        "        error_setg(errp, \"cfexpress-card-present requires pcie-dbi-model\");\n"
        "        return;\n"
        "    }\n"
        "    s->cfexpress_card_out = !value;\n"
        "}",
        "static void set_cfexpress_card_present(Object *obj, bool value, Error **errp)\n"
        "{\n"
        "    NikonZ8State *s = NIKON_Z8_LAB(obj);\n"
        "    if ((s->image_ram.ram || s->image_ram.rom_device) && !s->pcie_dbi_model) {\n"
        "        error_setg(errp, \"cfexpress-card-present requires pcie-dbi-model\");\n"
        "        return;\n"
        "    }\n"
        "    if (s->pcie_dbi_host) {\n"
        "        z8_cfexpress_set_present(s, value);\n"
        "    } else {\n"
        "        s->cfexpress_card_out = !value;\n"
        "    }\n"
        "}",
        "cfexpress cold-reset setter",
    )

    # 13. Add QOM property getters/setters right before nikon_z8_class_init
    qom_helpers = """
static char *get_scanout_live(Object *obj, Error **errp)
{ return g_strdup(NIKON_Z8_LAB(obj)->scanout_live.path ? NIKON_Z8_LAB(obj)->scanout_live.path : ""); }
static void set_scanout_live(Object *obj, const char *value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    nikon_scanout_live_close(&s->scanout_live);
    g_free(s->scanout_live.path);
    s->scanout_live.path = (value && value[0]) ? g_strdup(value) : NULL;
    s->scanout_live.failed = false; s->scanout_live.fd = -1;
}

static char *get_toplcd_live(Object *obj, Error **errp)
{ return g_strdup(NIKON_Z8_LAB(obj)->toplcd_live.path ? NIKON_Z8_LAB(obj)->toplcd_live.path : ""); }
static void set_toplcd_live(Object *obj, const char *value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    nikon_scanout_live_close(&s->toplcd_live);
    g_free(s->toplcd_live.path);
    s->toplcd_live.path = (value && value[0]) ? g_strdup(value) : NULL;
    s->toplcd_live.failed = false; s->toplcd_live.fd = -1;
}

static char *get_bayer_live(Object *obj, Error **errp)
{ return g_strdup(NIKON_Z8_LAB(obj)->bayer_live.shm_path ? NIKON_Z8_LAB(obj)->bayer_live.shm_path : ""); }
static void set_bayer_live(Object *obj, const char *value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    nikon_bayer_live_close(&s->bayer_live);
    g_free(s->bayer_live.shm_path);
    s->bayer_live.shm_path = (value && value[0]) ? g_strdup(value) : NULL;
    s->bayer_live.last_seq = 0; s->bayer_live.failed = false; s->bayer_live.fd = -1;
}
static void set_bayer_live_file(Object *obj, const char *value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    if (nikon_bayer_live_load_file(&s->bayer_live, value, &s->raw_pixels, errp)) {
        for (unsigned ch = 0; ch < 3; ch++) {
            g_free(s->raw_pipeline_cache[ch]);
            s->raw_pipeline_cache[ch] = NULL;
        }
    }
}
static char *get_bayer_live_state(Object *obj, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    return nikon_bayer_live_state_json(&s->bayer_live, s->raw_pixels);
}

static bool get_serial5_tx16_ring_model(Object *obj, Error **errp)
{ return NIKON_Z8_LAB(obj)->serial5_tx16_ring_model; }
static void set_serial5_tx16_ring_model(Object *obj, bool value, Error **errp)
{ NIKON_Z8_LAB(obj)->serial5_tx16_ring_model = value; }
static bool get_serial5_tx16_sfx_model(Object *obj, Error **errp)
{ return NIKON_Z8_LAB(obj)->serial5_tx16_sfx_model; }
static void set_serial5_tx16_sfx_model(Object *obj, bool value, Error **errp)
{ NIKON_Z8_LAB(obj)->serial5_tx16_sfx_model = value; }
static char *get_serial5_tx16_state(Object *obj, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    return g_strdup_printf("{\\"ring_model\\":%s,\\"sfx_model\\":%s,\\"ring_jobs\\":%" PRIu64 ",\\"sfx_jobs\\":%" PRIu64 "}",
        s->serial5_tx16_ring_model ? "true" : "false", s->serial5_tx16_sfx_model ? "true" : "false",
        s->serial5_tx16_ring_jobs, s->serial5_tx16_sfx_jobs);
}

static bool get_engine15e2_cpu_ram_source_model(Object *obj, Error **errp)
{ return NIKON_Z8_LAB(obj)->engine15e2_cpu_ram_source_model; }
static void set_engine15e2_cpu_ram_source_model(Object *obj, bool value, Error **errp)
{ NIKON_Z8_LAB(obj)->engine15e2_cpu_ram_source_model = value; }
static char *get_engine15e2_cpu_ram_state(Object *obj, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    return g_strdup_printf("{\\"enabled\\":%s,\\"jobs\\":%" PRIu64 "}",
        s->engine15e2_cpu_ram_source_model ? "true" : "false", s->engine15e2_cpu_ram_jobs);
}

static bool get_wave5_coded_height_align(Object *obj, Error **errp)
{ return NIKON_Z8_LAB(obj)->wave5_coded_height_align; }
static void set_wave5_coded_height_align(Object *obj, bool value, Error **errp)
{ NIKON_Z8_LAB(obj)->wave5_coded_height_align = value; }

static bool get_imu_model(Object *obj, Error **errp) { return NIKON_Z8_LAB(obj)->imu.enabled; }
static void set_imu_model(Object *obj, bool value, Error **errp) { NIKON_Z8_LAB(obj)->imu.enabled = value; }
static char *get_imu_mg(Object *obj, Error **errp)
{
    Z8Imu *m = &NIKON_Z8_LAB(obj)->imu;
    return g_strdup_printf("%d:%d:%d", m->mg[0], m->mg[1], m->mg[2]);
}
static void set_imu_mg(Object *obj, const char *value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    if (z8_imu_set_mg(&s->imu, value, errp)) { z8_imu_sync_orientation(s); }
}
static char *get_imu_dps(Object *obj, Error **errp)
{
    Z8Imu *m = &NIKON_Z8_LAB(obj)->imu;
    return m->mdps_set ? g_strdup_printf("%d:%d:%d", m->mdps[0], m->mdps[1], m->mdps[2]) : g_strdup("sine");
}
static void set_imu_dps(Object *obj, const char *value, Error **errp)
{ z8_imu_set_dps(&NIKON_Z8_LAB(obj)->imu, value, errp); }
static char *get_imu_clock_ppm(Object *obj, Error **errp)
{ return g_strdup_printf("%d", NIKON_Z8_LAB(obj)->imu.clock_ppm); }
static void set_imu_clock_ppm(Object *obj, const char *value, Error **errp)
{
    int64_t v = 0;
    if (qemu_strtoi64(value ? value : "", NULL, 0, &v) || v < -50000 || v > 50000) {
        error_setg(errp, "imu-clock-ppm must be in -50000..50000"); return;
    }
    NIKON_Z8_LAB(obj)->imu.clock_ppm = (int32_t)v;
}
static char *get_imu_state(Object *obj, Error **errp)
{ return z8_imu_state_json(&NIKON_Z8_LAB(obj)->imu); }

static bool get_lens_model(Object *obj, Error **errp) { return NIKON_Z8_LAB(obj)->lens.enabled; }
static void set_lens_model(Object *obj, bool value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    s->lens.enabled = value;
    if (value && !s->lens.focal_mm) { s->lens.mounted = true; s->lens.focal_mm = 50; }
}
static bool get_lens_mounted(Object *obj, Error **errp) { return NIKON_Z8_LAB(obj)->lens.mounted; }
static void set_lens_mounted(Object *obj, bool value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    s->lens.mounted = value;
    if (s->lens.enabled) { z8_lens_update_power(&s->lens, true, true); }
}
static char *get_lens_focal_mm(Object *obj, Error **errp)
{ return g_strdup_printf("%u", NIKON_Z8_LAB(obj)->lens.focal_mm ? NIKON_Z8_LAB(obj)->lens.focal_mm : 50u); }
static void set_lens_focal_mm(Object *obj, const char *value, Error **errp)
{
    unsigned long v = 0;
    if (qemu_strtoul(value ? value : "", NULL, 0, &v) || v < 10 || v > 1000) {
        error_setg(errp, "lens-focal-mm must be in 10..1000"); return;
    }
    NIKON_Z8_LAB(obj)->lens.focal_mm = (unsigned)v;
}
static void set_lens_replies(Object *obj, const char *value, Error **errp)
{ z8_lens_set_replies(&NIKON_Z8_LAB(obj)->lens, value, errp); }
static char *get_lens_state(Object *obj, Error **errp)
{ return z8_lens_state_json(&NIKON_Z8_LAB(obj)->lens); }

static bool get_usb_dwc3_model(Object *obj, Error **errp) { return NIKON_Z8_LAB(obj)->usb_dwc3_model; }
static void set_usb_dwc3_model(Object *obj, bool value, Error **errp) { NIKON_Z8_LAB(obj)->usb_dwc3_model = value; }
static char *get_usbip(Object *obj, Error **errp)
{ return g_strdup(NIKON_Z8_LAB(obj)->usbip ? NIKON_Z8_LAB(obj)->usbip : ""); }
static void set_usbip(Object *obj, const char *value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    g_free(s->usbip);
    s->usbip = (value && value[0]) ? g_strdup(value) : NULL;
}
static bool get_usb_cable(Object *obj, Error **errp) { return NIKON_Z8_LAB(obj)->usb_cable; }
static void set_usb_cable(Object *obj, bool value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    s->usb_cable = value;
    s->usb_cable_set = true;
}
static char *get_usb_vbus_gpio(Object *obj, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    return g_strdup_printf("%u:%u", s->usb_vbus_port, s->usb_vbus_bit);
}
static void set_usb_vbus_gpio(Object *obj, const char *value, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    unsigned port = 0, bit = 0;
    if (!value || sscanf(value, "%u:%u", &port, &bit) != 2 || port > 31 || bit > 31) {
        error_setg(errp, "usb-vbus-gpio expects port:bit (0..31:0..31)"); return;
    }
    s->usb_vbus_port = port; s->usb_vbus_bit = bit;
}
static char *get_usb_state(Object *obj, Error **errp)
{
    NikonZ8State *s = NIKON_Z8_LAB(obj);
    bool on_bus = s->usb.ctl ? s->usb.ctl->on_bus : false;
    bool ready = s->usbhost ? s->usbhost->ready : false;
    bool desc_valid = s->usbhost ? s->usbhost->desc_valid : false;
    uint16_t vid = (s->usbhost && desc_valid) ? lduw_le_p(s->usbhost->dev_desc + 8) : 0;
    uint16_t pid = (s->usbhost && desc_valid) ? lduw_le_p(s->usbhost->dev_desc + 10) : 0;
    uint64_t submits = s->usbhost ? s->usbhost->submits : 0;
    return g_strdup_printf(
        "{\\"enabled\\":%s,\\"usbip\\":\\"%s\\",\\"cable\\":%s,\\"on_bus\\":%s,"
        "\\"ready\\":%s,\\"enumerated\\":%s,\\"vid\\":\\"0x%04x\\",\\"pid\\":\\"0x%04x\\","
        "\\"submits\\":%" PRIu64 ",\\"vbus_gpio\\":\\"%u:%u\\",\\"phy_accesses\\":%" PRIu64 ",\\"assist_accesses\\":%" PRIu64 "}",
        s->usb.enabled ? "true" : "false", s->usbip ? s->usbip : "",
        s->usb_cable ? "true" : "false", on_bus ? "true" : "false",
        ready ? "true" : "false", desc_valid ? "true" : "false",
        vid, pid, submits, s->usb_vbus_port, s->usb_vbus_bit,
        s->usb.phy_accesses, s->usb.assist_accesses);
}

static void nikon_z8_class_init(ObjectClass *oc, const void *data)"""
    text = replace_once(text, "static void nikon_z8_class_init(ObjectClass *oc, const void *data)", qom_helpers, "qom helpers")

    # 14. Register all new QOM properties right after capture-gpio-state
    prop_anchor = '    object_class_property_add_str(oc, "capture-gpio-state", get_capture_gpio_state, NULL);'
    new_props = prop_anchor + """
    object_class_property_add_str(oc, "scanout-live", get_scanout_live, set_scanout_live);
    object_class_property_add_str(oc, "toplcd-live", get_toplcd_live, set_toplcd_live);
    object_class_property_add_str(oc, "bayer-live", get_bayer_live, set_bayer_live);
    object_class_property_add_str(oc, "bayer-live-file", NULL, set_bayer_live_file);
    object_class_property_add_str(oc, "bayer-live-state", get_bayer_live_state, NULL);
    object_class_property_add_str(oc, "eye-gpio-input", NULL, set_eye_gpio_input);
    object_class_property_add_str(oc, "eye-gpio-state", get_eye_gpio_state, NULL);
    object_class_property_add_bool(oc, "eye-peer-model", get_eye_peer_model, set_eye_peer_model);
    object_class_property_add_bool(oc, "cfexpress-card", get_cfexpress_card_present, set_cfexpress_card_present);
    object_class_property_add_bool(oc, "serial5-tx16-ring-model", get_serial5_tx16_ring_model, set_serial5_tx16_ring_model);
    object_class_property_add_bool(oc, "serial5-tx16-sfx-model", get_serial5_tx16_sfx_model, set_serial5_tx16_sfx_model);
    object_class_property_add_str(oc, "serial5-tx16-state", get_serial5_tx16_state, NULL);
    object_class_property_add_bool(oc, "engine15e2-cpu-ram-source-model", get_engine15e2_cpu_ram_source_model, set_engine15e2_cpu_ram_source_model);
    object_class_property_add_str(oc, "engine15e2-cpu-ram-state", get_engine15e2_cpu_ram_state, NULL);
    object_class_property_add_bool(oc, "wave5-coded-height-align", get_wave5_coded_height_align, set_wave5_coded_height_align);
    object_class_property_add_bool(oc, "imu-model", get_imu_model, set_imu_model);
    object_class_property_add_str(oc, "imu-mg", get_imu_mg, set_imu_mg);
    object_class_property_add_str(oc, "imu-dps", get_imu_dps, set_imu_dps);
    object_class_property_add_str(oc, "imu-clock-ppm", get_imu_clock_ppm, set_imu_clock_ppm);
    object_class_property_add_str(oc, "imu-state", get_imu_state, NULL);
    object_class_property_add_bool(oc, "lens-model", get_lens_model, set_lens_model);
    object_class_property_add_bool(oc, "lens-mounted", get_lens_mounted, set_lens_mounted);
    object_class_property_add_str(oc, "lens-focal-mm", get_lens_focal_mm, set_lens_focal_mm);
    object_class_property_add_str(oc, "lens-replies", NULL, set_lens_replies);
    object_class_property_add_str(oc, "lens-state", get_lens_state, NULL);
    object_class_property_add_bool(oc, "usb-dwc3-model", get_usb_dwc3_model, set_usb_dwc3_model);
    object_class_property_add_str(oc, "usbip", get_usbip, set_usbip);
    object_class_property_add_bool(oc, "usb-cable", get_usb_cable, set_usb_cable);
    object_class_property_add_str(oc, "usb-vbus-gpio", get_usb_vbus_gpio, set_usb_vbus_gpio);
    object_class_property_add_str(oc, "usb-state", get_usb_state, NULL);"""
    text = replace_once(text, prop_anchor, new_props, "register qom properties")

    # 15. Cleanup in nikon_z8_finalize + register nikon-z8-bringup compatibility alias
    text = replace_once(
        text,
        "    nikon_raw_pixels_free(s->raw_pixels);",
        "    nikon_raw_pixels_free(s->raw_pixels);\n"
        "    nikon_scanout_live_close(&s->scanout_live); g_free(s->scanout_live.path);\n"
        "    nikon_scanout_live_close(&s->toplcd_live); g_free(s->toplcd_live.path);\n"
        "    nikon_bayer_live_close(&s->bayer_live); g_free(s->bayer_live.shm_path); g_free(s->bayer_live.last_source);\n"
        "    g_free(s->usbip);\n"
        "    if (s->lens_serial_timer) { timer_free(s->lens_serial_timer); }\n"
        "    if (s->lens.rdy_timer) { timer_free(s->lens.rdy_timer); }",
        "finalize cleanup",
    )
    text = replace_once(
        text,
        'static const TypeInfo nikon_z8_full_type = { .name=MACHINE_TYPE_NAME("nikon-z8-full-lab"), .parent=TYPE_NIKON_Z8_LAB };\n\n'
        'static void nikon_z8_register_types(void)\n{\n'
        '    type_register_static(&nikon_z8_type);\n'
        '    type_register_static(&nikon_z8_full_type);\n}',
        'static const TypeInfo nikon_z8_full_type = { .name=MACHINE_TYPE_NAME("nikon-z8-full-lab"), .parent=TYPE_NIKON_Z8_LAB };\n'
        'static const TypeInfo nikon_z8_bringup_type = { .name=MACHINE_TYPE_NAME("nikon-z8-bringup"), .parent=MACHINE_TYPE_NAME("nikon-z8-full-lab") };\n\n'
        'static void nikon_z8_register_types(void)\n{\n'
        '    type_register_static(&nikon_z8_type);\n'
        '    type_register_static(&nikon_z8_full_type);\n'
        '    type_register_static(&nikon_z8_bringup_type);\n}',
        "register nikon-z8-bringup alias",
    )

    p.write_text(text)


def patch_bayer_live_pixels_hook(hw_arm: Path) -> None:
    """Poll dynamic Bayer shm inside raw_pipeline_tick and invalidate YUV cache on updates."""
    p = hw_arm / "nikon-z8-pixels.h"
    text = p.read_text()
    anchor = "    const NikonRawPixels *pixel_source = sensor_secondary ? s->video_secondary_sensor_pixels :"
    if "nikon_bayer_live_refresh" not in text:
        text = replace_once(
            text,
            anchor,
            "    if (nikon_bayer_live_refresh(&s->bayer_live, &s->raw_pixels)) {\n"
            "        for (unsigned ch = 0; ch < 3; ch++) {\n"
            "            g_free(s->raw_pipeline_cache[ch]);\n"
            "            s->raw_pipeline_cache[ch] = NULL;\n"
            "        }\n"
            "    }\n" + anchor,
            "bayer live raw_pipeline_tick hook",
        )
        p.write_text(text)




def apply(source: Path) -> list[Path]:
    source = Path(source).resolve()
    hw_arm = source / "hw/arm"
    touched: list[Path] = []
    for name in OVERLAY_HEADERS:
        src_h = OVERLAY_DIR / name
        dst_h = hw_arm / name
        if not dst_h.exists() or dst_h.read_bytes() != src_h.read_bytes():
            shutil.copyfile(src_h, dst_h)
        touched.append(dst_h)
    patch_icount_warp_inhibit(source)
    patch_stm32_tim10_throttle(source)
    patch_stm32_sysclk(hw_arm)
    patch_pcie_hotplug(hw_arm)
    patch_audio_tx16(hw_arm)
    patch_wave5_decode_fixes(hw_arm)
    patch_toplcd_live_hook(hw_arm)
    patch_bayer_live_pixels_hook(hw_arm)
    patch_board_c(hw_arm)
    for rel in (
        "include/system/cpu-timers.h",
        "system/cpu-timers.c",
        "hw/timer/stm32f2xx_timer.c",
        "hw/arm/nikon-z8-stm32.h",
        "hw/arm/nikon-z8-pcie.h",
        "hw/arm/nikon-z8-audio-tx.h",
        "hw/arm/nikon-z8-wave5.h",
        "hw/arm/nikon-wave5-decode.h",
        "hw/arm/nikon-z8-toplcd.h",
        "hw/arm/nikon-z8-mcu.h",
        "hw/arm/nikon-z8-pixels.h",
        "hw/arm/nikon-z8-lab.c",
    ):
        p = source / rel
        if p.exists():
            touched.append(p)
    return touched
