# SPDX-License-Identifier: GPL-3.0-only
"""Non-unique iPad interface properties for 24A446 on the sheng tablet.

Match the property encoding in DeviceTree.j820ap.im4p. Keep the driver,
privacy, activation, memory and chip definitions separate from UI support.
"""
from struct import pack

PRODUCT = ("device-tree", "product")
MAPS = (*PRODUCT, "maps")
MARKERS = ("ui-floating-live-app", "ui-overlay-app", "ui-pinned-app", "ui-pip",
           "natural-volume-arrangement", "supports-avatars")
OPTIONS = ("medusa-overlay-app-capability", "display-mirroring", "bluetooth-le",
           "assistant", "dictation", "offline-dictation", "ptp-large-files", "supports-apple-pencil")
PROFILE = {
    "product-description": b"iPad Pro 13-inch (M5)\0",
    "sub-product-type": b"iPad17,3\0",
    "unique-model": b"J820AP\0",
    "artwork-device-idiom": b"pad\0",
    "artwork-device-subtype": pack("<I", 2752),
    "artwork-scale-factor": pack("<I", 2),
    **dict.fromkeys(MARKERS, b""),
    **dict.fromkeys(OPTIONS, pack("<I", 1)),
}
MAP_PROPERTIES = {"name": b"maps\0", "adaptive-ui": b""}
CHANGES = sorted([*PROFILE, "maps/adaptive-ui"])


def verify(tree):
    """Reject absent or mis-typed capabilities even with a fresh build report."""
    product = tree.get(PRODUCT, {})
    for key, value in PROFILE.items():
        if product.get(key) != value:
            raise ValueError("incorrect iPad product capability " + key)
    if tree.get(MAPS) != MAP_PROPERTIES:
        raise ValueError("incorrect iPad Maps properties")
    if product.get("artwork-display-gamut") != b"sRGB\0" or product.get("thin-bezel") != pack("<I", 1):
        raise ValueError("unexpected tablet panel properties")


def changes(before, after):
    verify(after)
    if MAPS in before and before[MAPS] != MAP_PROPERTIES:
        raise ValueError("different previous Maps properties")
    for key, expected in PROFILE.items():
        if key in before[PRODUCT] and before[PRODUCT][key] != expected:
            raise ValueError("conflicting previous iPad property " + key)
    return {(PRODUCT, k) for k in PROFILE}
