# SPDX-License-Identifier: GPL-2.0-or-later
"""Detect that Z8 C3.11 firmware entered its own fatal exception handler.

QEMU sees nothing unusual then: the handler writes a log to flash and parks its
CPU in an endless loop. Every function takes ``read(address, size) -> bytes`` of
a paused guest and writes nothing.
"""
import re
import struct

# Handler 0x40c028c8 sets FLAG first. Its last loop is at PARK_PC, with x19 = saved
# context (x0..x30, SP at +0xf8, ELR at +0x100), x22 = FAR and x23 = ESR.
FLAG = 0xa02b046e2
PARK_PC = 0x40c036fc
CONTEXT_BYTES = 0x108
RAM = (0xa00000000, 0xa40000000)


def crashed(read):
    return read(FLAG, 1) != b'\0'


def describe(read, registers):
    """Return where the firmware crashed, or None while the handler is still writing its log.

    ``registers`` holds one QEMU ``info registers`` text per CPU.
    """
    for cpu, text in enumerate(registers):
        values = {name: int(value, 16) for name, value in re.findall(r'\b(PC|X\d\d)=([0-9a-fA-F]{16})', text)}
        if values.get('PC') != PARK_PC:
            continue
        report = dict(cpu=cpu, esr=hex(values['X23']), far=hex(values['X22']))
        context = values['X19']
        if RAM[0] <= context <= RAM[1] - CONTEXT_BYTES:
            saved = struct.unpack('<33Q', read(context, CONTEXT_BYTES))
            report.update(pc=hex(saved[32]), lr=hex(saved[30]), sp=hex(saved[31]),
                          registers=[hex(value) for value in saved[:30]])
        return report
    return None
