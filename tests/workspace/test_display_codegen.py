#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare display and USB source outputs without an XNU build or a device."""
import hashlib
import json
from pathlib import Path
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from sheng_display import headers
from sheng_display.compiler import command

# Reviewed outputs of the original sheng generator at 7f6bdc6.
EXPECTED = {
    "24A446": {
        "header": "19abea9f8efd9aad96af8aac162f9a0b0cef6eb17191f2da6531febb486d83db",
        "usb_header": "d9bf68b14d2a34c3b21450d52ece7ddc8cffb495a2dbed63f10b9994e0c45027",
        "xhci_header": "690466d9df71010b77b302c85a090ec9df757f8b30d58459c9b957b7f448851a",
        "cpp": "350ce4750a7d3bd4dcb6f5e09f17b6c14f2304c87590c167cebbe217cd44c49c",
    },
    "26C5035r": {
        "header": "af421ffc55e2227f85c548d6e4bbe94c543925cb43144d90d50ec184c26a0d29",
        "usb_header": "ba87cd0e18eae3c358a6342492290aae0bb8267aa77d94e033ac3c0d7afcdaf6",
        "xhci_header": "ac94eb68cad831be9b6d1b5fc3ab86063e5d7cae865dfe63999297b0dceee101",
        "cpp": "350ce4750a7d3bd4dcb6f5e09f17b6c14f2304c87590c167cebbe217cd44c49c",
    },
}


def render(build):
    def fixture(name):
        return json.loads((SCRIPTS / "abi" / f"{name}-{build}.json").read_text())

    display = fixture("legacy-display")
    usb = fixture("usb-xdci")
    slots = [(int(target, 16), int(diversity, 16)) for target, diversity in display["slots"]]
    target = int(display["pure_target"], 16) if "pure_target" in display else slots[214][0]
    pure = {i for i, (t, _) in enumerate(slots) if t == target}
    usb_pure = {i for i, (t, _) in enumerate(usb["slots"]) if int(t, 16) == target}
    name = f"legacy-display-{build}.json"
    return {
        "header": headers.legacy_header(display, name, slots, pure, macos=build == "26C5035r"),
        "usb_header": headers.xdci_header(usb, usb_pure),
        "xhci_header": headers.xhci_header(fixture("usb-xhci")),
        "cpp": headers.support_source(display),
    }


class GeneratedSources(unittest.TestCase):
    def test_reviewed_outputs(self):
        for build, expected in EXPECTED.items():
            outputs = render(build)
            self.assertEqual(outputs.keys(), expected.keys())
            for name, text in outputs.items():
                with self.subTest(build=build, source=name):
                    self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), expected[name])

    def test_compiler_flags(self):
        args = ["clang", "-c", "old", "-o", "old.o", "-Xclang", "-Wall", "-Wextra",
                "-MF", "deps", "-MT", "target", "-MJ", "metadata", "-Xclang", "-fno-builtin"]
        record = {"arguments": args.copy(), "file": "old"}
        root = Path("root")
        cpp = ["-Wno-unused-parameter", "-Wno-unnecessary-virtual-specifier", "-Wno-c99-designator",
               "-Wno-reorder-init-list", "-Wno-deprecated-enum-enum-conversion"]
        for mode in ("cpp", "c", "asm"):
            with self.subTest(mode=mode):
                expected = ["clang", "-S" if mode == "asm" else "-c", "src", "-o", "dst",
                            "-Xclang", "-fno-builtin", "-Os", "-Wall", "-Wextra", "-Werror"]
                expected += ["-mgeneral-regs-only"] if mode == "c" else cpp
                expected += ["-I", str(root / ".cache/xnu-work/osfmk")]
                if mode == "c":
                    expected += ["-I", str(root / "kits/sheng")]
                result = command(record, root, "src", "dst", ["-Oz"], c=mode == "c", assembly=mode == "asm")
                self.assertEqual(result, expected + ["-Oz"])
                self.assertEqual(record["arguments"], args)


if __name__ == "__main__":
    unittest.main()
