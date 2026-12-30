#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host checks for the B1 packaging boundary. No device or OS volume needed."""
import hashlib
import os
from pathlib import Path
import plistlib
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import tablet_runtime as runtime
from sheng.brightness import b1


class BrightnessPackaging(unittest.TestCase):
    def test_display_stages_on_first_verified_mount_without_graphics(self):
        def selfcheck(argv, **kwargs):
            out = Path(argv[-1])
            out.mkdir()
            (out / runtime.CHECK).write_bytes(b"host fixture")

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            version = work / "System/Library/CoreServices/SystemVersion.plist"
            version.parent.mkdir(parents=True)
            version.write_bytes(plistlib.dumps({"ProductBuildVersion": "other"}))
            seed = work / "seed"
            seed.touch()
            settings = dict(target="ios27", build="24A446", page_size=16384, gpu_backend="native",
                            appsync=False, apple_auth_compat=False, data_ramdisk=seed,
                            wifi_launchd_cache=True, wifi_bin_prefix="wifi-bin",
                            wallpapers=list(runtime.wall.SETS))
            core = SimpleNamespace(os_mount=Mock(), script=Mock(), merge_launchd_cache=Mock())
            graphics, original_script = Mock(), core.script
            endpoint = work / "display"
            with (patch.dict(os.environ, SHENG_B1_ENDPOINT=str(endpoint)),
                  patch.object(runtime.subprocess, "run", side_effect=selfcheck),
                  patch.object(runtime, "sign_owner_program") as sign,
                  patch.object(runtime, "type_observer", return_value=True),
                  patch.object(b1, "stage", return_value={"adapter_sha256": "fixture"}) as display):
                report = runtime.install(core, work, settings, work, graphics, os_root=work)
                with self.assertRaisesRegex(ValueError, "unexpected OS build"):
                    with core.os_mount(None, None):
                        self.fail("unexpected OS reached the builder")
                display.assert_not_called()
                version.write_bytes(plistlib.dumps({"ProductBuildVersion": "24A446"}))
                for _ in range(2):
                    with core.os_mount(None, None):
                        self.assertEqual(report["display"], display.return_value)
                display.assert_called_once_with(work, endpoint, work / "extra" / b1.OVERLAY, sign)
                graphics.assert_not_called()
                original_script.assert_not_called()
                self.assertEqual(report["installer"], "stock")

    def test_reject_wrong_inputs_before_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original, endpoint, out = root / "usr" / b1.SERVICE, root / "input", root / "out"
            original.parent.mkdir(parents=True)
            original.write_bytes(b"host fixture")
            with self.assertRaisesRegex(ValueError, "OS display ABI"):
                b1.stage(root, endpoint, out, Mock())
            with patch.object(b1, "ORIGINAL_SHA256", runtime.digest(original)):
                with self.assertRaisesRegex(ValueError, "missing B1"):
                    b1.stage(root, endpoint, out, Mock())
                endpoint.write_bytes(b"wrong endpoint")
                with self.assertRaisesRegex(ValueError, "expected the 24A446"):
                    b1.stage(root, endpoint, out, Mock())
            self.assertFalse(out.exists())

    def test_kernel_and_display_names_match(self):
        board = Path(__file__).resolve().parents[2]
        lines = (board / "patches/xnu/sheng-display-only.patch").read_text().splitlines()
        added = "\n".join(line[1:] for line in lines if line.startswith("+"))
        self.assertNotIn("AppSync", added)
        self.assertNotIn("/sheng-b1/", added)
        image = added.replace('"', "\0").encode()
        b1.verify_kernel(image)
        for name in (b1.INSTALL_NAME, "/private/var/ngpu/sheng-backlight/libexec",
                     "/private/var/ngpu/sheng-backlight/lib"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "kernel path"):
                b1.verify_kernel(image.replace(name.encode() + b"\0", b"other\0"))

    def test_overlay_is_display_only(self):
        tool, lib = (b1.OVERLAY + "/" + path for path in (b1.SERVICE, b1.LIBRARY))
        endpoint = b"test display service\0" + b1.INSTALL_NAME.encode() + b"\0"
        adapter = (b"DisplayBrightnessFactorWithFade\0BKDisplayBrightnessController\0"
                   b"initBLControl:\0" + b1.INSTALL_NAME.encode() + b"\0")
        entries = {tool: (0o755, endpoint), lib: (0o755, adapter), "unrelated": (0o644, b"")}
        with patch.object(b1, "ENDPOINT_SHA256", hashlib.sha256(endpoint).hexdigest()):
            self.assertEqual(b1.verify_overlay(entries)["adapter_sha256"], hashlib.sha256(adapter).hexdigest())
            for case in ({tool: entries[tool]}, {lib: entries[lib]},
                         {**entries, b1.OVERLAY + "/extra": (0o755, b"")},
                         {**entries, tool: (0o755, b"different endpoint")},
                         {**entries, lib: (0o644, adapter)},
                         {**entries, lib: (0o755, b"wrong adapter")},
                         {**entries, lib: (0o755, adapter + b"installd")}):
                with self.subTest(case=case), self.assertRaises(ValueError):
                    b1.verify_overlay(case)


if __name__ == "__main__":
    unittest.main()
