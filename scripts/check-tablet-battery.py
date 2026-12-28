#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay adapter reporting with and without the sheng 24A446 reporting guard."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "package"
TEST = ROOT / "tests/tablet-battery"
GUARD = "SHENG_TABLET_BATTERY_NOTIFY"
FLAGS = ["-O1", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
         "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]


def section(text, start, end):
    pos = text.index(start)
    return text[pos:text.index(end, pos)]


def targets(text):
    pos = text.index("#define " + GUARD + " 1")
    condition = text[text.rindex("#if ", 0, pos):text.index("#endif", pos) + len("#endif")]
    cases = [(1, 0, version) for version in (170000, 260000, 269999, 270000, 270100, 279999, 280000)]
    cases += [(1, None, 270000), (None, 0, 270000), (0, 1, None), (0, 1, 270000), (1, 1, 270000),
              (1, 0, None), (None, None, None)]
    for ios, mac, ver in cases:
        flags = ["clang++", "-E", "-P", "-std=c++17", "-x", "c++", "-U__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__"]
        for name, value in [("XNU_TARGET_OS_IOS", ios), ("XNU_TARGET_OS_OSX", mac),
                            ("__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__", ver)]:
            if value is not None:
                flags.append(f"-D{name}={value}")
        enabled = bool(ios and not mac and ver and 270000 <= ver < 280000)
        got = subprocess.check_output([*flags, "-"], input=condition + "\n" + GUARD + "\n", text=True)
        if got.strip() != str(int(enabled)):
            raise ValueError("wrong target guard")


def run(tmp):
    obj = tmp / "codec.o"
    cc = ["clang", "-std=c11", *FLAGS]
    subprocess.run([*cc, "-c", PACKAGE / "ShengBattmgr.c", "-o", obj], check=True)
    for name in ("battmgr_host", "charge_thermal_host"):
        subprocess.run([*cc, PACKAGE / "tests" / (name + ".c"), obj, "-o", tmp / name], check=True)
        subprocess.run([tmp / name], check=True)
    battery = (PACKAGE / "ShengBattery.cpp").read_text()
    display = (PACKAGE / "ShengDisplayStandby.cpp").read_text()
    for text in (battery, display):
        targets(text)
    parts = [(TEST / "mock.hpp").read_text(), section(battery, "struct TabletBatteryNotice {", "\n#endif")]
    for sig in ("notify(bool off)", "sleep_quiesce(void)", "wake_async(void)"):
        start = 'extern "C" void sheng_display_standby_' + sig + " {"
        parts.append(section(display, start, "    StandbyState *st = ") + "}")
    publish = section(battery, "    void publish() {", "    void counters() {")
    for name, enabled in (("Original", 0), ("Candidate", 1)):
        parts += [f"#undef {GUARD}", f"#define {GUARD} {enabled}", "struct " + name + " : Service {"]
        if enabled:
            parts += ["    TabletBatteryNotice notice;", "void option(uint32_t input) {",
                      section(battery, "        uint32_t notify = 1;", "#endif"), "}",
                      "void channelLost() { auto *self=this;",
                      section(battery, "                self->notice.valid = false;", "#endif"), "}"]
        parts += [publish, "};"]
    parts.append((TEST / "replay.cpp").read_text())
    code = tmp / "host.cpp"
    code.write_text("\n".join(parts))
    subprocess.run(["clang++", "-std=c++17", *FLAGS, "-Wno-pointer-bool-conversion", "-Wno-unused-parameter",
                    "-I", PACKAGE, code, obj, "-o", tmp / "host"], check=True)
    subprocess.run([tmp / "host"], check=True, timeout=30)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="tablet-battery-") as scratch:
        run(Path(scratch))
