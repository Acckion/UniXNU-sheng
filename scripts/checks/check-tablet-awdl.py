#!/usr/bin/env python3
"""Replay the optional iPadOS AWDL bridge against in-memory IOKit and BSD fixtures."""
from pathlib import Path
import subprocess
import tempfile

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sheng import sheng_tablet_drivers as drivers

ROOT = Path(__file__).resolve().parents[2]


def main():
    package = ROOT / "package"
    glue = (package / "WifiAwdl.cpp").read_text()
    net = (package / "WifiNet.cpp").read_text()
    gate = glue[glue.index("#if defined(XNU_TARGET_OS_IOS)"):glue.index("#if (defined(XNU_TARGET_OS_OSX)")]
    start = glue.index("namespace {\n\nstruct apple80211req_awdl")
    end = glue.index('\n#else\n\nextern "C" void sheng_wifi_awdl_start(const uint8_t *)')
    station = net[net.index("bool gAwdlReady;"):net.index("int tabletVirtualRequest(")]
    answer = net[net.index("int answer_bytes(apple80211req &rq"):net.index("int copy_in(const apple80211req")]
    caps = net[net.index("    sheng_wifi_caps_fill(out.raw);"):net.index("  case kPhyMode:")]
    flags = ["c++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
             "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
             "-I", str(package), "-I", str(ROOT / "drivers/Ath12kWifi/include")]
    with tempfile.TemporaryDirectory(prefix="tablet-awdl-") as tmp:
        stage = Path(tmp)
        (stage / "awdl-glue.inc").write_text(glue[start:end])
        (stage / "awdl-station.inc").write_text(station)
        (stage / "awdl-answer.inc").write_text(answer)
        (stage / "awdl-caps.inc").write_text(caps)
        (stage / "target.inc").write_text(gate)
        for src in (package / "tests/wifi_awdl_host.cpp", ROOT / "tests/tablet-network/awdl.cpp"):
            exe = stage / src.stem
            subprocess.run(flags + ["-I", str(stage), str(src), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True, timeout=30)
        module = ROOT / "drivers/Ath12kWifi"
        proto = drivers.stage(module, drivers.AWDL, stage / "sheng")
        exe = stage / "awdl-country"
        subprocess.run(["cc", "-std=gnu11", *flags[2:], str(proto),
                        str(module / "src/nw_p2p_awdl.c"), str(ROOT / "tests/tablet-network/awdl-country.c"),
                        "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=30)


if __name__ == "__main__":
    main()
