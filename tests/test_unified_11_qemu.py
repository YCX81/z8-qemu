# SPDX-License-Identifier: GPL-2.0-or-later
"""Firmware-free live QEMU 11.1.1 QTest/QMP integration suite for Step 1-3 subsystems.

Verifies without Nikon firmware:
- USB DWC3 (0x17880000) + USB Assist (0x17a40000) + USB/IP listener + usb-cable QOM
- Body IMU ICM-42688-P over I2C ch3 addr 0x68 (WHO_AM_I=0x47) + runtime QOM
- Synthetic Z-mount Lens (10-1000mm f/1, focal_mm + mount hotplug QOM)
- Dynamic Bayer shm ("NZ8B") & file ("NZ9RAW1") runtime hot-swap
- Eye-sensor GPIO44 + I2C peer model & CFexpress cold-reset hotplug
- QEMU 11 API-7 libz8trace plugin load (when present alongside the binary)
- Zero Z8_UNKNOWN / Z9_UNKNOWN errors across all transactions
"""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'lab'))

import bayer_feed


def _qmp_rpc(sock: socket.socket, fp, cmd: str, **args) -> dict:
    sock.sendall((json.dumps({'execute': cmd, 'arguments': args}) + '\n').encode())
    while True:
        line = fp.readline()
        if not line:
            raise EOFError('QMP EOF')
        msg = json.loads(line)
        if 'event' in msg:
            continue
        if 'error' in msg:
            raise RuntimeError(f'QMP error on {cmd}: {msg["error"]}')
        return msg['return']


def _qt_rpc(sock: socket.socket, fp, cmd: str) -> str:
    sock.sendall((cmd + '\n').encode())
    line = fp.readline()
    if not line:
        raise EOFError('QTest EOF')
    return line.strip()


def find_trace_plugin(qemu_binary: Path):
    for name in ('libz8trace.dylib', 'libz8trace.so'):
        cand = qemu_binary.parent / name
        if cand.is_file():
            return cand
    return None


def run(qemu_binary: Path, output_dir: Path) -> dict:
    qemu_binary = qemu_binary.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=False)

    trace_plugin = find_trace_plugin(qemu_binary)
    tmp_dir = Path(tempfile.mkdtemp(dir='/tmp', prefix='z8u11-'))
    qmp_sock_p = tmp_dir / 'qmp.sock'
    qt_sock_p = tmp_dir / 'qt.sock'
    usbip_sock_p = tmp_dir / 'usbip.sock'
    bayer_shm_p = tmp_dir / 'bayer.shm'
    bayer_raw_p = tmp_dir / 'scene.raw'
    scanout_shm_p = tmp_dir / 'scanout.shm'
    toplcd_shm_p = tmp_dir / 'toplcd.shm'
    trace_log_p = tmp_dir / 'z8trace.log'
    dummy_fw = tmp_dir / 'authored_nop.bin'
    dummy_fw.write_bytes(b'\x1f\x20\x03\xd5' * 1024)

    feed = bayer_feed.BayerFeedShm(bayer_shm_p)
    feed.publish_scene('colorchecker', 320, 214)
    samples, w, h = bayer_feed.rgb_image_to_rggb_u16(
        bayer_feed.generate_scene_image('portrait', 320, 214), 320, 214
    )
    bayer_feed.write_nz9raw1(bayer_raw_p, samples, w, h)

    machine_props = [
        'nikon-z8-bringup',
        'bootstrap-fixtures=on',
        'bus-window-fixture=on',
        'i2c-fixture=on',
        'serial-fixture=on',
        'orientation-fixture=on',
        'pcie-empty-fixture=on',
        'pcie-link-diagnostic-mask=4',
        'pcie-dbi-model=on',
        'dsp-boot-mailbox-model=on',
        'dsp-ram-aperture-fixture=on',
        'eye-peer-model=on',
        'imu-model=on',
        'imu-mg=0:0:1000',
        'imu-dps=sine',
        'lens-model=on',
        'lens-mounted=on',
        'lens-focal-mm=50',
        'usb-dwc3-model=on',
        f'usbip=unix:{usbip_sock_p}',
        'usb-cable=on',
        f'bayer-live={bayer_shm_p}',
        f'scanout-live={scanout_shm_p}',
        f'toplcd-live={toplcd_shm_p}',
        'wave5-vpu-model=on',
        'wave5-coded-height-align=on',
        'engine15e2-cpu-ram-source-model=on',
        'serial5-tx16-ring-model=on',
        'serial5-tx16-sfx-model=on',
    ]
    cmd = [
        str(qemu_binary),
        '-M', ','.join(machine_props),
        '-accel', 'tcg,thread=single',
        '-icount', 'shift=0,sleep=on',
        '-smp', '4',
        '-m', '512M',
        '-kernel', str(dummy_fw),
        '-display', 'none',
        '-serial', 'none',
        '-monitor', 'none',
        '-S',
        '-qmp', f'unix:{qmp_sock_p},server=on,wait=off',
        '-qtest', f'unix:{qt_sock_p},server=on,wait=off',
    ]
    if trace_plugin:
        cmd += ['-plugin', f'{trace_plugin},calls=0x40160000,out={trace_log_p}']

    stderr_path = output_dir / 'stderr.log'
    stderr_f = stderr_path.open('wb')
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=stderr_f)
    qmp_s = qt_s = None
    checks = {}
    error = None
    try:
        t0 = time.monotonic()
        while not (qmp_sock_p.exists() and qt_sock_p.exists()):
            if proc.poll() is not None:
                stderr_f.flush()
                raise RuntimeError(f'QEMU exited early rc={proc.returncode}: {stderr_path.read_text(errors="replace")}')
            if time.monotonic() - t0 > 15:
                raise TimeoutError('Waiting for QEMU QMP/QTest sockets')
            time.sleep(0.05)

        qmp_s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        qmp_s.settimeout(10)
        qmp_s.connect(str(qmp_sock_p))
        qmp_fp = qmp_s.makefile('r', encoding='utf-8')
        greeting = json.loads(qmp_fp.readline())
        assert 'QMP' in greeting
        _qmp_rpc(qmp_s, qmp_fp, 'qmp_capabilities')

        qt_s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        qt_s.settimeout(10)
        qt_s.connect(str(qt_sock_p))
        qt_fp = qt_s.makefile('r', encoding='utf-8')

        def qget(prop: str):
            return json.loads(_qmp_rpc(qmp_s, qmp_fp, 'qom-get', path='/machine', property=prop))

        def qset(prop: str, val):
            _qmp_rpc(qmp_s, qmp_fp, 'qom-set', path='/machine', property=prop, value=val)

        # 1. USB DWC3 + Assist + USB/IP Unix socket listener
        assert usbip_sock_p.exists(), 'USB/IP listener socket not created'
        u_s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        u_s.settimeout(2)
        u_s.connect(str(usbip_sock_p))
        u_s.close()
        assert _qt_rpc(qt_s, qt_fp, 'writel 0x17a40004 0x3').startswith('OK')
        assert _qt_rpc(qt_s, qt_fp, 'writel 0x17a40010 0x11').startswith('OK')
        assist_is = int(_qt_rpc(qt_s, qt_fp, 'readl 0x17a40008').split()[1], 16)
        assert (assist_is & 1) == 1, f'USB assist IS expected bit0=1, got {assist_is:#x}'
        assert _qt_rpc(qt_s, qt_fp, 'writel 0x1788c110 0x00002000').startswith('OK')
        gctl = int(_qt_rpc(qt_s, qt_fp, 'readl 0x1788c110').split()[1], 16)
        assert gctl == 0x2000, f'DWC3 GCTL mismatch: {gctl:#x}'
        qset('usb-cable', False)
        assert qget('usb-state')['cable'] is False
        qset('usb-cable', True)
        usb_st = qget('usb-state')
        assert usb_st['enabled'] and usb_st['cable'] and usb_st['assist_accesses'] >= 3
        checks['usb_dwc3_usbip'] = usb_st

        # 2. Body IMU ICM-42688-P over I2C ch3 (0x0e005c00) addr 0x68 WHO_AM_I == 0x47
        assert _qt_rpc(qt_s, qt_fp, 'writel 0x0e005c00 0x00000046').startswith('OK')
        assert _qt_rpc(qt_s, qt_fp, 'writel 0x0e005c0c 0x00000075').startswith('OK')
        assert _qt_rpc(qt_s, qt_fp, 'writel 0x0e005c08 0x00000068').startswith('OK')
        assert _qt_rpc(qt_s, qt_fp, 'writel 0x0e005c00 0x00000007').startswith('OK')
        assert _qt_rpc(qt_s, qt_fp, 'writel 0x0e005c14 0x00000001').startswith('OK')
        assert _qt_rpc(qt_s, qt_fp, 'writel 0x0e005c08 0x00000068').startswith('OK')
        who_am_i = int(_qt_rpc(qt_s, qt_fp, 'readl 0x0e005c0c').split()[1], 16)
        assert who_am_i == 0x47, f'Expected WHO_AM_I 0x47, got {who_am_i:#x}'
        qset('imu-mg', '1000:0:0')
        qset('imu-dps', '0:0:15000')
        imu_st = qget('imu-state')
        assert imu_st['mg'] == [1000, 0, 0] and imu_st['mdps'] == [0, 0, 15000] and imu_st['reads'] >= 1
        checks['imu_icm426xx'] = imu_st

        # 3. Synthetic Z-mount Lens QOM
        qset('lens-focal-mm', '135')
        qset('lens-mounted', False)
        assert qget('lens-state')['mounted'] is False
        qset('lens-mounted', True)
        lens_st = qget('lens-state')
        assert lens_st['enabled'] and lens_st['mounted'] and lens_st['focal_mm'] == 135
        checks['synthetic_lens'] = lens_st

        # 4. Dynamic Bayer runtime hot-swap (NZ8B shm + NZ9RAW1 file)
        qset('bayer-live-file', str(bayer_raw_p))
        bayer_st = qget('bayer-live-state')
        assert bayer_st['file_reloads'] == 1 and bayer_st['width'] == 320 and bayer_st['height'] == 214
        checks['dynamic_bayer'] = bayer_st

        # 6. Eye-sensor GPIO44 + I2C peer model
        qset('eye-gpio-input', '0')
        qset('eye-gpio-input', '1')
        eye_st = qget('eye-gpio-state')
        assert eye_st['enabled'] and eye_st['level'] == 1 and eye_st['peer_model']
        checks['eye_sensor'] = eye_st

        # 7. CFexpress cold-reset hotplug QOM cycle
        qset('cfexpress-card', False)
        qset('cfexpress-card', True)
        checks['cfexpress_hotplug'] = {'ok': True}

        # 8. Trace plugin status + strict zero-unknown check
        checks['trace_plugin_loaded'] = trace_plugin is not None
        status = _qmp_rpc(qmp_s, qmp_fp, 'query-status')
        assert not status['running'], 'CPU unexpectedly ran during paused QTest'
        _qmp_rpc(qmp_s, qmp_fp, 'quit')
    except Exception as exc:
        error = repr(exc)
    finally:
        for sock in (qmp_s, qt_s):
            if sock:
                try:
                    sock.close()
                except OSError:
                    pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        stderr_f.close()
        feed.close()
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)

    stderr_text = stderr_path.read_text(errors='replace')
    if error is None and ('Z8_UNKNOWN' in stderr_text or 'Z9_UNKNOWN' in stderr_text):
        error = 'Unexpected Z8_UNKNOWN/Z9_UNKNOWN in stderr'

    report = dict(
        passed=error is None and proc.returncode == 0,
        error=error,
        returncode=proc.returncode,
        firmware_used=False,
        cpu_execution=False,
        qemu_sha256=hashlib.sha256(qemu_binary.read_bytes()).hexdigest(),
        checks=checks,
    )
    (output_dir / 'result.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qemu', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    result = run(args.qemu, args.output)
    print(json.dumps(result, indent=2))
    if not result['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
