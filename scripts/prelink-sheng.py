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
LAYOUT_SHA = "3cb3a835d28fd2a345d5f5e1e1a60feb6c8cdddf63206690eeb2999b40d41de1"
EMITTER_SHA = "ee4558109dacd75202a439329514c5aedaacad6dafe25952133a780def34e8c7"


HID_ORIGINAL = "0xfffffe000b8b3ce8"
HID_NAME = "_kext_assertions_enable"
sys.path.insert(0, str(PROOF.parent))
import sheng_panic_hook as panic_hook


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify(kit, path):
    with path.open("rb") as source:
        check(hashlib.file_digest(source, "sha256").hexdigest() == KERNEL, "expected the J820AP kernelcache")
    record = json.loads(PROOF.read_text())
    check(record["inputs"] == {"kernelcache_sha256": KERNEL, "entry": "com.apple.kernel"}
          and record["sites"] == [] and len(record["data"]) == 2, "unexpected prelink inputs")
    flag, hook = record["data"]
    check(flag.get("original") == HID_ORIGINAL and flag.get("native_symbol") == HID_NAME
          and flag.get("clients") == {"com.apple.iokit.IOHIDFamily": 1}
          and flag.get("addend", 0) == 0 and flag.get("evidence"), "unexpected IOHID assertion binding")
    check(hook.get("original") == panic_hook.ORIGINAL and hook.get("native_symbol") == panic_hook.HOOK
          and hook.get("clients") == {owner: 1 for owner in panic_hook.SITES}
          and hook.get("addend", 0) == 0 and hook.get("evidence"), "unexpected panic hook binding")
    anchors = record["functions"]
    check(len(anchors) == len({v["native_symbol"] for v in anchors}) ==
          len({v["original"] for v in anchors}) == 13, "ambiguous sheng identities")
    # This is additional evidence for a pinned tool, never a replacement for
    # its fixtures. Reconcile new upstream records before using a newer kit.
    for path in (kit / "fixtures").glob("fileset-*-symbols.json"):
        data = json.loads(path.read_text())
        if data["inputs"]["kernelcache_sha256"] == KERNEL:
            check(all(v["original"] not in (HID_ORIGINAL, panic_hook.ORIGINAL)
                      for v in data["functions"] + data.get("data", [])),
                  "duplicate J820AP data identity, review upstream fixtures")
            existing = {v["original"] for v in data["functions"]}
            check(not existing.intersection(v["original"] for v in anchors),
                  "duplicate J820AP identity, review upstream fixtures")
    return {v["original"]: v["native_symbol"] for v in anchors}


def install_layout(tool):
    """Install only in the temporary, revision-checked tool used for 24A446."""
    module = tool / "fileset_layout.py"
    check(hashlib.sha256(module.read_bytes()).hexdigest() == LAYOUT_SHA and
          hashlib.sha256((tool / "fileset_segmented.py").read_bytes()).hexdigest() == EMITTER_SHA,
          "review sheng layout with this XnuPrelink revision")
    text = module.read_text()
    hook = "        data_deferred = self.place_data()"
    marker = "                address = self.roots['__DATA']['va']"
    check(text.count(hook) == text.count(marker) == 1, "unrecognized J820AP layout")
    text = text.replace(hook, "        from sheng_j820_layout import place\n        data_deferred = place(self)")
    text = text.replace(marker, "                address = self.end('__DATA')")
    module.write_text(text)
    shutil.copyfile(PROOF.parent / "sheng_j820_layout.py", tool / "sheng_j820_layout.py")


def main():
    args = sys.argv[1:]
    kit = Path.cwd() / "kits/XnuPrelink"
    check(args.count("--prelinked") == args.count("--output") == 1, "expected a core build request")
    check(args.count("--fileset-reference") == args.count("--kernel") == 1
          and args.count("--allow-missing") == 1, "expected J820AP profile with a release reference")
    cache = Path(args[args.index("--prelinked") + 1])
    expected = verify(kit, cache)
    sys.path.insert(0, str(kit))
    from kc_image import Image
    reference = Path(args[args.index("--fileset-reference") + 1])
    from sheng import sheng_ioa2
    donor = Image(cache.read_bytes())
    sheng_ioa2.check_donor(donor, Image)
    from sheng import sheng_software_aes
    sheng_software_aes.check_donor(donor, Image)
    panic_hook.check_reference(donor, Image(reference.read_bytes()), Image)
    del donor
    native = Image(Path(args[args.index("--kernel") + 1]).read_bytes())
    panic_hook.check_native(native, native.fixups())
    output = Path(args[args.index("--output") + 1])
    with tempfile.TemporaryDirectory(prefix="sheng-j820ap-") as work:
        tool = Path(work) / "XnuPrelink"
        shutil.copytree(kit.resolve(strict=True), tool,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", ".DS_Store"))
        shutil.copyfile(PROOF, tool / "fixtures" / PROOF.name)
        install_layout(tool)
        subprocess.run([sys.executable, "-B", tool / "emit_prelink.py", *args], check=True)
    compiled = json.loads(output.with_suffix(".map.json").read_text())
    panic_hook.check_profile(json.loads(output.with_suffix(".json").read_text()))
    for original, symbol in expected.items():
        check(compiled["functions"].get(original, {}).get("name") == symbol,
              f"missing or mismatched J820AP binding for {symbol}")
    flag = compiled["data"].get(HID_ORIGINAL, {})
    check(flag.get("name") == HID_NAME and flag.get("how") == "reviewed",
          "missing or mismatched IOHID assertion flag")
    image = Image(output.read_bytes())
    panic_hook.check_image(image, Image, compiled, native)
    print("verified IOAudio2", sheng_ioa2.check_image(image, Image))
    print("verified SoftwareAES", sheng_software_aes.check_image(image, Image))
    print("verified 13 J820AP function bindings and 2 data bindings")


if __name__ == "__main__":
    main()
