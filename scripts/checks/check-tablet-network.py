#!/usr/bin/env python3
"""Host replay of sheng station callbacks and fuxi control primitives."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / "package/WifiNet.cpp").read_text()


def section(start, end):
    i = SOURCE.index(start)
    return SOURCE[i:SOURCE.index(end, i)]


def main():
    with tempfile.TemporaryDirectory(prefix="tablet-network-") as tmp:
        folder = Path(tmp)
        (folder / "station-guard.inc").write_text(
            section("#if defined(XNU_TARGET_OS_IOS) && XNU_TARGET_OS_IOS", "#include <IOKit/IOLocks.h>")
            + "#else\n#define SHENG_TABLET_WIFI_27 0\n#endif\n")
        (folder / "mtu.inc").write_text(section("  case SIOCSIFMTU:", "  case SIOCSIFFLAGS:"))
        (folder / "link.inc").write_text("\n".join((
            section("// events\nenum { kEvPowerChanged", "using channel ="),
            section("struct link_event {", "static_assert(sizeof(scan_result)"),
            section("void post_event(", "// ---- what the module tells us"),
            section("void on_connect_done(int result)", "void on_link_update("),
            section("void on_link_update(", "// What the address configuration exchanges"),
            section("void on_scan_done() { tabletAirDone();", "#else"),
            section("volatile uint32_t sheng_wifi_sleep_off_enabled;", "\n}\nstatic bool gSleepRadioOff"),
            section("static bool gSleepRadioOff;", "\n#if !SHENG_WIFI_ETHERNET"),
        )))
        (folder / "station-requests.inc").write_text(
            "static int filterRequest(int type, apple80211req rq) { switch(type) {\n"
            + section("    case 564:", "#endif")
            + "default: return EOPNOTSUPP; }}\n"
            + "static int boundsRequest(int type, apple80211req rq) { switch(type) {\n"
            + section("  case 106:", "  case kLocale:")
            + "default: return EOPNOTSUPP; }}\n")
        for test in ("wifi_state_machine_host", "wifi_protocol_host"):
            exe = folder / test
            subprocess.run(["c++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", str(ROOT / "package/fuxi-wifi"), "-I", str(ROOT / "package"),
                            str(ROOT / "package/tests" / (test + ".cpp")), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True, timeout=15)
        version = "-D__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__="
        ios = "-DXNU_TARGET_OS_IOS=1"
        for name, flags, active in (
            ("ipados27", [ios, version + "270000"], True),
            ("ipados27-late", [ios, version + "279999"], True),
            ("ipados17", [ios, version + "170711"], False),
            ("ipados26", [ios, version + "260502"], False),
            ("ipados28", [ios, version + "280000"], False),
            ("ios-unknown", [ios], False),
            ("macos", ["-DXNU_TARGET_OS_OSX=1", version + "270000"], False),
        ):
            exe = folder / name
            subprocess.run(["c++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-U__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__", *flags,
                            "-DEXPECT_STATION_MTU=" + str(int(active)),
                            "-I", str(folder), "-I", str(ROOT / "package"), "-I", str(ROOT / "drivers/Ath12kWifi/include"),
                            str(ROOT / "tests/tablet-network/station.cpp"), "-o", str(exe)], check=True)
            subprocess.run([str(exe), name], check=True, timeout=15)


if __name__ == "__main__":
    main()
