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
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.tool = menu.toolkit(Path(os.environ["KSHIM_SOURCE"]), Path(work.name))
        cls.stock = cls.tool.boot.parse(Path(os.environ["STOCK_SAMPLE"]).read_bytes())
        cls.image = bytearray(Path(os.environ["MENU_SAMPLE"]).read_bytes())

    def test_damaged_image(self):
        blob, length = menu.verify_header(self.tool, self.image, self.stock)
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
                        menu.verify_header(self.tool, self.image, self.stock)
                finally:
                    self.image[offset] ^= 1


if __name__ == "__main__":
    unittest.main()
