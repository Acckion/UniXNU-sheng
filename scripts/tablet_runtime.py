# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The 24A446 display, diagnostic job and wallpaper parts of the sheng runtime."""
import hashlib
import json
from pathlib import Path
import plistlib
import subprocess
import sys

from sheng import tablet_wallpaper as wall
from sheng.brightness import b1

HERE = Path(__file__).resolve().parent
CHECK = "sheng-selfcheck"
LABEL = "org.unixnu." + CHECK
JOB = LABEL + ".plist"
ANISETTED_LABEL = "org.unixnu.anisetted"
NACD_LABEL = "org.unixnu.nacd"
SAPD_LABEL = "org.unixnu.sapd"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(ok, why):
    if not ok:
        raise ValueError(why)


def layout_version(image):
    """Distinguish an archived probe from the six-parent check in new builds."""
    check(b"layout-v1 visible=" in image, "missing original OS path probe")
    tag = b"parents-v2 visible=" in image
    fixed = b"/private/var/containers/Data/InternalDaemon\0" in image
    check(tag == fixed, "incomplete parent directory probe")
    return 2 if tag else 1


def temp_observer(image):
    """Keep the six-parent v2 mask stable. Verify the extra record independently."""
    tag = b"temp-v1 mobile=" in image
    markers = (b"/private/var/mobile/tmp\0", b"/private/var/tmp\0",
               b"/private/var/containers/Temp\0", b"/private/var/containers/Data\0",
               b"/private/var/mobile/Containers\0", b"/private/var/mobile/Library/Caches\0")
    check(all((s in image) == tag for s in markers), "partial temporary directory observer")
    if tag:
        check(layout_version(image) == 2 and b"/private/var/mobile/Containers/Temp\0" in image
              and b"/private/var/mobile/Containers/Data/InternalDaemon\0" in image,
              "unexpected temporary directory topology")
    return tag


TYPE_PLUGINS = {
    'AMSAccountAuthenticationPlugin': ('iTunesStore',),
    'AppleIDAuthentication': ('AppleID', 'AppleAccount'),
    'AppleIDSSOAuthenticationPlugin': ('AppleIDAuthentication',),
    'CloudKitAuthenticationPlugin': ('CloudKit',),
}


def type_observer(image):
    tag = b'types-v1 round=%u match=' in image
    markers = [b'types-v1 skipped\0', b'types-v1 round=%u timeout\0',
               b'accountTypeWithAccountTypeIdentifier:\0',
               *[b'com.apple.account.' + name.encode('ascii') + b'\0'
                 for kinds in TYPE_PLUGINS.values() for name in kinds]]
    check(all((s in image) == tag for s in markers), 'partial type observer')
    if tag:
        check(temp_observer(image), 'type observer requires layout context')
    return tag


def sign_owner_program(path, identifier):
    subprocess.run(["codesign", "--force", "--sign", "-", "--pagesize", "16384",
                    "--digest-algorithm", "sha256", "--identifier", identifier, path], check=True)
    subprocess.run(["codesign", "--verify", "--strict", path], check=True)


def validate(settings):
    check(settings.get("target") == "ios27" and settings.get("build") == "24A446"
          and settings.get("page_size") == 16384 and settings.get("gpu_backend") == "native",
          "require 24A446, 16 KiB and NativeMetal")
    check(not settings.get("gpu_addon") and not settings.get("trust_cache") and
          settings.get("gpu_addon_enabled", True), "build the runtime from source and original OS modules")
    check(not settings.get("init_data") and Path(settings["data_ramdisk"]).is_file(),
          "only a pre-existing matching Data seed is supported")
    check(settings.get("wifi_launchd_cache") and settings.get("wifi_bin_prefix") == "wifi-bin"
          and settings.get("wallpapers") == list(wall.SETS), "unexpected OS layout")


def prepare_selfcheck(work):
    checkdir = work / CHECK
    subprocess.run([sys.executable, "-B", HERE / "tablet-selfcheck/build.py", "--out", checkdir],
                   check=True)
    sign_owner_program(checkdir / CHECK, LABEL)
    check(type_observer((checkdir / CHECK).read_bytes()), "old self-check in new build")
    return checkdir, digest(checkdir / CHECK)


def stage_display(root, endpoint, out):
    version = plistlib.loads((root / "System/Library/CoreServices/SystemVersion.plist").read_bytes())
    check(version.get("ProductBuildVersion") == "24A446", "unexpected OS build")
    return b1.stage(root, Path(endpoint), out, sign_owner_program)


def receipt(report, output):
    check(report.get("staged") and report.get("display") and len(report["wallpapers"]) == 4
          and "/System/Library/LaunchDaemons/" + JOB in report.get("jobs", []),
          "partial tablet runtime")
    jobs = report.get("jobs", [])
    if report.get("account_services") == "apple_auth_store":
        check("/System/Library/LaunchDaemons/" + ANISETTED_LABEL + ".plist" in jobs,
              "missing anisetted job")
        binaries = report.get("apple_auth_store", {}).get("binaries", [])
        if "unixnu-nacd" in binaries:
            check("/System/Library/LaunchDaemons/" + NACD_LABEL + ".plist" in jobs,
                  "missing nacd job")
        if "unixnu-sapd" in binaries:
            check("/System/Library/LaunchDaemons/" + SAPD_LABEL + ".plist" in jobs,
                  "missing sapd job")
    if report.get("installer") == "appsync":
        check(report.get("appsync") is not None, "missing AppSync receipt")
    (output / "tablet-runtime.json").write_text(json.dumps(report, indent=2) + "\n")
