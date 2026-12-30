# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate the 24A446 runtime and B1 inputs."""
import hashlib
import os
from pathlib import Path
import plistlib

import tablet_wallpaper as wall

# Compatibility ABI of the existing sheng B1 display endpoint. Only this one file
# from the earlier tablet image is an input. Never take its old shared library.
ENDPOINT = "e23b63bf05c68204ad0b14ab93a6be7b390411ae748e1f831abda9d2c3c21b1d"
DISPLAY_ABI = "UniXNUAppSync.dylib"
ORIGINAL = "fbba7fd2925990dd859b24629ecab5cdbf6f2fac8c1c357ec0f9e412ded75559"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(ok, why):
    if not ok:
        raise ValueError(why)


def validate(settings):
    check(settings.get("target") == "ios27" and settings.get("build") == "24A446"
          and settings.get("page_size") == 16384 and settings.get("gpu_backend") == "native",
          "require 24A446, 16 KiB and NativeMetal")
    check(settings.get("apple_auth_compat") is False and settings.get("appsync") is False,
          "this profile uses stock Apple account and installation services")
    check(not settings.get("gpu_addon") and not settings.get("trust_cache") and
          settings.get("gpu_addon_enabled", True), "build the runtime from source and original OS modules")
    check(not settings.get("init_data") and Path(settings["data_ramdisk"]).is_file(),
          "only a pre-existing matching Data seed is supported")
    check(settings.get("wifi_launchd_cache") and settings.get("wifi_bin_prefix") == "wifi-bin"
          and settings.get("wallpapers") == list(wall.SETS), "unexpected OS layout")


def display_endpoint():
    endpoint = os.environ.get("SHENG_B1_ENDPOINT")
    check(endpoint, "supply the existing sheng B1 display endpoint via SHENG_B1_ENDPOINT")
    return endpoint


def validate_display(root, endpoint):
    check(digest(root / "usr/libexec/backboardd") == ORIGINAL, "different OS display ABI")
    check(endpoint.is_file() and digest(endpoint) == ENDPOINT, "expected the 24A446 B1 display endpoint")


def validate_display_copy(tool):
    check(digest(tool) == ENDPOINT, "display endpoint changed")


def validate_system(root):
    version = plistlib.loads((root / "System/Library/CoreServices/SystemVersion.plist").read_bytes())
    check(version.get("ProductBuildVersion") == "24A446", "unexpected OS build")
