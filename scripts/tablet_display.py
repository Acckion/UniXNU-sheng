# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build the 24A446 B1 backlight adapter and stage its display endpoint."""
from pathlib import Path
import subprocess

import tablet_validation as validation
from tablet_validation import DISPLAY_ABI, digest

HERE = Path(__file__).resolve().parent


def sign_owner_program(path, identifier):
    subprocess.run(["codesign", "--force", "--sign", "-", "--pagesize", "16384",
                    "--digest-algorithm", "sha256", "--identifier", identifier, path], check=True)
    subprocess.run(["codesign", "--verify", "--strict", path], check=True)


def build_backlight(lib):
    """Keep the install name imported by the existing B1 backboardd."""
    sdk = subprocess.check_output(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], text=True).strip()
    subprocess.run(["xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64e-apple-ios27.0",
                    "-isysroot", sdk, "-fobjc-arc", "-Os", "-Wall", "-Wextra", "-Werror",
                    "-framework", "Foundation", "-dynamiclib", HERE / "appsync/BacklightMode.m",
                    "-install_name", "/usr/lib/" + DISPLAY_ABI,
                    "-Wl,-reexport_framework,Foundation", "-Wl,-compatibility_version,3000",
                    "-Wl,-current_version,5027.0.69", "-Wl,-segalign,0x4000", "-o", lib], check=True)
    sign_owner_program(lib, "org.unixnu.sheng.backlight")


def display(root, endpoint, out):
    validation.validate_display(root, endpoint)
    lib = out / "lib" / DISPLAY_ABI
    tool = out / "libexec/backboardd"
    for file in (tool, lib):
        file.parent.mkdir(parents=True)
    tool.write_bytes(endpoint.read_bytes())
    validation.validate_display_copy(tool)
    tool.chmod(0o755)
    subprocess.run(["codesign", "--verify", "--strict", tool], check=True)
    build_backlight(lib)
    return {"adapter_sha256": digest(lib), "endpoint_sha256": digest(tool)}
