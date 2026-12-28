"""NativeMetal helpers verbatim from Kerfand/UniXNU-fuxi.
Source: scripts/build-fuxi-runtime.py at 5449614749f2d9ea230fdf8d51f4c715a8a56bfe.
The sheng wrapper supplies ROOT (new scratch directory) and script (core builder).
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys


def unixnu_checkout_root() -> Path:
    for cand in (ROOT, *ROOT.parents):
        if (cand / 'unixnu').is_file():
            return cand
    return ROOT


def run(*command, **kwargs):
    subprocess.run([str(part) for part in command], check=True, **kwargs)


def _find_native_metal_dir(device: Path) -> Path | None:
    nm_raw = os.environ.get('UNIXNU_NATIVEMETAL_DIR') or os.environ.get('NATIVE_METAL_DIR')
    for cand in (
        Path(nm_raw) if nm_raw else None,
        device.parent / 'NativeMetal',
        ROOT / 'drivers/NativeMetal',
        unixnu_checkout_root() / 'drivers/NativeMetal',
    ):
        if cand and cand.is_dir():
            return cand
    return None


def build_native_metal(target, pagesize, device, os_root=None):
    out_dir = ROOT / f'build/native-metal-plugin-{target}'
    bundle = out_dir / 'NativeAdrenoMetal.bundle'
    args = [
        '--target', target,
        '--out', bundle,
        '--pagesize', str(pagesize),
    ]
    ios_air_cache = os.environ.get('UNIXNU_IOS_AIR_CACHE', '1') == '1'
    if ios_air_cache and os_root is not None:
        args += ['--ios-air-cache', '--os-root', os_root]
    script('build-native-metal-plugin.py', *args)
    # Pack loose .nmir3 shaders into a single read-only NMAIRPK1 air-cache.nmpack file so
    # NGPUADD2 stays well below its 4096-entry limit and avoids per-file VNOP_FSYNC at boot,
    # then re-sign NativeAdrenoMetal.bundle so its CodeResources seal matches air-cache.nmpack.
    air_cache_dir = next(
        (p for p in (bundle / 'air-cache', bundle / 'Contents/Resources/air-cache') if p.is_dir()),
        None,
    )
    if air_cache_dir is not None and any(air_cache_dir.rglob('*.nmir3')):
        nm_dir = _find_native_metal_dir(device)
        pack_tool = nm_dir / 'cpp/air-to-nir/tools/pack_air_cache.py' if nm_dir else None
        if not pack_tool or not pack_tool.is_file():
            raise SystemExit(f'Missing NativeMetal pack_air_cache.py (nm_dir={nm_dir})')
        pack_out = air_cache_dir.parent / 'air-cache.nmpack'
        run(sys.executable, pack_tool, '--stage-dir', air_cache_dir, '--out', pack_out)
        shutil.rmtree(air_cache_dir)
        run('codesign', '--force', '--sign', '-', '--pagesize', str(pagesize),
            '--identifier', 'org.blu-sharky.NativeAdrenoMetal', bundle)
        run('codesign', '--verify', '--strict', bundle)
    return out_dir
