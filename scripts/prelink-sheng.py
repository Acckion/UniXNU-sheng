#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Use the stock XnuPrelink matcher with reviewed J820AP identities in a private copy."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

KERNEL = "38e6d9fa5f789b8228f4617ef4c6d2a3fd8ab564abdc9b62920f1db53fc1780a"
PROOF = Path(__file__).resolve().parent / "sheng-prelink/fileset-24A446-sheng-symbols.json"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify(kit, path):
    with path.open("rb") as source:
        check(hashlib.file_digest(source, "sha256").hexdigest() == KERNEL, "expected the J820AP kernelcache")
    record = json.loads(PROOF.read_text())
    check(record["inputs"] == {"kernelcache_sha256": KERNEL, "entry": "com.apple.kernel"}
          and record["data"] == record["sites"] == [], "unexpected prelink inputs")
    anchors = record["functions"]
    check(len(anchors) == len({v["native_symbol"] for v in anchors}) ==
          len({v["original"] for v in anchors}) == 13, "ambiguous sheng identities")
    # This is additional evidence for a pinned tool, never a replacement for
    # its fixtures. Reconcile new upstream records before using a newer kit.
    for path in (kit / "fixtures").glob("fileset-*-symbols.json"):
        data = json.loads(path.read_text())
        if data["inputs"]["kernelcache_sha256"] == KERNEL:
            existing = {v["original"] for v in data["functions"]}
            check(not existing.intersection(v["original"] for v in anchors),
                  "duplicate J820AP identity, review upstream fixtures")
    return {v["original"]: v["native_symbol"] for v in anchors}


def main():
    args = sys.argv[1:]
    kit = Path.cwd() / "kits/XnuPrelink"
    check(args.count("--prelinked") == args.count("--output") == 1, "expected a core build request")
    expected = verify(kit, Path(args[args.index("--prelinked") + 1]))
    output = Path(args[args.index("--output") + 1])
    with tempfile.TemporaryDirectory(prefix="sheng-j820ap-") as work:
        tool = Path(work) / "XnuPrelink"
        shutil.copytree(kit.resolve(strict=True), tool,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", ".DS_Store"))
        shutil.copyfile(PROOF, tool / "fixtures" / PROOF.name)
        subprocess.run([sys.executable, "-B", tool / "emit_prelink.py", *args], check=True)
    compiled = json.loads(output.with_suffix(".map.json").read_text())
    for original, symbol in expected.items():
        check(compiled["functions"].get(original, {}).get("name") == symbol,
              f"missing or mismatched J820AP binding for {symbol}")
    print("verified 13 J820AP bindings")


if __name__ == "__main__":
    main()
