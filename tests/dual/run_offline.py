#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Discover dual-system tests with Python network and usbmux connections disabled."""
import argparse
from pathlib import Path
import sys
import unittest


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise RuntimeError("dual host tests cannot connect to a device or network")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", help="one test filename in this directory")
    args = parser.parse_args()
    folder = Path(__file__).resolve().parent
    if args.only and args.only not in {p.name for p in folder.glob("test_*.py")}:
        parser.error("unknown dual test filename")
    sys.addaudithook(offline)
    cases = unittest.defaultTestLoader.discover(str(folder), pattern=args.only or "test_*.py")
    if not cases.countTestCases():
        parser.error("empty dual test selection")
    return not unittest.TextTestRunner(verbosity=1).run(cases).wasSuccessful()


if __name__ == "__main__":
    sys.exit(main())
