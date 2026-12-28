# SPDX-License-Identifier: GPL-3.0-only
"""Non-unique iPad interface properties for 24A446 on the sheng tablet.

Match DeviceTree.j820ap.im4p except for the calibrated panel radius. Keep driver,
privacy, activation, memory and chip definitions separate from UI support.
"""
from fractions import Fraction
from struct import pack

PRODUCT = ("device-tree", "product")
MAPS = (*PRODUCT, "maps")
MARKERS = ("ui-floating-live-app", "ui-overlay-app", "ui-pinned-app", "ui-pip",
           "natural-volume-arrangement", "supports-avatars")
OPTIONS = ("medusa-overlay-app-capability", "display-mirroring", "bluetooth-le",
           "assistant", "dictation", "offline-dictation", "ptp-large-files", "supports-apple-pencil")
SCALE = 2
R15_PROFILE = {
    "product-description": b"iPad Pro 13-inch (M5)\0",
    "sub-product-type": b"iPad17,3\0",
    "unique-model": b"J820AP\0",
    "artwork-device-idiom": b"pad\0",
    "artwork-device-subtype": pack("<I", 2752),
    "artwork-scale-factor": pack("<I", SCALE),
    **dict.fromkeys(MARKERS, b""),
    **dict.fromkeys(OPTIONS, pack("<I", 1)),
}
MAP_PROPERTIES = {"name": b"maps\0", "adaptive-ui": b""}
R15_CHANGES = sorted([*R15_PROFILE, "maps/adaptive-ui"])
# Xiaomi DevicesAndroidOverlay, rounded_corner_radius{,_top,_bottom}.
# The rational is in logical points and follows the fuxi device tree format.
PANEL_RADIUS_PX = 66
RADIUS_PT = Fraction(PANEL_RADIUS_PX, SCALE)
R16_PROPERTIES = {
    "display-corner-radius": pack("<II", RADIUS_PT.numerator, RADIUS_PT.denominator),
    "ui-background-quality": pack("<I", 100),
    "ui-weather-quality": pack("<I", 100),
    "compatible-device-fallback": b"iPad16,5\0",
}
PROFILE = {**R15_PROFILE, **R16_PROPERTIES}
CHANGES = sorted([*R15_CHANGES, *R16_PROPERTIES])


def _profile(revision):
    if revision == 16:
        return PROFILE
    if revision == 15:
        return R15_PROFILE
    raise ValueError("unsupported iPad feature revision")


def verify(tree, revision=16):
    """Reject absent or mis-typed capabilities even with a fresh build report."""
    product = tree.get(PRODUCT, {})
    if revision == 15 and R16_PROPERTIES.keys() & product.keys():
        raise ValueError("unexpected R16 fields in R15 control")
    for key, value in _profile(revision).items():
        if product.get(key) != value:
            raise ValueError("incorrect iPad product capability " + key)
    if tree.get(MAPS) != MAP_PROPERTIES:
        raise ValueError("incorrect iPad Maps properties")
    if product.get("artwork-display-gamut") != b"sRGB\0" or product.get("thin-bezel") != pack("<I", 1):
        raise ValueError("unexpected tablet panel properties")


def changes(before, after, revision=16):
    verify(after, revision)
    if MAPS in before and before[MAPS] != MAP_PROPERTIES:
        raise ValueError("different previous Maps properties")
    profile = _profile(revision)
    for key, expected in profile.items():
        if key in before[PRODUCT] and before[PRODUCT][key] != expected:
            raise ValueError("conflicting previous iPad property " + key)
    return {(PRODUCT, k) for k in profile}
