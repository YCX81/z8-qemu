# SPDX-License-Identifier: GPL-2.0-or-later
"""Fetch verified upstream QEMU 11.1.1, apply the unified Z8 overlay, and build AArch64 TCG."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
VERSION = '11.1.1'
SHA256 = '079ffbff8a7111bbc89022107cbabf3bbfd614d5fc9d7cc675991196aca12482'
DOWNLOAD_TIMEOUT_SECONDS = 30
DOWNLOAD_DEADLINE_SECONDS = 120
DOWNLOAD_ATTEMPTS = 3
SOURCES = [
    'qemu/nikon-z8-lab.c',
    'qemu/nikon-z8-pixels.h',
    'qemu/nikon-z8-raw-pixels.h',
    'qemu/nikon-z8-pcie.h',
    'qemu/nikon-z8-d980.h',
    'qemu/nikon-z8-jpeg.h',
    'qemu/nikon-z8-jpegdec.h',
    'qemu/nikon-z8-wave5.h',
    'qemu/nikon-wave5-codec.h',
    'qemu/nikon-wave5-decode.h',
    'qemu/nikon-z8-audio-tx.h',
    'qemu/nikon-z8-stm32.h',
    'qemu/nikon-z8-toplcd.h',
    'qemu/nikon-expeed-dsp-boot.h',
    'qemu/nikon-expeed-lossless.h',
    'qemu/prepare_source.py',
    'qemu/apply_unified_11.py',
    'qemu/overlay/nikon-z8-scanout-live.h',
    'qemu/overlay/nikon-z8-dynamic-bayer.h',
    'qemu/overlay/nikon-z8-imu.h',
    'qemu/overlay/nikon-z8-lens.h',
    'qemu/overlay/nikon-z8-dwc3.h',
    'qemu/overlay/nikon-z8-usb.h',
    'qemu/overlay/nikon-z8-usbhost.h',
    'plugins/z8trace.c',
]


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def verified_archive(work, supplied=None):
    """Never use an unverified cache or replace an explicit user archive."""
    archive = supplied.resolve() if supplied else work / f'qemu-{VERSION}.tar.xz'
    if archive.exists() and digest(archive) == SHA256:
        return archive
    if supplied:
        if not archive.exists():
            raise FileNotFoundError('Requested archive does not exist')
        raise RuntimeError('Upstream QEMU archive SHA-256 mismatch')
    url = f'https://download.qemu.org/qemu-{VERSION}.tar.xz'
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        print(f'Downloading original upstream QEMU {VERSION} ({attempt}/{DOWNLOAD_ATTEMPTS})', flush=True)
        temporary = None
        try:
            # Keep a previous cache untouched until a complete replacement is verified.
            with tempfile.NamedTemporaryFile(dir=archive.parent, prefix=archive.name + '.',
                                             suffix='.part', delete=False) as output:
                temporary = Path(output.name)
                deadline = time.monotonic() + DOWNLOAD_DEADLINE_SECONDS
                with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if time.monotonic() > deadline:
                            raise TimeoutError('QEMU archive download exceeded its time budget')
                        if not chunk:
                            break
                        output.write(chunk)
            if digest(temporary) != SHA256:
                raise RuntimeError('Upstream QEMU archive SHA-256 mismatch')
            temporary.replace(archive)
            return archive
        except (OSError, RuntimeError) as exc:
            if attempt == DOWNLOAD_ATTEMPTS:
                raise RuntimeError(f'Unable to obtain verified QEMU archive after {attempt} attempts') from exc
            time.sleep(attempt)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def _build_env():
    env = os.environ.copy()
    if sys.platform == 'darwin':
        hb_pc = [
            '/opt/homebrew/opt/jpeg-turbo/lib/pkgconfig',
            '/opt/homebrew/lib/pkgconfig',
            '/usr/local/opt/jpeg-turbo/lib/pkgconfig',
            '/usr/local/lib/pkgconfig',
        ]
        existing = env.get('PKG_CONFIG_PATH', '')
        parts = [p for p in hb_pc if Path(p).is_dir()]
        if existing:
            parts.append(existing)
        if parts:
            env['PKG_CONFIG_PATH'] = ':'.join(parts)
    return env


def build_trace_plugin(source, build, env):
    plugin_src = ROOT / 'plugins/z8trace.c'
    inc_dir = source / 'include/plugins'
    if not plugin_src.is_file() or not inc_dir.is_dir():
        return None
    out_ext = '.dylib' if sys.platform == 'darwin' else '.so'
    out_path = build / f'libz8trace{out_ext}'
    try:
        glib_cflags = subprocess.check_output(['pkg-config', '--cflags', 'glib-2.0'], env=env, text=True).split()
        glib_libs = subprocess.check_output(['pkg-config', '--libs', 'glib-2.0'], env=env, text=True).split()
    except (OSError, subprocess.CalledProcessError):
        return None
    flags = ['-dynamiclib', '-undefined', 'dynamic_lookup'] if sys.platform == 'darwin' else ['-shared']
    cmd = [
        env.get('CC', 'cc').split()[0],
        '-std=c11', '-O2', '-fPIC', '-fvisibility=hidden',
        *flags,
        f'-I{inc_dir}',
        *glib_cflags,
        str(plugin_src),
        '-o', str(out_path),
    ]
    if sys.platform != 'darwin':
        cmd += glib_libs
    subprocess.run(cmd, env=env, check=True)
    return out_path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work-dir', type=Path, default=ROOT / '.build')
    p.add_argument('--archive', type=Path, help='Optional pre-downloaded original upstream tarball')
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--prepare-only', action='store_true', help='Extract and apply overlay without compiling')
    p.add_argument('--extra-cflags', default=None, help='Optional extra C compiler flags passed to QEMU configure')
    p.add_argument('--lto', action='store_true', help='Enable link-time optimization (--enable-lto) in QEMU configure')
    p.add_argument('--reconfigure', action='store_true', help='Force re-running QEMU configure even if build.ninja exists')
    a = p.parse_args()
    if os.name == 'nt':
        p.error('Build in Linux, macOS, or an explicitly selected WSL distribution')
    if not 1 <= a.jobs <= 64:
        p.error('--jobs must be 1..64')
    work = a.work_dir.resolve()
    work.mkdir(parents=True, exist_ok=True)
    archive = verified_archive(work, a.archive)
    source = work / f'qemu-{VERSION}'
    marker = source / '.wonderlantern-extracted'
    if not marker.exists() or marker.read_text().strip() != SHA256:
        def source_filter(member, destination):
            # Upstream EDK2 contains host-header links for a separate ROM build.
            # They are unnecessary for this ARM emulator; never extract links
            # pointing outside the verified source archive's destination.
            try:
                return tarfile.data_filter(member, destination)
            except (tarfile.AbsoluteLinkError, tarfile.LinkOutsideDestinationError):
                return None
        with tarfile.open(archive, 'r:xz') as t:
            t.extractall(work, filter=source_filter)
        marker.write_text(SHA256 + '\n')
    subprocess.run(['python3', str(ROOT / 'qemu/prepare_source.py'), str(source)], check=True)
    if a.prepare_only:
        print('Prepared unified QEMU 11.1.1 source tree: ' + str(source), flush=True)
        return
    build = work / 'build'
    build.mkdir(exist_ok=True)
    env = _build_env()
    options = [
        '--target-list=aarch64-softmmu',
        '--disable-docs',
        '--disable-tools',
        '--disable-user',
        '--disable-werror',
        '--disable-gtk',
        '--disable-sdl',
        '--disable-vnc',
        '--disable-opengl',
        '--disable-guest-agent',
        '--disable-slirp',
        '--disable-rust',
        '--disable-debug-info',
        '--enable-plugins',
    ]
    if a.extra_cflags:
        options.append(f'--extra-cflags={a.extra_cflags}')
    if a.lto:
        options.append('--enable-lto')
    if sys.platform == 'darwin':
        options.extend(['--disable-cocoa', '--disable-pvg'])
        py = shutil.which('python3.11') or shutil.which('python3.14') or sys.executable
        options.insert(0, f'--python={py}')
    if a.reconfigure or not (build / 'build.ninja').exists():
        subprocess.run([str(source / 'configure'), *options], cwd=build, env=env, check=True)
    subprocess.run(['ninja', '-j', str(a.jobs), 'qemu-system-aarch64'], cwd=build, env=env, check=True)
    binary = build / 'qemu-system-aarch64'
    plugin = build_trace_plugin(source, build, env)
    manifest = dict(
        qemu_version=VERSION,
        upstream_archive_sha256=SHA256,
        binary=str(binary),
        binary_sha256=digest(binary),
        trace_plugin=str(plugin) if plugin and plugin.exists() else None,
        sources={name: digest(ROOT / name) for name in SOURCES},
        configure=options,
    )
    destination = ROOT / '.local/build-manifest.json'
    destination.parent.mkdir(exist_ok=True)
    destination.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    subprocess.run([str(binary), '--version'], check=True)
    print('Build manifest: ' + str(destination), flush=True)


if __name__ == '__main__':
    main()
