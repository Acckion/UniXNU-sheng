# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic J820AP binding checks. Real filesets run through prelink and menu verification."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from sheng import sheng_ioa2 as audio


def thunk(target, site, slide):
    pages = (slide >> 12) - ((site + 4) >> 12)
    page = 0x90000010 | (pages & 3) << 29 | ((pages >> 2) & 0x7ffff) << 5
    load = 0xf9400210 | ((slide & 4095) // 8) << 10
    moves = [op | ((target >> (16 * i)) & 65535) << 5
             for i, op in enumerate((0xd2800011, 0xf2a00011, 0xf2c00011, 0xf2e00011))]
    return struct.pack("<9I", 0xd503245f, page, load, *moves, 0x8b110210, 0xd61f0200)


class AudioBindings(unittest.TestCase):
    def test_targets_and_aliases(self):
        self.assertEqual(len({name for name, _, _ in audio.BINDINGS}), 46)
        self.assertEqual(len({dest for _, _, dest in audio.BINDINGS}), 39)
        self.assertEqual({slot for _, slot, _ in audio.BINDINGS},
                         {None, 14, 21, 44, 81, 82, 86, 87, 140, *range(168, 197)})
        self.assertEqual([dest for _, slot, dest in audio.BINDINGS if slot is None], list(audio.SPECIAL))
        mapping = {slot: value for _, slot, value in audio.BINDINGS if slot is not None}
        for _, slot, value in audio.BINDINGS:
            if slot is not None:
                self.assertEqual(mapping[slot], value)

    def test_linked_addresses_include_slide(self):
        for site in (0x101000, 0x304ffc):
            for _, _, offset in audio.BINDINGS:
                target, slide = audio.OUTPUT + offset, 0x201118
                self.assertEqual(audio.decode(thunk(target, site, slide), site, slide), target)

    def test_wrong_slide_and_instruction_rejected(self):
        image = thunk(audio.OUTPUT + audio.BINDINGS[0][2], 0x1000, 0x4440)
        with self.assertRaisesRegex(ValueError, "vm_kernel_slide"):
            audio.decode(image, 0x1000, 0x4448)
        for i in range(9):
            broken = bytearray(image)
            broken[4 * i] ^= 1
            with self.assertRaises(ValueError):
                audio.decode(broken, 0x1000, 0x4440)

    def test_generic_audio_constructor_rejected(self):
        old = 0xfffffff009f85bf0
        self.assertEqual(audio.OUTPUT + audio.BINDINGS[0][2], 0xfffffff00a084f70)
        self.assertFalse(any(audio.OUTPUT + value == old for _, _, value in audio.BINDINGS))
        self.assertNotEqual(audio.decode(thunk(old, 0x1000, 0x9000), 0x1000, 0x9000),
                            audio.OUTPUT + audio.BINDINGS[0][2])

    def test_missing_audio_and_unreviewed_profile(self):
        class Fake:
            base = audio.DONOR
            entries = {}

            def fixups(self):
                return {}

        with self.assertRaisesRegex(ValueError, "missing IOAudio2Family"):
            audio.check_donor(Fake(), None)
        with self.assertRaisesRegex(ValueError, "output collection base"):
            audio.check_image(Fake(), None)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "wrong.S"
            src.write_text(".text\n")
            with self.assertRaisesRegex(ValueError, "template"):
                audio.emit(src, src.with_name("out.S"))
            self.assertFalse(src.with_name("out.S").exists())


if __name__ == "__main__":
    unittest.main()
