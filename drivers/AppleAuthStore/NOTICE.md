# Sources of the sheng native subset

This directory contains a selective port. It is not a checkout of the complete
AppleAuthStore driver. The sheng library has a different install name, entry
point and consumer. No existing Apple program loads it.

## UniXNU contributors

[AppleAuthStore](https://github.com/UniXNU/AppleAuthStore/tree/6721554e9f47249c95f2895f1f7b8e636168aee5)
is the submodule selected by [Xiaomi 13](https://github.com/Kerfand/UniXNU-fuxi/tree/46ca35c600e2392a7a3e7951ca114e97a0ecd23e/drivers).
The root [MPL 2.0](LICENSE) is included verbatim. The independent builder
`scripts/build-compat.py` is an adaptation under that licence. The original
`cdhash_of` function remains intact. The initial library, process model and
signing outputs have been changed for the tablet.

The following source files have their own [MIT](LICENSE.MIT) identifiers.
[source.json](source.json) records the unmodified ranges and SHA-256 of each
LF-terminated fragment at the pinned commit.

| Upstream | Range | Local use |
| --- | --- | --- |
| compat/compat_policy.h | 15–29, 555–577, 687–706 | Process roles and off-main timing policy in the startup library |
| compat/AppleAuthStoreCompat.mm | 2742–2795, 3130–3199, 6339–6378 | Domain matching and placeholder artwork in the optional metadata archive |
| compat/AppleAuthStoreCompat.mm | 6001–6008 | Adapted URL request hint in the optional client using the public property and a narrower host list |
| tests/test_compat_policy.c | 351–362, 369, 394–395, 439–444 | Host assertions |

## Kerfand and UniXNU contributors

The phone repository and the tablet share the same [BSD-2-Clause-Patent
notice](../../LICENSE). The launch cache serializer in
[store.py](../../scripts/fuxi/store.py) comes from
[build-fuxi-runtime.py lines 174–213](https://github.com/Kerfand/UniXNU-fuxi/blob/46ca35c600e2392a7a3e7951ca114e97a0ecd23e/scripts/build-fuxi-runtime.py#L174-L213).
The input fingerprint in [source.py](scripts/source.py) uses the original
lines 468–494. [store_seed.py](../../scripts/fuxi/store_seed.py) retains the
ten container entries from [prepare-fuxi-data-seed.py lines 157–164](https://github.com/Kerfand/UniXNU-fuxi/blob/46ca35c600e2392a7a3e7951ca114e97a0ecd23e/scripts/prepare-fuxi-data-seed.py#L157-L164).
The boot executable, mobile job, Apple framework adapter, integration checks
and tablet seed traversal are local work. See [scope and verification](../../docs/rf02l-store.md).
