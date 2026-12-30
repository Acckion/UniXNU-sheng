# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Only the native AppSync client is permitted. iPadOS validates each submitted IPA."""
from hashlib import sha256

NAME = "unixnu-appinst"
ENTRY = "wifi-bin/" + NAME


def check_request(settings):
    if settings.get("appsync") is not False:
        raise ValueError("full AppSync is excluded from the signed-only profile")


def check_archive(entries, expected):
    if any(key.startswith("appsync/") or key.endswith("/libunixnu-ldid.dylib")
           for key in entries):
        raise ValueError("unexpected AppSync override or signer")
    mode, data = entries[ENTRY]
    if mode != 0o755 or not expected or sha256(data).hexdigest() != expected:
        raise ValueError("native appinst receipt mismatch")
