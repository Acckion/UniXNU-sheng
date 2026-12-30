#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay physical-contact notifications with the board's real CPU and GPU wait blocks."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
GUARD = "SHENG_IPADOS27_TOUCH_WAKE"


def fragment(text, first, last):
    if text.count(first) != 1:
        raise ValueError("ambiguous production block " + first)
    start = text.index(first)
    return text[start:text.index(last, start)]


def check_targets(name, text):
    intro = text.index("#define " + GUARD + " 1")
    guard = text[text.rindex("#if ", 0, intro):text.index("#endif", intro) + len("#endif")]
    for ios, mac, version in ((False, True, 270000), (True, True, 270000), (True, False, 0),
                              *((True, False, v) for v in (170000, 260000, 269999, 270000, 270100, 279999, 280000))):
        cmd = ["clang++", "-E", "-P", "-x", "c++", "-std=c++17", "-DXNU_TARGET_OS_IOS=" + str(int(ios)),
               "-DXNU_TARGET_OS_OSX=" + str(int(mac)), "-U__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__"]
        if version:
            cmd.append("-D__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__=" + str(version))
        output = subprocess.check_output([*cmd, "-"], input=guard + "\n" + GUARD + "\n", text=True)
        if output.strip() != str(int(ios and not mac and 270000 <= version < 280000)):
            raise ValueError(f"{name}, unexpected build guard for {ios} {mac} {version}")


def main():
    code = {}
    for name in ("CpuFreq", "GpuPower", "Touch"):
        text = (ROOT / "package" / (name + "Probe.cpp")).read_text()
        check_targets(name, text)
        code[name] = text
    cpu, gpu, touch = code["CpuFreq"], code["GpuPower"], code["Touch"]
    hid = fragment(touch, "                    const bool physicalStart =",
                   "#if defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX\n"
                   "                        if (n > 0 && !gScriptedDown)")
    production = "\n".join([
        "#define SHENG_IPADOS27_TOUCH_WAKE 1",
        "#define XNU_TARGET_OS_IOS 1",
        "#define __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ 270100",
        fragment(gpu, "uint64_t gDcvsLastDisplayWait =", "uint64_t gpuBusyTicks()"),
        fragment(cpu, "uint32_t gTouchWakeEnabled,", "\n#endif\n\nvoid governorThread"),
        fragment(cpu, 'extern "C" void sheng_governors_touch_started(void) {', "\n#endif"),
        "void dispatch(int n) { if (n<0 || (!n && gScriptedDown)) return; void *out=nullptr;",
        "#if SHENG_IPADOS27_TOUCH_WAKE", hid, "    }\n}",
        "void gpuStep(bool eligible,unsigned sleepMs,uint64_t lastT) {",
        fragment(gpu, "        (void)waitForGpuDemand(eligible, sleepMs, lastT);", "        if (&sheng_system_sleeping"),
        "}"])
    with tempfile.TemporaryDirectory(prefix="tablet-wake-") as folder:
        work = Path(folder)
        (work / "observed.inc").write_text(production + "\n")
        exe = work / "replay"
        subprocess.run(["clang++", "-std=c++17", "-I", ROOT / "package", "-I", work,
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-variable", "-Wno-pointer-bool-conversion", "-Wno-tautological-pointer-compare",
                        "-Wno-deprecated-volatile", "-O1", ROOT / "tests/tablet-input/governor.cpp", "-o", exe],
                       check=True)
        subprocess.run([exe], check=True, timeout=20)


if __name__ == "__main__":
    main()
