#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host checks for the tablet build profile. No device, image or network needed."""
from hashlib import sha256
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from sheng import sheng_software_aes as service


class TabletService(unittest.TestCase):
    def test_provider_tree(self):
        src = ROOT / "package/SoftwareAES"
        self.assertEqual(sha256((src / "NativeAES.cpp").read_bytes()).hexdigest(), service.PROVIDER)
        self.assertTrue((src / "LICENSE").is_file())
        self.assertEqual(len(service.HEADER), 64)

    def test_wrong_source_or_header(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / "different.h"
            fake.write_bytes(b"different")
            with self.assertRaisesRegex(ValueError, "unexpected different"):
                service.check_sources(fake, fake)
            with self.assertRaisesRegex(ValueError, "unexpected different"):
                service.check_sources(ROOT / "package/SoftwareAES/NativeAES.cpp", fake)

    def test_wrong_build_rejected_before_parsing(self):
        for base in (service.DONOR, service.LINKED):
            image = SimpleNamespace(base=base, data=b"wrong collection")
            with self.assertRaisesRegex(ValueError, "wrong 24A446"):
                service.check_donor(image, None)

    def test_method_identity_matters_even_at_the_same_count(self):
        names = set(service.BASE_CALLS) | {m for m, _ in service.METHODS.values()}
        calls = set(service.BASE_CALLS) | {service.METHODS[i][0] for i in range(173, 181)}
        self.assertEqual(len(calls), 10)
        service.check_imports(names, calls | {"other"})
        for bad in (calls - {service.METHODS[175][0]},
                    calls - {service.METHODS[179][0]} | {service.METHODS[170][0]},
                    calls | {service.METHODS[170][0]}):
            with self.assertRaisesRegex(ValueError, "unexpected provider imports"):
                service.check_imports(names, bad)

    def test_unrelated_superclass_rejected(self):
        sym = {"__ZN9NativeAES10superClassE": 80}
        image = SimpleNamespace(base=service.LINKED)
        with self.assertRaisesRegex(ValueError, "missing provider superclass"):
            service.check_parent(image, {})
        for name in ("__ZN16IOAESAccelerator10gMetaClassE", "__ZN19IOCryptoAccelerator10gMetaClassE"):
            address = service.LINKED + service.DATA[name]
            def read(where, size):
                self.assertEqual((where, size), (80, 8))
                return struct.pack("<Q", address)
            image.read = read
            if name.startswith("__ZN16"):
                service.check_parent(image, sym)
            else:
                with self.assertRaisesRegex(ValueError, "superclass does not match"):
                    service.check_parent(image, sym)


if __name__ == "__main__":
    unittest.main()
