# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the sheng Data UUID without recording a per-installation identifier."""
import runpy
import uuid


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def volume_id(logical, extents):
    require(logical == 215 << 30 and extents and extents[0][0] == 0
            and bytes(extents[0][1][32:36]) == b'NXSB', 'expected a 215 GiB APFS Data seed')
    identities = set()
    for _, data in extents:
        require(len(data) % 4096 == 0, 'unaligned seed extent')
        for off in range(0, len(data), 4096):
            if bytes(data[off+32:off+36]) == b'APSB':
                identities.add(bytes(data[off+240:off+256]))
    require(len(identities) == 1 and bytes(16) not in identities,
            'need exactly one nonzero APFS Data volume identity')
    return str(uuid.UUID(bytes=identities.pop())).upper()


def check_binding(identity, config, header, kernel):
    for content, prefix, label in (
            (config, 'CONFIG_XNU_OWNER_DATA_VOLUME_UUID=', 'kernel configuration'),
            (header, '#define XNU_OWNER_DATA_VOLUME_UUID ', 'generated kernel header')):
        entries = [s.strip() for s in content.splitlines() if s.strip().startswith(prefix)]
        require(entries == [prefix + '"' + identity + '"'],
                label + ' differs from Data seed. Rebuild kernel with --data-ramdisk.')
    require(kernel.count(identity.encode('ascii') + b'\0') == 1,
            'kernel must reference the selected Data volume exactly once. Rebuild with --data-ramdisk.')


def verify(tree, packed, kernel):
    require(0 < len(packed) <= 256 << 20, 'Data seed length out of bounds')
    decoder = runpy.run_path(str(tree / 'drivers/DarwinBoot/Test/packed_ramdisk.py'))
    identity = volume_id(*decoder['regions'](packed))
    check_binding(identity, (tree.parent / '.config').read_text(),
                  (tree / 'build/xnu/owner-data-volume.h').read_text(), kernel)
    return True
