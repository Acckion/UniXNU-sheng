# SPDX-License-Identifier: GPL-3.0-only
"""An opt-in logical reference for the landscape-native sheng display.

Leave the physical GOP, touch reports, timing and default rotation alone.
Read only the two shared resource names from a local 24A446 product tree.
They are identical across units of this model. No device data is copied.
"""
from hashlib import sha256
import json
from struct import pack
from pathlib import Path

PRODUCT = ("device-tree", "product")
CHOSEN = ("device-tree", "chosen")
PANEL = (*PRODUCT, "display0")
BOOT_KEY = "display-boot-rotation"
ROTATION = "display-rotation"
CORNERS = "display-corner-radius"
CHROME = "chrome-identifier"
FRAME = "framebuffer-identifier"
CHROME_NAME = "com.apple.dt.devicekit.chrome.tablet5"
FRAME_ASSET_SHA256 = "bb6a8e97dc4d033dc7de13420e15124cc3777669d6be85b03872057d6dc01469"
# With the camera up, USB is on the right. Portrait places the top of
# the UI on the opposite edge. Cancel the mount during the GOP handoff.
NATIVE = 270
BOOT = (-NATIVE) % 360


def degrees(*, motion):
    """Preserve the archived R25G/T and non-motion performance profiles."""
    return (NATIVE, BOOT) if motion else (90, 270)


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify_resources(chrome, frame):
    check(chrome == CHROME_NAME, "unexpected tablet chrome resource")
    check(type(frame) is str and frame.isascii() and
          sha256(frame.encode("ascii")).hexdigest() == FRAME_ASSET_SHA256,
          "unexpected tablet framebuffer resource")


def resources(path):
    path = Path(path)
    check(0 < path.stat().st_size <= 2 << 20, "unexpected size for J820AP tree")
    try:
        tree = json.loads(path.read_bytes())
        product, = [n["product"] for n in tree["device-tree"]["children"] if "product" in n]
        check(product["artwork-device-subtype"] == 2752 and product["artwork-scale-factor"] == 2,
              "unexpected tablet artwork class")
        verify_resources(product[CHROME], product[FRAME])
        return {k: product[k] for k in (CHROME, FRAME)}
    except (TypeError, KeyError, ValueError, RecursionError):
        raise ValueError("expected a decoded stock J820AP tree from 24A446") from None


def configure(adt, path, *, motion=True):
    """Add a product child plus the logical boot orientation before generation."""
    native, boot = degrees(motion=motion)
    props = resources(path)
    chosen, product = adt["chosen"], adt["product"]
    check("display0" not in product, "existing built-in display")
    check(not any(isinstance(v, dict) and (BOOT_KEY in v or ROTATION in v)
                  for v in chosen.values()), "conflicting chosen rotation")
    check(not any(isinstance(v, dict) and (ROTATION in v or "surface-type" in v)
                  for v in product.values()), "conflicting product rotation")
    product["display0"] = {
        "u32": {"surface-type": 0, "display-scale": 2, ROTATION: native},
        "bytes": {CORNERS: pack("<4f", *([33.] * 4)).hex()},
        "string": props,
    }
    chosen.setdefault("u32", {})[BOOT_KEY] = boot


def verify_angles(tree, *, motion):
    """Match both serialized words to the selected kernel, even on repack."""
    native, boot = degrees(motion=motion)
    chosen = tree.get(CHOSEN, {})
    check(ROTATION not in chosen and chosen.get(BOOT_KEY) == pack("<I", boot) and
          tree.get(PANEL, {}).get(ROTATION) == pack("<I", native),
          "display mount and boot rotation do not match the kernel")
    return native, boot


def verify(before, after, *, motion=True):
    """Reject a changed GOP rotation, another display, or copied extra properties."""
    check(PANEL not in before and PANEL in after and CHOSEN in after,
          "conflicting or missing display description")
    check(ROTATION not in before[CHOSEN] and BOOT_KEY not in before[CHOSEN],
          "unexpected chosen display rotation")
    native, _ = verify_angles(after, motion=motion)
    check(after[PRODUCT].get(CORNERS) == pack("<II", 33, 1) and
          all(after[PRODUCT].get(k) == pack("<I", 100) for k in ("ui-background-quality", "ui-weather-quality")),
          "keep R16 panel properties")
    panel = after[PANEL]
    check(not any(ROTATION in v or "surface-type" in v
                  for k, v in after.items() if k != PANEL and (k == PRODUCT or k[:-1] == PRODUCT)),
          "multiple display descriptions")
    fb = panel.get(FRAME)
    check(type(fb) is bytes and fb.endswith(b"\0") and fb.isascii(), "missing display resource")
    verify_resources(CHROME_NAME, fb[:-1].decode("ascii"))
    check(panel == {"name": b"display0\0", "surface-type": bytes(4),
                    "display-scale": pack("<I", 2), ROTATION: pack("<I", native),
                    CORNERS: bytes.fromhex("00000442") * 4,
                    CHROME: CHROME_NAME.encode("ascii") + b"\0", FRAME: fb},
          "unexpected display properties")
