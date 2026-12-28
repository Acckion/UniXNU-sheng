#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the fuxi USB protection and Iris codec paths without a device or a writable checkout."""
import argparse
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

PINS = {"QcomDwc3": "7a21e1b48442ff8db3d055eef04764955649837f",
        "QcomIris": "3944d594347d39c4723e6fb41ac37018483e13e5"}


def checkout(base, work, name):
    src = base / "drivers" / name
    pin = PINS[name]
    head = subprocess.check_output(["git", "-C", src, "rev-parse", "HEAD"], text=True).strip()
    if head != pin:
        raise ValueError("unexpected " + name + " revision")
    subprocess.run(["git", "-C", src, "diff", "--exit-code", "--quiet", "HEAD", "--"], check=True)
    dest = work / name
    stream = subprocess.check_output(["git", "-C", src, "archive", "--format=tar", pin])
    with tarfile.open(fileobj=io.BytesIO(stream)) as archive:
        archive.extractall(dest, filter="data")
    return dest


def linear_output_test(iris):
    # 3944d59 removed the compressed stride property for all linear AV1
    # sessions and updated session_host.c. Its full-stack fixture still
    # requires the old property. Invert only that stale assertion and
    # check both new packet types. Never patch device or driver sources.
    expected = "CHECK(fw.sawUbwcProp && fw.sawFilmGrainOpsc && fw.sawSuperBlockOpsc);"
    session = (iris / "tests/session_host.c").read_text()
    source = iris / "tests/vthost_host.cpp"
    test = source.read_text()
    if ("assert(find(out_before, HFI_PROP_UBWC_STRIDE_SCANLINE, HFI_PORT_RAW) < 0);" not in session
            or test.count(expected) != 1):
        raise ValueError("reconcile the AV1 linear-output fixtures with the new driver")
    test = test.replace(expected, "CHECK(!fw.sawUbwcProp && fw.sawFilmGrainOpsc && fw.sawSuperBlockOpsc);")
    for prop in ("FILM_GRAIN_PRESENT", "SUPER_BLOCK_ENABLED"):
        line = "case HFI_PROP_AV1_" + prop + ":"
        if test.count(line) != 1:
            raise ValueError("unexpected AV1 packet path")
        # The INPUT property is a U32 enum. Output subscriptions replay
        # the firmware values as plain U32 (IrisSession.c, OPSC path).
        test = test.replace(line, line + "\n            if (p->port == HFI_PORT_BITSTREAM) "
                            "CHECK(p->payload_info == HFI_PAYLOAD_U32_ENUM);"
                            "\n            if (p->port == HFI_PORT_RAW) CHECK(p->payload_info == HFI_PAYLOAD_U32);")
    source.write_text(test)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--unixnu", type=Path, required=True)
    p.add_argument("--device", type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument("--original-fixture", action="store_true", help="reproduce upstream vthost_host.cpp:1170")
    args = p.parse_args()
    base = args.device.resolve(strict=True)
    env = dict(os.environ, ARM_SMMU_4K_DIR=str((args.unixnu / "kits/ArmSmmu4K").resolve(strict=True)),
               UBSAN_OPTIONS="halt_on_error=1")
    with tempfile.TemporaryDirectory(prefix="check-tablet-io-") as scratch:
        work = Path(scratch)
        usb = checkout(base, work, "QcomDwc3")
        for name in ("ucsi_host", "usb_host_guard_host"):
            subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", usb,
                            usb / "tests" / (name + ".cpp"), "-o", work / name], check=True)
            subprocess.run([work / name], check=True, env=env)
        iris = checkout(base, work, "QcomIris")
        lock = json.loads((iris / "tools/source-lock.json").read_text())
        for name in lock["linux"]["files"]:
            path = Path("deps/linux") / name
            src = base / "drivers/QcomIris" / path
            if src.is_file():
                (iris / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, iris / path)
        subprocess.run([sys.executable, iris / "tools/fetch-sources.py", "--offline"], check=True)
        if not args.original_fixture:
            linear_output_test(iris)
            print("Testing 3944d59 with the linear NV12/P010 and AV1 enum packet expectations.", flush=True)
        subprocess.run(["/bin/sh", iris / "tools/check.sh"], cwd=iris, env=env, check=True)


if __name__ == "__main__":
    main()
