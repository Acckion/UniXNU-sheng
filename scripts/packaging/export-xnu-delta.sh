#!/usr/bin/env bash
# Export the bring-up delta at its existing position in the sheng iPadOS 27 list.
# Usage: export-xnu-delta.sh [configured output directory]
set -euo pipefail
board=$(cd "$(dirname "$0")/../.." && pwd)
out=${UNIXNU_OUT:-"$board/../UniXNU/out"}
config=${1:-"$out/sheng/ipados-27.0.1-24A446/sheng_ipados27"}
exec python3 -B - "$board" "$config" <<'PY'
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

board, build = [Path(a).resolve(strict=True) for a in sys.argv[1:]]
sys.path.insert(0, str(board / 'scripts'))
sys.path.insert(0, str(board / 'tools/workspace'))
from fuxi.alignment import DUAL, series_paths
from check_inputs import check_patches

work = (build / 'tree/.cache/xnu-work').resolve(strict=True)
receipt = json.loads((build / 'xnu-inputs.json').read_text())
source = Path(receipt['source']).resolve(strict=True)
series = series_paths(board, DUAL)
target = board / 'patches/xnu/sheng-ipados27-bringup.patch'
saved = receipt['patches']
# Use current board paths even when the receipt was made before the directory move.
paths = [Path(item['path']) for item in saved[:-len(series)]] + series
check_patches(paths, saved)
index = paths.index(target)
with tempfile.TemporaryDirectory(prefix='sheng-delta-') as tmp:
    # Only this private index changes. Leave the kernel checkout and its timestamps alone.
    stage = Path(tmp) / 'source'
    subprocess.run(['git', 'clone', '-q', '--shared', '--no-checkout', source, stage], check=True)

    def git(*args, data=None):
        return subprocess.run(['git', '-C', stage, *args], input=data, stdout=subprocess.PIPE,
                              check=True).stdout

    git('read-tree', receipt['commit'])
    for i, patch in enumerate(paths):
        if i == index:
            before = git('write-tree').decode().strip()
        git('apply', '--cached', '--whitespace=nowarn', patch)
    edits = git('--work-tree=' + str(work), '-c', 'core.filemode=false', 'diff', '--binary',
                '--no-ext-diff', '--diff-filter=M', '--', '.', ':(exclude)**/*.orig',
                ':(exclude)**/TrustCache/**', ':(exclude)**/DriverKit/**')
    if not edits:
        print('No tracked source edits. Keeping', target)
        sys.exit(0)
    git('apply', '--cached', '--whitespace=nowarn', '-', data=edits)
    after = git('write-tree')
    # A later patch may touch the same file. Remove its effect before exporting
    # and replay it to check that the new delta still composes at the old slot.
    for patch in reversed(paths[index + 1:]):
        git('apply', '--cached', '--reverse', '--whitespace=nowarn', patch)
    delta = git('diff', '--cached', '--binary', '--no-ext-diff', before)
    if not delta:
        sys.exit('Refusing to replace the bring-up patch with an empty diff')
    git('read-tree', before)
    git('apply', '--cached', '--whitespace=nowarn', '-', data=delta)
    for patch in paths[index + 1:]:
        git('apply', '--cached', '--whitespace=nowarn', patch)
    if git('write-tree') != after:
        sys.exit('Exported patch does not reproduce the edited source')
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        stream.write(delta)
    pending = Path(stream.name)
    try:
        pending.chmod(target.stat().st_mode & 0o777)
        os.replace(pending, target)
    finally:
        pending.unlink(missing_ok=True)
    print('Updated', target)
PY
