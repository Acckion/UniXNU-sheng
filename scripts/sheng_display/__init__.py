# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Small, import-safe helpers for the sheng display kit."""


def require(v, why):
    if not v:
        raise SystemExit(why)
