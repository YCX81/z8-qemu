# Research and rights notice

This unified Nikon Z8 emulator builds on WonderLantern's open-source EXPEED 7
QEMU research lineage:
- [WonderLantern/z8-qemu](https://github.com/WonderLantern/z8-qemu) (`d50b07d`,
  QEMU `11.1.1` base: Wave5 encode/decode, HE/HE*, 48 kHz audio outlet, SDHCI,
  DSP boot & session mailboxes, STM32F4 native EX MCU, Top-LCD, `z8trace` plugin)
- [WonderLantern/z63-qemu](https://github.com/WonderLantern/z63-qemu) (`2587125`,
  selectively ported EXPEED 7 peripherals: patch `0046` device-mode DWC3 USB +
  USB/IP + PTP client, patch `0050` ICM-426xx body IMU, patch `0057` synthetic
  Z-mount lens peer, patch `0058` STM32F4 sysclk + TIM10 throttle)
- [WonderLantern/z9-qemu](https://github.com/WonderLantern/z9-qemu) (original
  shared model, Z8 C3.11 bring-up heritage, and reference tools)

This repository adds Z8 C3.11 bindings, zero-stop `scanout-live` v2, dynamic
live Bayer injection (`bayer-live`), eye-sensor EVF/LCD emulation, CFexpress
hotplug, interactive browser lab (`lab/`), and verification suites. Upstream
and fork contributions retain their applicable source notices. Nikon has not
sponsored, endorsed or supplied this project.
Nikon, Z8, Z9, and Z6III identify interoperability targets; their owners retain
their rights.

The intended publication boundary excludes proprietary firmware programs. This
repository distributes emulator/tool source, experimental patch recipes and
open-source license notices. Known instruction-level guards in the current tree
and the older profile-prefix residual are disclosed in docs/publication.md;
this is not a claim that all current or historical content is cleared.
Users provide their own compatible local firmware. A source
license here does not grant rights to Nikon firmware or other third-party
material. Firmware-derived local files are excluded from publication. The
publication script checks inventory, hashes and selected content patterns; a
passing result is not a complete provenance review or a legal determination.

The original public Z8 profile included a copied 32-byte entry prefix. Removing
that field from the current tree does not remove it from older Git commits.
That historical residual is recorded in docs/publication.md; history rewriting
and force-pushing are not part of routine source updates.

No camera updater, flashing tool, USB memory access or physical-device payload
is included. The model is incomplete and its synthetic inputs must not be
mistaken for recovered factory data or a hardware specification.

The overlay/tools use GPL-2.0-or-later. QEMU retains its upstream licensing;
see COPYING and LICENSES/QEMU-LICENSE.txt. No proprietary firmware is relicensed
under the source license.
