# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Use each 24A446 CAML layout, sharing only byte-identical image sources."""
from pathlib import Path
import re
import runpy
import struct
import xml.etree.ElementTree as ET

SETS = {'ipados27': 'wallpaper', 'ipados27-floating': 'wallpaper-floating'}


def require(ok, text):
    if not ok:
        raise ValueError(text)


def make_layout(tree, root, profile, standard, small):
    path, names = runpy.run_path(str(tree / 'scripts/make-wallpaper-overlay.py'))['PROFILES'][profile]
    require(path.count('1032w-1376h') == 2, 'expected the 1032-point source')
    primary = root / path
    small.mkdir()
    counts = {}
    for source, dest in [(primary, standard), (root / path.replace('1032w-1376h', '834w-1210h'), small)]:
        outputs = {k: (source / k).read_bytes() for k in ('index.xml', 'assetManifest.caml')}
        xml = (source / 'main.caml').read_text()
        wanted = set()
        for encoded, stem in names.items():
            key = f'assets/{encoded}.HEIC'
            raw = key.replace('%20', ' ')
            require(key in xml and (primary / raw).read_bytes() == (source / raw).read_bytes(),
                    f'image mismatch for {key}')
            png = stem + '.png'
            wanted.add(png)
            pixels = (standard / png).read_bytes()
            require(pixels.startswith(b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR') and len(pixels) >= 33
                    and min(struct.unpack_from('>II', pixels, 16)) > 0 and
                    pixels.endswith(b'\x00\x00\x00\x00IEND\xaeB\x60\x82'), 'invalid PNG ' + png)
            outputs[png] = pixels
            for prefix in ('', '/'):
                xml = xml.replace('"' + prefix + key + '"', '"' + prefix + png + '"')
        ET.fromstring(xml)
        refs = re.findall(r'"(?:/)?([^"]+?\.png)"', xml)
        require(not re.search(r'\.hei[cf]\b', xml, re.I) and set(refs) == wanted,
                f'incomplete wallpaper layout for {dest.name}')
        outputs['main.caml'] = xml.encode()
        for name, data in outputs.items():
            if dest == small:
                (dest / name).write_bytes(data)
            else:
                require((dest / name).read_bytes() == data, 'inconsistent original ' + name)
        require({p.name for p in dest.iterdir() if p.name != '.DS_Store'} == set(outputs),
                'unexpected wallpaper content')
        counts[SETS[profile] + ('-834' if dest == small else '')] = dict(
            files=len(outputs), images=len(wanted), references=len(refs))
    require((small / 'main.caml').read_bytes() != (standard / 'main.caml').read_bytes(),
            'the two screen layouts should be distinct')
    return counts
