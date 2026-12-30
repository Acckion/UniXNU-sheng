#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the selected scheduler, clock and native audio paths on the Mac."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import tomllib

DEVICE = Path(__file__).resolve().parents[2]


def extract(body, start, end):
    i = body.index(start)
    return body[i:body.index(end, i)]


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--tree", type=Path, required=True)
    args.add_argument("--xnu-work", type=Path, help="already patched kernel sources for this configuration")
    a = args.parse_args()
    tree = a.tree.resolve(strict=True)
    kernel = a.xnu_work or tree / ".cache/xnu-work"
    if not (kernel / "osfmk/kern/sched_prim.c").is_file():
        args.error("provide --xnu-work pointing to the matching patched XNU tree")
    driver = tree / "drivers/NativeIOA2Audio"
    cpus = DEVICE / "tests/tablet-cpu"
    source = (kernel / "osfmk/kern/sched_prim.c").read_text()
    machine = (kernel / "osfmk/arm64/machine_routines.c").read_text()
    pe = (kernel / "pexpert/arm/pe_identify_machine.c").read_text()
    flags = ["-Wall", "-Wextra", "-Werror", "-O1", "-fsanitize=address,undefined",
             "-fno-sanitize-recover=all"]
    audio = (DEVICE / "package/AudioProbe.cpp").read_text()
    boot = tomllib.loads((DEVICE / "board.toml").read_text())["payload"]["kernel_args"]
    if [a for a in boot if a.startswith("audio=")] != ["audio=4"] or "board-clock=8" not in boot:
        raise ValueError("unexpected audio mode, synthetic lock or missing wall clock")
    gate = extract(audio, "    if (tb.numer && tb.denom && ", "    cfg.service_counters")
    if gate.count("native_ioa2_config_set_slew_19_2mhz") != 1 or audio.count("native_ioa2_config_set_slew_19_2mhz") != 1:
        raise ValueError("check the timebase selection in AudioProbe.cpp")
    with tempfile.TemporaryDirectory(prefix="sheng-cpu-") as tmp:
        work = Path(tmp)
        snippet = extract(source, "static inline bool\nsheng_prime_reserved_for_render(", "\n}") + "\n}\n"
        snippet += extract(machine, "#define TIMEBASE_SCALE_NO_SHIFT", "#endif /* DEVELOPMENT || DEBUG */")
        snippet += extract(pe, "static void\nnative_virtual_timebase(", "\n}") + "\n}\n"
        (work / "production.inc").write_text(snippet)
        (work / "busy.c").write_text("#include <stdint.h>\nuint32_t sheng_gpu_busy_pm;\n")
        (work / "audio_gate.inc").write_text(gate)

        def replay(name, compiler, *sources):
            subprocess.run([compiler, *flags, "-I", work, *sources, "-o", work / name], cwd=work, check=True)
            subprocess.run([work / name], cwd=work, check=True)

        replay("prime", "clang", "-std=c11", cpus / "policy.c", "busy.c")
        replay("utc", "clang++", "-std=c++17", "-I", DEVICE / "package", cpus / "utc.cpp")
        replay("audio", "clang", "-std=c11", "-I", driver / "include",
               DEVICE / "tests/tablet-audio/both-clocks.c", driver / "src/NativeIOA2Core.c")


if __name__ == "__main__":
    main()
