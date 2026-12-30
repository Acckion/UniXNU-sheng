#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Create a separate NativeMetal source tree with only upstream PR 138.

The default sheng build never calls this tool. It does not modify submodules,
build configuration, or the caller's environment.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory

DEVICE = Path(__file__).resolve().parents[2]
PATCH = DEVICE / "patches/tablet-gpu/comparison/native-metal-138.patch"
PATH = "cpp/pm4-a740/src/emitter.cpp"
BASE = "6e484f522ef620d1fa93a58a32f3f27ea054b43e"
MERGED = "19d7e705ad716b3659908a7bc2eb7536de0b65e0"
PRE = "b5b619f814b87c1d6e52b5f049f10d866363cb45afffbf30000e4cd0fcd498b8"
POST = "a5c3597160a2dc1022916d06f3cdeef71f5628bd48b67ff1a029c8181f744ed4"
PATCH_HASH = "b12117db712a84b0b8e19989f9e37577237160e1c9201f778272bc80d3413ec6"
VARIANT = BASE + "+pr138-" + POST[:12]


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def prepare(source, output):
    require(not output.is_symlink(), "output may not be a symlink")
    source = source.resolve(strict=True)
    output = output.resolve()
    require(not output.exists(), "use an unused output directory")
    require(not output.is_relative_to(source) and not output.is_relative_to(DEVICE),
            "place the comparison tree outside NativeMetal and the device checkout")
    git = ["git", "-C", str(source)]
    head = subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip()
    require(head == BASE, f"expected NativeMetal {BASE}, got {head}")
    require(digest(PATCH) == PATCH_HASH, "the optional patch differs from the reviewed file")
    archive = subprocess.check_output(git + ["archive", "--format=tar", BASE])
    with TemporaryDirectory(prefix=".gpu-138-", dir=output.parent) as work:
        tree = Path(work) / "NativeMetal"
        tree.mkdir()
        with tarfile.open(fileobj=BytesIO(archive), mode="r:") as tar:
            for member in tar:
                target = tree / member.name
                require(target.resolve().is_relative_to(tree), "bad source path")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                require(member.isfile(), "unexpected archive entry")
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as out:
                    out.write(tar.extractfile(member).read())
                target.chmod(0o755 if member.mode & 0o111 else 0o644)
        require(digest(tree / PATH) == PRE, "wrong base emitter")
        require("BSD-2-Clause-Patent" in (tree / "LICENSE").read_text(), "missing NativeMetal license")
        subprocess.run(["git", "apply", "--no-index", "--whitespace=error", str(PATCH)], cwd=tree, check=True)
        require(digest(tree / PATH) == POST, "unexpected patched emitter")
        (tree / ".driver-rev").write_text(VARIANT + "\n")
        info = {"source": BASE, "original_merge": MERGED, "driver_rev": VARIANT,
                "patch_sha256": PATCH_HASH, "emitter_sha256": POST}
        (tree / ".tablet-gpu.json").write_text(json.dumps(info, indent=2) + "\n")
        require(not output.exists() and not output.is_symlink(), "output already exists")
        tree.rename(output)
    return info


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, required=True, help="NativeMetal checkout")
    ap.add_argument("--output", type=Path, required=True, help="new directory outside both repositories")
    args = ap.parse_args()
    try:
        print(json.dumps(prepare(args.source, args.output), indent=2))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        ap.exit(1, f"cannot prepare comparison source: {exc}\n")
