# SPDX-License-Identifier: GPL-2.0-or-later
"""CPU-free QTest of what a C release mode needs: the internal D980 port, the second JPEG bank and both source stops.

Uses an empty kernel and an authored input image; no firmware is needed or executed.
"""
import argparse
import json
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import time

from check_z8_machine import QMP
from test_z8_syscon import transaction

PORT, HELD, BANK = 'z8-d980-internal-start-model', 'z8-primary-f04f-stop-model', 'engine15e2-alternate-bank-model'
# [+4, +8, +100] as written by C 3.11 in C120, in the 8280x4688 crop and in C30.
SIZES = ((0x102c0000, 0x0ac40002, 7264), (0x20580000, 0x12500000, 14496), (0x20580000, 0x15900000, 14496))
D980 = ('image-bank-model engine150c-control-model engine150c-stop-model config150d-model engine150d-control-model '
        'statistics-model engine1543-control-model engine151-control-model raw-pipeline-model event1508-front-model '
        'event1508-aux-model event1508-channel-model event1508-timing-model primary-d980-config-model '
        'primary-d980-stream-model primary-d980-packed14-model primary-d980-single-frame-model '
        'primary-d980-prepared-start-model primary-d980-source-notify-model primary-d980-channel-boundary-model '
        'raw-source-boundary-model primary-empty-end-model primary19d-config-model primary19bc-config-model '
        'primary194-config-model primary19d-submit-model primary19bc-submit-model primary194-submit-model '
        'secondary150d-submit-model primary-parameter-control-model primary-stopped-source-reset-model').split()
JPEG = D980 + ('engine151-capture-pixels-model engine15e2-config-model engine15e2-jpeg-model '
               'engine15e2-cpu-ram-source-model engine15e2-deferred-input-model').split()
CLOCKS = D980 + ['event1508-global0-model', 'event1508-global1-model']
STOP, STOPPED = 'event1508-stop-model', 0x40000
HELD_MASK, HELD_KICK, HELD_CAUSE = 0xf04f, 0x1f87d, 0x07e8dc00


def require(value, message):
    if not value:
        raise AssertionError(message)


class Board:
    def __init__(self, binary, folder, models):
        self.root = folder
        (folder / 'zero.bin').write_bytes(bytes(4))
        (folder / 'pixels.raw').write_bytes(struct.pack('<8s6I', b'NZ9RAW1\0', 64, 32, 14, 0, 0, 16383) + bytes(4096))
        machine = ['nikon-z8-bringup', 'bootstrap-fixtures=on', *(name + '=on' for name in models),
                   f'statistics-raw={folder}/pixels.raw', 'event1508-timing-period-ns=1000000']
        self.log = (folder / 'stderr').open('wb')
        self.process = subprocess.Popen(
            [str(binary), '-M', ','.join(machine), '-kernel', str(folder / 'zero.bin'), '-accel', 'qtest', '-smp', '4',
             '-S', '-display', 'none', '-serial', 'none', '-monitor', 'none',
             '-qmp', f'unix:{folder}/qmp,server=on,wait=off', '-qtest', f'unix:{folder}/qtest,server=on,wait=off',
             '-qtest-log', '/dev/null'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=self.log)
        deadline = time.monotonic() + 10
        while not (folder / 'qtest').exists():
            if self.process.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError('QEMU did not start: ' + self.text())
            time.sleep(.01)
        self.qmp = QMP(folder / 'qmp', time.monotonic() + 30)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(5)
        self.sock.connect(str(folder / 'qtest'))
        self.stream = self.sock.makefile('rwb', buffering=0)

    def text(self):
        return (self.root / 'stderr').read_text(errors='replace')

    def write(self, address, value):
        transaction(self.stream, f'writel {address:#x} {value:#x}')

    def read(self, address):
        return transaction(self.stream, f'readl {address:#x}')

    def state(self, name):
        return json.loads(self.qmp.command('qom-get', path='/machine', property=name))

    def advance(self):
        self.qmp.command('cont')
        try:
            transaction(self.stream, 'clock_step 1000000000')
        finally:
            self.qmp.command('stop')

    def close(self):
        self.process.kill()
        self.process.wait()
        self.stream.close()
        self.sock.close()
        self.qmp.close()
        self.log.close()

    # D980 and its neighbours, only through their public registers.
    def configure(self, size):
        table = {0: 1, 4: size[0], 8: size[1], 0x10: 0, 0x100: size[2], 0x104: 1, 0x108: 1, 0x10c: 0,
                 0x110: 1, 0x114: 0, 0x118: 3, 0x11c: 0, **{offset: 0 for offset in range(0x140, 0x160, 4)}}
        for offset in range(0x120, 0x140, 8):
            table[offset], table[offset + 4] = 0xe0000000, 0
        for offset, value in sorted(table.items()):
            self.write(0x150d9800 + offset, value)
        for bit in (0x4000, 0x100, 0x200, 0x400, 0x800, 0x1000, 0x2000, 0x8000):
            self.write(0x150c0060, bit)
        self.write(0x150c0064, 0xff00)

    def parameters(self):
        for name, base, bit in (('primary19d-config-state', 0x150c0400, 1), ('primary194-config-state', 0x150d4000, 0x40)):
            for offset in self.state(name)['fields']:
                self.write(base + int(offset, 16), 0)
            self.write(0x150c0060, bit)
        bank = self.state('primary19bc-config-state')['banks'][0]
        for offset in bank['fields']:
            self.write(bank['base'] + int(offset, 16), 0)
        for bit in (0x10, 2, 4, 8):
            self.write(0x150c0060, bit)
        self.write(0x150c0064, 0x5f)
        self.write(0x150c0008, 0x5f)

    def no_image(self):
        d980 = self.state('primary-d980-state')
        require(not d980['frames'] and not d980['pixel_dma_bytes'] and not d980['pending'], 'an image was invented')


def waits(size):
    def body(board):
        board.configure(size)
        board.write(0x150c0008, 0xff00)
        board.write(0x15080010, 1)
        board.write(0x15080028, 1)
        board.advance()
        state = board.state('z8-d980-internal-state')
        require(state['waiting'] and state['starts'] == 1 and state['blocked_inputs'], 'the port is not waiting')
        board.no_image()
    return body


def other_size(board):
    board.configure((0x20580000, 0x15910000, 14496))
    board.write(0x150c0008, 0xff00)


def held_stop(board):
    board.parameters()
    board.configure(SIZES[2])
    board.write(0x150c0008, 0xff00)
    require(board.state('engine150c-state')['active'] == 0xff5f, 'units are not active')
    board.write(0x150c000c, HELD_MASK)
    board.advance()  # The older empty-pipeline timer must not end units 2 and 4 before the kick.
    require(board.state('engine150c-state')['active'] == 0xff5f, 'the request alone stopped a unit')
    board.write(0x150c0018, HELD_MASK)
    board.write(0x150c0034, HELD_KICK)
    state = board.state('engine150c-state')
    require(state['active'] == 0xf10 and state['stop_pending'] == HELD_CAUSE, 'wrong units or causes')
    require(not board.state('z8-d980-internal-state')['waiting'], 'the port is still waiting')
    board.write(0x150c021c, HELD_CAUSE)
    board.write(0x150c0000, HELD_MASK)
    board.write(0x150c0004, HELD_MASK)
    board.write(0x150c0018, 0)
    board.write(0x150c0014, HELD_MASK)
    state = board.state('engine150c-state')
    require(not state['stop_done'] and not state['latched'] & HELD_MASK, 'the units were not released')
    require(board.state('z8-d980-internal-state')['f04f']['owned_mask'] == 0, 'the stop is still owned')
    board.no_image()


def held_without_port(board):
    board.parameters()
    board.write(0x150c000c, HELD_MASK)


def encode(bank):
    def body(board):
        base, luma, chroma, target = 0x15e20000 + bank * 0x1000, 0x850000000, 0x850100000, 0x850200000
        transaction(board.stream, f'memset {luma:#x} 0x4000 0x50')
        transaction(board.stream, f'memset {chroma:#x} 0x4000 0x80')
        config = {0: 0x31, 0x0c: 0x14, 0x10: 0x3c, 0x14: 0, 0x18: 128, 0x1c: 128, 0x24: 4, 0x28: 0x70f,
                  **{offset: 0x10101010 for offset in range(0x100, 0x180, 4)},
                  0x400: 0, 0x404: 0, 0x408: 0x10000, 0x410: 128, 0x414: 128, 0x418: 128, 0x41c: 128,
                  0x430: luma >> 4, 0x434: chroma >> 4, 0x440: target >> 4, 0x450: 0, 0x454: 0, 0x458: 64}
        for offset, value in config.items():
            board.write(base + offset, value)
        board.write(base + 4, 1)
        board.write(base + 0x400, 0x4000)
        board.write(base + 0x404, 0x4000)
        size = board.read(base + 0x20)
        require(100 < size < 64 * 512, f'no encoded size: {size}')
        require(board.read(target) & 0xffffff == 0xffd8ff, 'no JPEG in RAM')
    return body


def source_stops(primary, secondary):
    """Both sources stop, primary first as in C 3.11 4115faf8. Each owns one status bit and its own clear."""
    def body(board):
        for address in (0x15080050, 0x15080068, 0x15080010, 0x15080018, 0x15080028):
            board.write(address, STOPPED if address in (0x15080050, 0x15080068) else 1)
        board.write(0x15080014, 1)
        require((board.read(0x15080054), board.read(0x1508006c)) == (primary, 0), 'wrong status after the primary stop')
        board.write(0x1508001c, 1)
        require((board.read(0x15080054), board.read(0x1508006c)) == (primary, secondary), 'wrong status after both stops')
        if secondary:
            require(board.state('event1508-global1-state')['irq'], 'the secondary stop raised no interrupt')
            board.write(0x1508006c, STOPPED)
            require((board.read(0x15080054), board.read(0x1508006c)) == (primary, 0), 'the clears are not independent')
        board.write(0x1508001c, 1)
        require(board.read(0x1508006c) == 0, 'a stopped source stopped again')
    return body


CASES = (
    ('each source reports its own stop', CLOCKS + [STOP], source_stops(STOPPED, STOPPED), None),
    ('source stops are off by default', CLOCKS, source_stops(0, 0), None),
    *((f'internal port waits, size {index}', D980 + [PORT], waits(size), None) for index, size in enumerate(SIZES)),
    ('internal port is off by default', D980, lambda board: (board.configure(SIZES[2]), board.write(0x150c0008, 0xff00)), 0x150c0008),
    ('another size stays rejected', D980 + [PORT], other_size, 0x150c0008),
    ('held stop of the internal port', D980 + [PORT, HELD], held_stop, None),
    ('held stop without the internal port stays rejected', D980 + [PORT, HELD], held_without_port, 0x150c000c),
    ('JPEG bank 0', JPEG + [BANK], encode(0), None),
    ('JPEG bank 1', JPEG + [BANK], encode(1), None),
    ('JPEG bank 1 is off by default', JPEG, lambda board: board.write(0x15e21004, 1), 0x15e21004),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, required=True)
    failures = 0
    binary = parser.parse_args().qemu.resolve()
    for name, models, body, rejected in CASES:
        with tempfile.TemporaryDirectory(prefix='z8-c-') as folder:
            board = None
            try:
                board = Board(binary, Path(folder), models)
                body(board)
                text = board.text()
                if rejected:
                    require(f'addr=0x{rejected:x}' in text, 'the access was not rejected')
                else:
                    require('Z8_UNKNOWN' not in text, 'unexpected rejection: ' + text[-400:])
                print('ok  ', name)
            except (AssertionError, RuntimeError, OSError) as error:
                failures += 1
                print('FAIL', name, '-', error)
            finally:
                if board:
                    board.close()
    raise SystemExit(bool(failures))


if __name__ == '__main__':
    main()
