#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Reproduce the six 7f6bdc6 NativeMetal source trees from the local pinned archive."""
import argparse
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import tomllib

DEVICE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(DEVICE / "scripts"))
from sheng_graphics import LEGACY, SELECTOR, Profile
from sheng_graphics.recipe import RECIPE, tree_digest, verify_receipt


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--tree", type=Path, required=True, help="assembled sheng tree")
    cli.add_argument("--metal", type=Path, required=True, help="local 19d7e705 NativeMetal repository")
    cli.add_argument("--receipt", type=Path, help="optional existing tablet-runtime.json")
    args = cli.parse_args()
    expand = runpy.run_path(str(DEVICE / "scripts/build-sheng-runtime.py"))["metal_sources"]
    expected = tomllib.loads((DEVICE / RECIPE / "equivalence.toml").read_text())
    os.environ.update(SHENG_NATIVE_METAL_SOURCE=str(args.metal.resolve(strict=True)),
                      GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="file")
    for flag in LEGACY:
        os.environ.pop(flag, None)
    for profile in Profile:
        os.environ[SELECTOR] = profile.label
        with tempfile.TemporaryDirectory(prefix="sheng-graphics-") as temp:
            source = expand(args.tree, Path(temp))
            report = json.loads((Path(temp) / "sources.json").read_bytes())
            digest = tree_digest(source)
            if (verify_receipt(DEVICE, report, report["original"]) != profile
                    or digest != expected[profile.label]["output"]):
                raise ValueError("unexpected graphics output: " + profile.label)
            print(profile.label, len(report["patches"]), digest)
    if args.receipt:
        report = json.loads(args.receipt.read_bytes())["graphics"]
        print("Existing graphics receipt:", verify_receipt(DEVICE, report, report["original"]).label)


if __name__ == "__main__":
    main()
