# SPDX-License-Identifier: GPL-3.0-only
"""Local host regressions. The optional image cases read three explicit inputs."""
import os
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

import lz4.block

import menu
import menu_payload as payload

ARGS = "native-source-storage=1 native-ufs-root=1 data-persist=2"
CONFIG = '''version = 1
[boot]
timeout = 1
default = "xnu"
[kits]
autoload = false
[[entry]]
id = "xnu"
title = "Boot"
type = "xnu"
path = "Payloads/kernel.macho"
initrd = "Payloads/scratch-data.img"
args = "ARGS"
[[entry]]
id = "reset"
type = "action"
title = "Restart"
action = "reset"
[[entry]]
id = "shutdown"
type = "action"
title = "Power off"
action = "shutdown"
'''


def config(args=ARGS):
    return CONFIG.replace("ARGS", args).encode()


def sample(raw):
    part = lz4.block.compress(raw, store_size=False)
    header = struct.pack("<8s5I", b"KSHMLZ41", len(raw), 4 * payload.MIB, 1,
                         zlib.crc32(raw), len(part) + 36)
    return header + struct.pack("<II", zlib.crc32(header), len(part)) + part


class Policy(unittest.TestCase):
    def test_timeout_mapping(self):
        self.assertEqual(menu.menu_default("ipados"), ("Image-01", 1, "iPadOS 27"))
        self.assertEqual(menu.menu_default("android"), ("Image-00", 0, "Android"))
        for invalid in ("", "recovery", "Image-02", "other", None):
            with self.assertRaises(ValueError):
                menu.menu_default(invalid)

    def test_reject_unqualified_loader(self):
        candidate = bytearray(0x3000C0)
        with self.assertRaisesRegex(ValueError, "header"):
            menu.check_loader(candidate)
        candidate[56:60] = b"ARM\x64"
        struct.pack_into("<QQ", candidate, 8, 0xA7100000, len(candidate))
        with self.assertRaisesRegex(ValueError, "unqualified"):
            menu.check_loader(candidate)
        self.assertNotEqual(menu.UEFI, menu.LEGACY_UEFI)

    def test_limit(self):
        self.assertEqual(payload.compact_size(1), 136 * payload.MIB)
        self.assertEqual(payload.compact_size(171 * payload.MIB), 176 * payload.MIB)
        with self.assertRaises(ValueError):
            payload.compact_size(171 * payload.MIB + 1)
        self.assertEqual(menu.MAX_BLOB, 127921776)
        end = menu.PAGE + menu.INITRD + menu.MANIFEST_BYTES + menu.MAX_BLOB
        self.assertLessEqual(end, menu.LIMIT)
        self.assertGreater(end + 8, menu.LIMIT)

    def test_args(self):
        payload.check_config(config(), ARGS)
        for extra in ("data-reset=2", "data-persist=1", "autoreset=10", "ufsbench=1", "-erase"):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                value = ARGS + " " + extra
                payload.check_config(config(value), value)

    def test_extra_entry_and_wrong_report(self):
        with self.assertRaises(ValueError):
            payload.check_config(config() + b'[[entry]]\nid = "install"\n', ARGS)
        with self.assertRaises(ValueError):
            payload.check_config(config(), ARGS + " -v")

    def test_payload_fixtures(self):
        files = {p: b"fixture" for p in payload.FILES}
        files[payload.CONFIG] = config()
        files[payload.KERNEL] = b"\0".join(payload.MARKERS)
        policy = payload.check_kernel(files[payload.KERNEL])
        self.assertEqual(policy, dict(required_partition="darwin", darwin_markers=5,
                                      legacy_root_markers=0, live_gpt_checked=False))
        for bad in payload.BAD_MARKERS:
            with self.assertRaises(ValueError):
                payload.check_kernel(files[payload.KERNEL] + b"\0" + bad)
        meta = {field: payload.sha(files[key]) for key, field in payload.FIELDS.items()}
        meta["kernel_args"] = ARGS
        self.assertEqual(len(payload.validate_files(files, meta)), 8)
        with self.assertRaises(ValueError):
            payload.validate_files(dict(files, extra=b"unexpected"), meta)
        with self.assertRaises(ValueError):
            payload.validate_files(files, dict(meta, independent_storage_required="userdata"))
        for wrong in (b"kernel", files[payload.KERNEL] + b"\0no userdata partition"):
            fail = {**files, payload.KERNEL: wrong}
            with self.assertRaises(ValueError):
                payload.validate_files(fail, dict(meta, payload_kernel_sha256=payload.sha(wrong)))

    def test_lz4_integrity(self):
        raw = b"sample" * 512
        blob = sample(raw)
        self.assertEqual(payload.unpack(blob), raw)
        for offset in (0, 8, 12, 16, 20, 24, 28, 32, len(blob) - 1):
            bad = bytearray(blob)
            bad[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                payload.unpack(bytes(bad))
        for bad in (blob[:15], blob[:-1], blob + b"\0"):
            with self.assertRaises(ValueError):
                payload.unpack(bad)

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            existing = Path(tmp) / "existing"
            existing.write_text("preserve")
            with self.assertRaises(ValueError):
                menu.checked_output(existing)
            alias = Path(tmp) / "dangling"
            alias.symlink_to(Path(tmp) / "absent")
            with self.assertRaises(ValueError):
                menu.checked_output(alias)
            self.assertEqual(existing.read_text(), "preserve")
        with self.assertRaises(ValueError):
            menu.checked_output(menu.HERE / "should-never-exist.img")


@unittest.skipUnless(all(os.environ.get(k) for k in ("KSHIM_SOURCE", "MENU_SAMPLE", "STOCK_SAMPLE")),
                     "set KSHIM_SOURCE, MENU_SAMPLE and STOCK_SAMPLE for the offline fixture")
class LocalMenu(unittest.TestCase):
    target = os.environ.get("MENU_DEFAULT", "ipados")

    def test_profile_mismatch(self):
        kernel = self.tool.boot.parse(self.image)["kernel"]
        slot = self.tool.manifest.parse(kernel)["entries"][1]
        loader = menu.check_loader(kernel[slot["offset"]:slot["offset"] + slot["size"]])
        wrong = menu.UEFI if loader == menu.UEFI_16G else menu.UEFI_16G
        with self.assertRaisesRegex(ValueError, "different firmware"):
            menu.verify_header(self.tool, self.image, self.stock, self.target, wrong)

    def test_timeout_target(self):
        other = "android" if self.target == "ipados" else "ipados"
        table = self.tool.manifest.parse(self.tool.boot.parse(self.image)["kernel"])
        self.assertEqual(table["timeout_ms"], 5000)
        self.assertEqual(table["entries"][table["default_entry"]]["name"], menu.menu_default(self.target)[2])
        with self.assertRaises(ValueError):
            menu.verify_header(self.tool, self.image, self.stock, other)

    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.tool = menu.toolkit(Path(os.environ["KSHIM_SOURCE"]), Path(work.name))
        cls.stock = cls.tool.boot.parse(Path(os.environ["STOCK_SAMPLE"]).read_bytes())
        cls.image = bytearray(Path(os.environ["MENU_SAMPLE"]).read_bytes())

    def test_damaged_image(self):
        blob, length = menu.verify_header(self.tool, self.image, self.stock, self.target)
        kernel = self.tool.boot.parse(self.image)["kernel"]
        slot = self.tool.manifest.parse(kernel)["entries"][1]
        raw = kernel[slot["offset"]:slot["offset"] + slot["size"]]
        menu.check_loader(raw)
        for offset in (8, 56, 191, 192, len(raw) - 1):
            damaged = bytearray(raw)
            damaged[offset] ^= 1
            with self.subTest(byte=offset), self.assertRaises(ValueError):
                menu.check_loader(damaged)
        end = menu.PAGE + ((menu.INITRD + len(blob) + 7) & ~7)
        offsets = [32, menu.PAGE, menu.PAGE + 1024, menu.PAGE + 47643136,
                   menu.PAGE + 48300032, menu.PAGE + 52494336, menu.PAGE + 55644160,
                   end + 12, end + 16, end + 20, end + 268, end + 277, length - 1]
        if len(self.image) > length:
            offsets.append(len(self.image) - 1)
        for offset in offsets:
            with self.subTest(offset=offset):
                self.image[offset] ^= 1
                try:
                    with self.assertRaises(ValueError):
                        menu.verify_header(self.tool, self.image, self.stock, self.target)
                finally:
                    self.image[offset] ^= 1

    @unittest.skipUnless(os.environ.get("SHENG_V0_LEGACY"), "set SHENG_V0_LEGACY to the pinned v0 donor")
    def test_firmware_replacement(self):
        template = self.tool.boot.parse(Path(os.environ["SHENG_V0_LEGACY"]).read_bytes())
        legacy, dtb = self.tool.upstream.extract.gunzip(template["kernel"])
        self.assertEqual(payload.sha(legacy), menu.LEGACY_UEFI)
        kernel = self.tool.boot.parse(self.image)["kernel"]
        slot = self.tool.manifest.parse(kernel)["entries"][1]
        approved = kernel[slot["offset"]:slot["offset"] + slot["size"]]
        with tempfile.TemporaryDirectory() as tmp:
            fd = Path(tmp) / "volume.fd"
            fd.write_bytes(approved[192:])
            self.assertEqual(menu.prepare_loader(legacy, dtb, fd, True), approved)
            self.assertEqual(menu.prepare_loader(approved, dtb, None, True), approved)
            for candidate in ((legacy, dtb, None, True), (legacy, dtb, fd, False),
                              (legacy, dtb[:-1], fd, True), (legacy[:-1], dtb, fd, True)):
                with self.assertRaises(ValueError):
                    menu.prepare_loader(*candidate)
            for invalid in (approved[192:-1], legacy[192:], bytes(0x300000)):
                fd.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    menu.prepare_loader(legacy, dtb, fd, True)


if __name__ == "__main__":
    unittest.main()
