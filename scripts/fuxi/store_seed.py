# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The fuxi Store layout for a new, local data-seed image only.

Directory list from Kerfand/UniXNU-fuxi at 46ca35c, scripts/
prepare-fuxi-data-seed.py lines 157-164. The signed OS manages the
contents, group registration, users and permissions after startup.
"""
import os

PARENTS = (
    'containers/Bundle', 'containers/Data/InternalDaemon',
    'containers/Data/System', 'containers/Shared/SystemGroup',
    'containers/Temp',
    'mobile/Containers/Data/Application',
    'mobile/Containers/Data/InternalDaemon',
    'mobile/Containers/Data/PluginKitPlugin',
    'mobile/Containers/Shared/AppGroup',
    'mobile/Containers/Temp',
)


def prepare(seed):
    """Create only the fixed parent list. Stay on the scratch mount."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    root = os.open(seed, flags)
    new = []
    try:
        dev = os.fstat(root).st_dev
        for name in PARENTS:
            fd = os.dup(root)
            try:
                prefix = []
                for part in name.split('/'):
                    prefix.append(part)
                    if not part or part in ('.', '..'):
                        raise ValueError('bad seed component')
                    try:
                        child = os.open(part, flags, dir_fd=fd)
                    except FileNotFoundError:
                        # The installer supplies both top-level domains.
                        if len(prefix) == 1:
                            raise ValueError('missing Data seed domain') from None
                        os.mkdir(part, mode=0o755, dir_fd=fd)
                        new.append('/'.join(prefix))
                        child = os.open(part, flags, dir_fd=fd)
                    os.close(fd)
                    fd = child
                    if os.fstat(fd).st_dev != dev:
                        raise ValueError('unexpected submount')
            finally:
                os.close(fd)
    finally:
        os.close(root)
    return new
