# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Apply the reviewed MSL cache from NativeMetal #139 to an iPadOS 27 source copy.

The caller chooses the deployment target and owns the build tree. This helper
only returns text. It never modifies the checkout or a running build.
"""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

FILE = Path("objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm")
PATCH = Path(__file__).resolve().with_name("native-metal-msl.patch")
REVISION = "5c0e930fcc813bda4cbf4852c4cb6711b082ccda"
PATCH_HASH = "0cd0bb6597b870d107b0ee553a098a5332a30d8f742569116dda2af14ec829eb"
SOURCES = {
    # UniXNU/NativeMetal 19d7e705, first plain and then with the sheng function overlay.
    "7b08cd5acc758c9fe217583cff534ece9379ea5aacd2285fe90034f4c948e274":
        "efad046be893df9d4abb80d549a7dcbc9cfecc461b0996e0c7806bdf408c3094",
    "50674ddad0442e7471ace12fd68c148b50a836036e455f170edfe6260a1410b5":
        "c0600aba0c02224cdcc14a100c9a28e662effd6e4f088a34981f4e3008144802",
    # UniXNU/NativeMetal 6e484f52.
    "27573f5d553ae2dbab38194da650d7e0b4ce590405e49b3ac76651a4c3ef1623":
        "35137a9e20344dc873a27eb57d144d356e16eb3d4182bd6a94436feb83951cd0",
    # Same pin with the sheng large-constant and wallpaper changes.
    "5fac4f5d8d11aebe958d5b0c674eca9dbfb3b71e4d647f9f3a7a9c0a2c627611":
        "2092308fa521312e1eb1806a321258f1bd2dd562c4f4546033269f3042919b6c",
}


def apply(source: str) -> str:
    """Accept an exact reviewed input, fail closed on different or repeated edits."""
    payload = source.encode("utf-8")
    before = sha256(payload).hexdigest()
    if before not in SOURCES:
        raise ValueError(f"Unreviewed or already patched NativeAdrenoMetalV2.mm: {before}")
    patch = PATCH.read_bytes()
    if sha256(patch).hexdigest() != PATCH_HASH:
        raise ValueError("MSL patch differs from the reviewed subset of NativeMetal #139")
    with TemporaryDirectory(prefix="sheng-msl-") as tmp:
        mm = Path(tmp) / FILE
        mm.parent.mkdir(parents=True)
        mm.write_bytes(payload)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_CEILING_DIRECTORIES"] = str(Path(tmp).resolve().parent)
        subprocess.run(["git", "apply", "--no-index", "--whitespace=error", "-"],
                       cwd=tmp, env=env, input=patch, check=True)
        result = mm.read_bytes()
    if sha256(result).hexdigest() != SOURCES[before]:
        raise ValueError("Unexpected NativeMetal MSL output")
    return result.decode("utf-8")
