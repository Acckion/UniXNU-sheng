# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The 24A446 B1 display adapter. No account, installer or GPU components."""
from hashlib import sha256
from pathlib import Path
import subprocess

SOURCE = Path(__file__).with_name("BacklightMode.m")
OVERLAY = "sheng-backlight"
INSTALL_NAME = "/usr/lib/ShengBacklight.dylib"
LIBRARY = "lib/" + Path(INSTALL_NAME).name
SERVICE = "libexec/backboardd"
FILES = frozenset({OVERLAY + "/" + SERVICE, OVERLAY + "/" + LIBRARY})
ENDPOINT_SHA256 = "cec6ac9604acadda8fca8d94844bf2fa190a12df60ce14c1538da0f7eff553e6"
ORIGINAL_SHA256 = "fbba7fd2925990dd859b24629ecab5cdbf6f2fac8c1c357ec0f9e412ded75559"


def build_adapter(output):
    """Compile only the brightness source. Signing belongs to the packager."""
    sdk = subprocess.check_output(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], text=True).strip()
    subprocess.run(["xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64e-apple-ios27.0",
                    "-isysroot", sdk, "-fobjc-arc", "-Os", "-Wall", "-Wextra", "-Werror",
                    "-framework", "Foundation", "-dynamiclib", SOURCE,
                    "-install_name", INSTALL_NAME,
                    "-Wl,-reexport_framework,Foundation", "-Wl,-compatibility_version,3000",
                    "-Wl,-current_version,5027.0.69", "-Wl,-segalign,0x4000", "-o", output], check=True)


def identify(endpoint, adapter):
    """Match the fixed display endpoint and reject mixed-purpose libraries."""
    if sha256(endpoint).hexdigest() != ENDPOINT_SHA256:
        raise ValueError("unexpected 24A446 B1 display endpoint")
    if endpoint.count(INSTALL_NAME.encode() + b"\0") != 1:
        raise ValueError("unexpected B1 display dependency")
    markers = (b"DisplayBrightnessFactorWithFade", b"BKDisplayBrightnessController",
               b"initBLControl:", INSTALL_NAME.encode() + b"\0")
    forbidden = (b"libunixnu-ldid", b"LSApplicationWorkspace", b"installd", b"AppSync")
    if not all(key in adapter for key in markers) or any(key in adapter for key in forbidden):
        raise ValueError("expected the display-only B1 library")
    return {"adapter_sha256": sha256(adapter).hexdigest(), "endpoint_sha256": ENDPOINT_SHA256}


def stage(root, endpoint, out, sign):
    """Validate both inputs before staging. Never reuse a previous adapter."""
    if sha256((root / "usr" / SERVICE).read_bytes()).hexdigest() != ORIGINAL_SHA256:
        raise ValueError("different OS display ABI")
    if not endpoint.is_file():
        raise ValueError("missing B1 display endpoint")
    program = endpoint.read_bytes()
    if sha256(program).hexdigest() != ENDPOINT_SHA256:
        raise ValueError("expected the 24A446 B1 display endpoint")
    tool, lib = out / SERVICE, out / LIBRARY
    for file in (tool, lib):
        file.parent.mkdir(parents=True)
    tool.write_bytes(program)
    tool.chmod(0o755)
    subprocess.run(["codesign", "--verify", "--strict", tool], check=True)
    build_adapter(lib)
    sign(lib, "org.unixnu.sheng.backlight")
    return identify(tool.read_bytes(), lib.read_bytes())


def verify_kernel(image):
    """Check both mount roots and the library named by this kernel."""
    root = "/private/var/ngpu/" + OVERLAY
    for name in (root + "/lib", root + "/libexec", INSTALL_NAME):
        if name.encode() + b"\0" not in image:
            raise ValueError("missing sheng backlight kernel path: " + name)


def verify_overlay(entries):
    """Check the complete B1 subtree independently of the other runtime jobs."""
    if {name for name in entries if name.startswith(OVERLAY + "/")} != FILES:
        raise ValueError("unexpected B1 display overlay")
    if any(entries[name][0] != 0o755 for name in FILES):
        raise ValueError("unexpected B1 executable mode")
    return identify(entries[OVERLAY + "/" + SERVICE][1], entries[OVERLAY + "/" + LIBRARY][1])
