# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Fuxi's source fingerprint with an explicit list for the sheng package."""
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVISION = '6721554e9f47249c95f2895f1f7b8e636168aee5'
PIN = '2c23721f724d92605f0dd89c690a242877bc59115bcea421c46ef733c8e8a202'

# Unmodified, Kerfand/UniXNU-fuxi 46ca35c scripts/build-fuxi-runtime.py 468-494.
_CACHE_SKIP_DIRS = {'.git', 'deps', 'out', 'target', '__pycache__', 'build', '.cache'}


def _hash_path(h, base: Path, path: Path):
    if path.is_file():
        rel = path.relative_to(base).as_posix() if path != base else path.name
        h.update(b'F\0' + rel.encode() + b'\0')
        with path.open('rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
        h.update(b'\0')
    elif path.is_dir():
        for root, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d not in _CACHE_SKIP_DIRS)
            root_p = Path(root)
            for name in sorted(files):
                if name.endswith('.pyc'):
                    continue
                fp = root_p / name
                if fp.is_symlink() or not fp.is_file():
                    continue
                rel = fp.relative_to(base).as_posix()
                h.update(b'F\0' + rel.encode() + b'\0')
                with fp.open('rb') as f:
                    for chunk in iter(lambda: f.read(1 << 20), b''):
                        h.update(chunk)
                h.update(b'\0')


def fingerprint():
    manifest = (ROOT / 'source.json').read_bytes()
    if hashlib.sha256(manifest).hexdigest() != PIN:
        raise ValueError('source manifest changed')
    source = json.loads(manifest)
    if source['revision'] != REVISION:
        raise ValueError('wrong driver revision')
    for fragment in source['ranges']:
        lo, hi = fragment['span']
        first = fragment['local_first'] - 1
        rows = (ROOT / fragment['local']).read_bytes().splitlines(keepends=True)
        data = b''.join(rows[first:first + hi - lo + 1])
        if hashlib.sha256(data).hexdigest() != fragment['sha256']:
            raise ValueError('changed upstream range in ' + fragment['local'])
    h = hashlib.sha256()
    for name in ('source.json', 'scripts/build-compat.py', 'scripts/source.py', 'store-start.c',
                 'compat/compat_policy.h', 'compat/startup.h',
                 'compat/AppleAuthStoreCompat.h', 'compat/AppleAuthStoreCompat.mm'):
        path = ROOT / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError('missing or redirected owner source')
        _hash_path(h, ROOT, path)
    return h.hexdigest()
