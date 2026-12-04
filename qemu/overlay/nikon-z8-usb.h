/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Nikon Z8 EXPEED 7 USB-C DWC3 Device + PHY0 + Type-C Assist glue.
 *
 * Ported from WonderLantern/z63-qemu patch 0046 (hw/arm/nikon-z63-usb.h) for
 * Z8 C3.11 (which shares the identical EXPEED 7 0x17880000 DWC3, 0x17A20000
 * USB-PHY0, 0x17A40000 Type-C Assist, and GIC SPI 108/109 layout, while
 * leaving 0x17A00000 EXS and 0x17A60000 PHY1 under nikon-z8-lab.c ownership).
 */
#ifndef HW_ARM_NIKON_Z8_USB_H
#define HW_ARM_NIKON_Z8_USB_H

#include "qemu/error-report.h"
#include "system/memory.h"
#include "hw/core/irq.h"

#define Z8_DWC3_BASE            0x17880000ULL
#define Z8_DWC3_SIZE            0x10000
#define Z8_USB_PHY0_BASE        0x17A20000ULL
#define Z8_USB_PHY_SIZE         0x1000
#define Z8_USB_ASSIST_BASE      0x17A40000ULL
#define Z8_USB_ASSIST_SIZE      0x1000

#define Z8_DWC3_GCTL            0xC110
#define Z8_DWC3_GUCTL1          0xC11C
#define Z8_DWC3_GUCTL           0xC12C
#define Z8_DWC3_GUSB2PHYCFG     0xC200
#define Z8_DWC3_GUSB3PIPECTL    0xC2C0
#define Z8_DWC3_GEVNTADRLO      0xC400
#define Z8_DWC3_GEVNTADRHI      0xC404
#define Z8_DWC3_GEVNTSIZ        0xC408
#define Z8_DWC3_GEVNTCOUNT      0xC40C
#define Z8_DWC3_DCFG            0xC700
#define Z8_DWC3_DCTL            0xC704
#define Z8_DWC3_DEVTEN          0xC708
#define Z8_DWC3_DSTS            0xC70C
#define Z8_DWC3_DGCMDPAR        0xC710
#define Z8_DWC3_DGCMD           0xC714
#define Z8_DWC3_DALEPENA        0xC720
#define Z8_DWC3_DEP_BASE        0xC800
#define Z8_DWC3_DEP_INST        16
#define Z8_DWC3_DEP_STRIDE      0x10
#define Z8_DWC3_DEP_END         (Z8_DWC3_DEP_BASE + Z8_DWC3_DEP_INST * Z8_DWC3_DEP_STRIDE)
#define Z8_DWC3_DEPCMD_IN_BLK   0x0C

#define Z8_DWC3_GCTL_CORESOFTRESET (1u << 11)
#define Z8_DWC3_DCTL_CSFTRST       (1u << 30)
#define Z8_DWC3_DGCMD_CMDACT       (1u << 10)
#define Z8_DWC3_DEPCMD_CMDACT      (1u << 10)
#define Z8_DWC3_CMDACT             (1u << 10)

#define Z8_USB_PHY_CTRL         0x010
#define Z8_USB_PHY_T18          0x018
#define Z8_USB_PHY_T20          0x020
#define Z8_USB_PHY_T28          0x028
#define Z8_USB_PHY_T38          0x038

#define Z8_USB_ASSIST_IE        0x004
#define Z8_USB_ASSIST_IS        0x008
#define Z8_USB_ASSIST_CTRL      0x00C
#define Z8_USB_ASSIST_MODE      0x010
#define Z8_USB_ASSIST_DIV       0x014
#define Z8_USB_ASSIST_T40       0x040

static bool z8_dwc3_offset_known(hwaddr off)
{
    if (off >= Z8_DWC3_DEP_BASE && off < Z8_DWC3_DEP_END) {
        return true;
    }
    switch (off) {
    case Z8_DWC3_GCTL:
    case Z8_DWC3_GUCTL1:
    case Z8_DWC3_GUCTL:
    case Z8_DWC3_GUSB2PHYCFG:
    case Z8_DWC3_GUSB3PIPECTL:
    case Z8_DWC3_GEVNTADRLO:
    case Z8_DWC3_GEVNTADRHI:
    case Z8_DWC3_GEVNTSIZ:
    case Z8_DWC3_GEVNTCOUNT:
    case Z8_DWC3_DCFG:
    case Z8_DWC3_DCTL:
    case Z8_DWC3_DEVTEN:
    case Z8_DWC3_DSTS:
    case Z8_DWC3_DGCMDPAR:
    case Z8_DWC3_DGCMD:
    case Z8_DWC3_DALEPENA:
        return true;
    default:
        return false;
    }
}

#include "nikon-z8-dwc3.h"

typedef struct Z8Usb {
    bool enabled;
    Z8Dwc3 *ctl;
    MemoryRegion phy0;
    uint32_t phy0_regs[Z8_USB_PHY_SIZE / 4];
    MemoryRegion assist;
    uint32_t assist_regs[Z8_USB_ASSIST_SIZE / 4];
    uint32_t assist_is;
    qemu_irq assist_irq;
    uint64_t phy_accesses;
    uint64_t assist_accesses;
} Z8Usb;

static bool z8_usb_phy_offset_known(hwaddr off)
{
    switch (off) {
    case Z8_USB_PHY_CTRL:
    case Z8_USB_PHY_T18:
    case Z8_USB_PHY_T20:
    case Z8_USB_PHY_T28:
    case Z8_USB_PHY_T38:
        return true;
    default:
        return false;
    }
}

static bool z8_usb_assist_offset_known(hwaddr off)
{
    switch (off) {
    case Z8_USB_ASSIST_IE:
    case Z8_USB_ASSIST_IS:
    case Z8_USB_ASSIST_CTRL:
    case Z8_USB_ASSIST_MODE:
    case Z8_USB_ASSIST_DIV:
    case Z8_USB_ASSIST_T40:
        return true;
    default:
        return false;
    }
}

static uint64_t z8_usb_phy0_read(void *opaque, hwaddr off, unsigned size)
{
    Z8Usb *u = opaque;
    if (size != 4 || (off & 3) || off >= Z8_USB_PHY_SIZE || !z8_usb_phy_offset_known(off)) {
        z8_usb_stop_read("USB-PHY0", Z8_USB_PHY0_BASE + off, size);
        return 0;
    }
    u->phy_accesses++;
    return u->phy0_regs[off / 4];
}

static void z8_usb_phy0_write(void *opaque, hwaddr off, uint64_t value, unsigned size)
{
    Z8Usb *u = opaque;
    if (size != 4 || (off & 3) || off >= Z8_USB_PHY_SIZE || !z8_usb_phy_offset_known(off)) {
        z8_usb_stop_write("USB-PHY0", Z8_USB_PHY0_BASE + off, size, value);
        return;
    }
    u->phy_accesses++;
    u->phy0_regs[off / 4] = (uint32_t)value;
}

static const MemoryRegionOps z8_usb_phy0_ops = {
    .read = z8_usb_phy0_read,
    .write = z8_usb_phy0_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static uint64_t z8_usb_assist_read(void *opaque, hwaddr off, unsigned size)
{
    Z8Usb *u = opaque;
    if (size != 4 || (off & 3) || off >= Z8_USB_ASSIST_SIZE || !z8_usb_assist_offset_known(off)) {
        z8_usb_stop_read("USB-ASSIST", Z8_USB_ASSIST_BASE + off, size);
        return 0;
    }
    u->assist_accesses++;
    if (off == Z8_USB_ASSIST_IS) {
        return u->assist_is;
    }
    return u->assist_regs[off / 4];
}

static void z8_usb_assist_write(void *opaque, hwaddr off, uint64_t value, unsigned size)
{
    Z8Usb *u = opaque;
    if (size != 4 || (off & 3) || off >= Z8_USB_ASSIST_SIZE || !z8_usb_assist_offset_known(off)) {
        z8_usb_stop_write("USB-ASSIST", Z8_USB_ASSIST_BASE + off, size, value);
        return;
    }
    u->assist_accesses++;
    if (off == Z8_USB_ASSIST_IS) {
        u->assist_is &= ~(uint32_t)value;
        if (u->assist_irq) {
            qemu_set_irq(u->assist_irq,
                         !!(u->assist_is & u->assist_regs[Z8_USB_ASSIST_IE / 4]));
        }
        return;
    }
    u->assist_regs[off / 4] = (uint32_t)value;
    if (off == Z8_USB_ASSIST_MODE && (value & 0x1f)) {
        u->assist_is |= 1;
        if (u->assist_irq) {
            qemu_set_irq(u->assist_irq,
                         !!(u->assist_is & u->assist_regs[Z8_USB_ASSIST_IE / 4]));
        }
    }
}

static const MemoryRegionOps z8_usb_assist_ops = {
    .read = z8_usb_assist_read,
    .write = z8_usb_assist_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static void z8_usb_init(Object *owner, MemoryRegion *sysmem, Z8Usb *u,
                        qemu_irq dwc3_irq, qemu_irq assist_irq)
{
    u->enabled = true;
    u->ctl = g_new0(Z8Dwc3, 1);
    z8_dwc3_reset(u->ctl);
    u->ctl->irq = dwc3_irq;
    u->ctl->trace = getenv("Z8_DWC3_TRACE") != NULL;
    u->assist_irq = assist_irq;
    memset(u->phy0_regs, 0, sizeof(u->phy0_regs));
    memset(u->assist_regs, 0, sizeof(u->assist_regs));
    u->assist_is = 0;

    memory_region_init_io(&u->ctl->iomem, owner, &z8_dwc3_dev_ops, u->ctl,
                          "z8-usb-dwc3", Z8_DWC3_SIZE);
    memory_region_add_subregion(sysmem, Z8_DWC3_BASE, &u->ctl->iomem);

    memory_region_init_io(&u->phy0, owner, &z8_usb_phy0_ops, u,
                          "z8-usb-phy0", Z8_USB_PHY_SIZE);
    memory_region_add_subregion(sysmem, Z8_USB_PHY0_BASE, &u->phy0);

    memory_region_init_io(&u->assist, owner, &z8_usb_assist_ops, u,
                          "z8-usb-assist", Z8_USB_ASSIST_SIZE);
    memory_region_add_subregion(sysmem, Z8_USB_ASSIST_BASE, &u->assist);
}

#endif /* HW_ARM_NIKON_Z8_USB_H */
