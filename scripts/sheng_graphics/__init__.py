# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Cumulative NativeMetal features for sheng. ABI and release tags stay unchanged."""
from enum import IntEnum
import os


class Profile(IntEnum):
    BASE = 0
    UI = 1
    TEXTURES = 2
    INTERACTION = 3
    PORTRAIT = 4
    TRANSITIONS = 5

    @property
    def label(self):
        return self.name.lower()


SELECTOR = "SHENG_GRAPHICS_PROFILE"
LEGACY = ("SHENG_R25_UI", "SHENG_R25_TEXTURES", "SHENG_R26", "SHENG_R26D", "SHENG_R26E")


def select(env=None):
    """Translate the existing prefix of 1s, rejecting holes and conflicting selectors."""
    env = os.environ if env is None else env
    if SELECTOR in env:
        profiles = {item.label: item for item in Profile}
        if env[SELECTOR] not in profiles:
            raise ValueError(f"{SELECTOR} must be one of {', '.join(profiles)}")
        result = profiles[env[SELECTOR]]
        for level, key in enumerate(LEGACY, 1):
            if key in env and env[key] != str(int(result >= level)):
                raise ValueError(f"{key} conflicts with {SELECTOR}={result.label}")
        return result
    enabled = 0
    for level, key in enumerate(LEGACY, 1):
        bit = env.get(key, "0")
        if bit not in ("0", "1"):
            raise ValueError(f"{key} must be 0 or 1")
        if bit == "1":
            if level != enabled + 1:
                raise ValueError(f"{key} requires {LEGACY[level - 2]}")
            enabled = level
    return Profile(enabled)


def kernel_interaction(env):
    """The standalone kernel historically accepts SHENG_R26 without UI build flags."""
    if SELECTOR in env:
        return select(env) >= Profile.INTERACTION
    flag = env.get("SHENG_R26", "0")
    if flag not in ("0", "1"):
        raise ValueError("SHENG_R26 must be 0 or 1")
    return flag == "1"


def check_package(env, records):
    """A named package must match all five probes. Keep legacy opt-in checks."""
    if SELECTOR in env:
        wanted = select(env)
        for level, name in enumerate(("ui", "texture", "interaction", "portrait", "edge"), 1):
            if records.get(name + "_probe", False) is not (wanted >= level):
                raise ValueError(f"{wanted.label} package has an unexpected {name} probe")
    else:
        edge = env.get("SHENG_R26E") == "1"
        portrait = edge or env.get("SHENG_R26D") == "1"
        if portrait and (records.get("interaction_probe") is not True or records.get("portrait_probe") is not True):
            raise ValueError("missing R26D compositor")
        if edge and records.get("edge_probe") is not True:
            raise ValueError("missing R26E compositor")
