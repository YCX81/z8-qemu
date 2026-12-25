# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'lab')]
import z8_guest_crash
import z8_lab

CONTEXT = 0xa06000000
REGISTERS = 'PC={:016x} X00=0000000000000000\nX19={:016x} X20=0000000000000000 X22=0000000000000010 X23=0000000096000006'


class GuestCrashTests(unittest.TestCase):
    def test_flag(self):
        self.assertFalse(z8_guest_crash.crashed(lambda address, size: bytes(size)))
        self.assertTrue(z8_guest_crash.crashed(lambda address, size: b'\1' * size))

    def test_report_waits_for_the_parked_cpu(self):
        def read(address, size):
            self.assertEqual((address, size), (CONTEXT, 0x108))
            return struct.pack('<33Q', *range(30), 0x40001000, 0xa06000200, 0x40002000)

        self.assertIsNone(z8_guest_crash.describe(read, [REGISTERS.format(0x40001234, CONTEXT)]))
        report = z8_guest_crash.describe(read, ['', REGISTERS.format(z8_guest_crash.PARK_PC, CONTEXT)])
        self.assertEqual((report['cpu'], report['pc'], report['lr'], report['far'], report['esr']),
                         (1, '0x40002000', '0x40001000', '0x10', '0x96000006'))

    def test_context_outside_ram_is_not_read(self):
        report = z8_guest_crash.describe(None, [REGISTERS.format(z8_guest_crash.PARK_PC, 0x1000)])
        self.assertNotIn('pc', report)


class CaptureCellTests(unittest.TestCase):
    def test_cells_fill_only_the_gaps_of_the_fixed_fixtures(self):
        cells = {address: data for _, address, data in z8_lab.missing_capture_cells()}
        names = [name for name, _, _ in z8_lab.missing_capture_cells()]
        self.assertEqual(len(names), len(set(names)))
        # The three fixtures attached next to them, and the ROM bytes that are already set.
        for address in (0x47F5AF42, 0x47F5AF4F, 0x47F63022):
            self.assertNotIn(address, cells)
        self.assertTrue(all(any(data) for data in cells.values()))


if __name__ == '__main__':
    unittest.main()
