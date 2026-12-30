#!/usr/bin/env python3
"""Replay the tablet's real button thread, backlight state machine and HID and USB adapters on the host."""
import ast
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "package"
TESTS = ROOT / "tests" / "tablet-input"


def between(src, first, after):
    start = src.index(first)
    return src[start:src.index(after, start)]


def portable(src):
    for arm in ('__asm__ volatile("dsb sy" ::: "memory");',
                '__asm__ volatile("dmb ish" ::: "memory");',
                '__asm__ volatile("dmb ish":::"memory");'):
        src = src.replace(arm, '__atomic_thread_fence(__ATOMIC_SEQ_CST);')
    return src


def make_test_sources(tmp):
    # Reuse the in-tree IOKit mocks without running the macOS test runner.
    script = (ROOT / "scripts/host/check-lid-clamshell-host.py").read_text()
    mocks = {node.targets[0].id: ast.literal_eval(node.value)
             for node in ast.parse(script).body if isinstance(node, ast.Assign)
             and isinstance(node.targets[0], ast.Name)
             and node.targets[0].id in ("MOCK_BL_HEADERS", "BACKLIGHT_INTEGRATION_DRIVER")}
    for path, contents in mocks["MOCK_BL_HEADERS"].items():
        dest = tmp / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(contents)
    (tmp / "AppleARMBacklight_host.cpp").write_text(portable((PACKAGE / "AppleARMBacklight.cpp").read_text()))
    (tmp / "backlight.inc").write_text(mocks["BACKLIGHT_INTEGRATION_DRIVER"].split("int main()", 1)[0])

    buttons = (PACKAGE / "ButtonProbe.cpp").read_text()
    guard = buttons.index("#if defined(XNU_TARGET_OS_IOS)")
    (tmp / "buttons.inc").write_text('#include "ShengKeyPath.h"\n' + buttons[guard:buttons.index("}  // namespace", guard)])
    hid = (ROOT / "drivers/ShengHidInput/NativeHidInput.cpp").read_text()
    state = between(hid, "    uint32_t lastSeq=", "    static void touchNotify")
    report = between(hid, "    void touchSend()", "    // The button driver's thread")
    (tmp / "touch.inc").write_text(portable(state + report))
    panel = (PACKAGE / "TouchProbe.cpp").read_text()
    (tmp / "publish.inc").write_text(portable(between(panel, "touch_lid_gate gTouchLidGate", "bool snapshot(Session")))
    usb = (PACKAGE / "UsbProbe.cpp").read_text()
    (tmp / "usb.inc").write_text(usb[usb.index("static void worker("):])


def main():
    with tempfile.TemporaryDirectory(prefix="check-tablet-input-") as folder:
        tmp = Path(folder)
        make_test_sources(tmp)
        def check(name, flags):
            exe = tmp / name
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-function", "-Wno-unused-variable",
                            "-U__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__", *flags,
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-O1",
                            "-I", str(tmp), "-I", str(PACKAGE), "-I", str(ROOT / "drivers/ShengNovatekTouch"),
                            str(TESTS / (name + ".cpp")), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], timeout=60, check=True)

        ios = "-DXNU_TARGET_OS_IOS=1"
        version = "-D__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__="
        for name in ("buttons", "backlight", "touch", "usb", "speaker"):
            check(name, [ios, version + "270000"])
        for profile, flags in (
            ("iPadOS 17", [ios, version + "170711"]),
            ("iPadOS 26", [ios, version + "260502"]),
            ("iPadOS 28 boundary", [ios, version + "280000"]),
            ("iOS version absent", [ios]),
            ("macOS 27", ["-DXNU_TARGET_OS_OSX=1", version + "270000"]),
        ):
            print("Checking", profile, flush=True)
            for name in ("buttons", "backlight"):
                check(name, [*flags, "-DCHECK_LEGACY=1"])


if __name__ == "__main__":
    main()
