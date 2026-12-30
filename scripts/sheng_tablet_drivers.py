# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Apply sheng's iPadOS 24A446 board changes to private build copies."""
from pathlib import Path
import hashlib
import json
import subprocess
import tempfile

BASE = Path(__file__).resolve().parents[1]
DISPLAY = "NativeLegacyDisplay.cpp"
AUDIO = "src/NativeIOA2Audio.cpp"
AWDL = "src/nw_awdl_proto.c"
MEMORY = "NativeAdrenoMemory.cpp"
SUBMIT = "NativeAdrenoSubmit.cpp"
USERCLIENT = "NativeAdrenoUserClient.cpp"
PROFILES = {
    USERCLIENT: ("ddb6fb1c21ebbbc2a5334a2d907f12742bfb3ea236d6f835ccd337481c2aa441",
                 "tablet-gpu/driver/a740-dpu-query.patch"),
    SUBMIT: ("42778c8bd47f5b51a8a8a9642a0d9b642babfb1aa10aae01244ff71fc40ba2ec",
             "tablet-gpu/driver/a740-phase-timing.patch"),
    MEMORY: ("12faa5a22331f716fa7a3a045c1fc604dfb64fd90e0ce8f72b1b504266c30d35",
             "tablet-gpu/driver/a740-owned-spans.patch"),
    AWDL: ("094bd6cccfee915d433c26cf99c5cbd5d43b3c13f4e25835e2ab3a4462c20631",
           "tablet-awdl/cn-discovery.patch"),
    DISPLAY: ("0b68e10cb4eafb8ab71b130fcefe479017b37faea72118f8edab29f410c6b1a7",
              "tablet-display/logical-blank.patch"),
    AUDIO: ("4bad3f1513225d8a2a294a08df2d7a0534801eb398503b64705f699cf1e88729",
            "tablet-audio/mono-route.patch"),
}


def stage(component, relative, out):
    """Fail on a changed upstream source or an unexpected patch target."""
    sha, name = PROFILES[relative]
    source = (component / relative).read_bytes()
    if hashlib.sha256(source).hexdigest() != sha:
        raise ValueError("Unreviewed upstream source for " + relative)
    patch = BASE / "patches" / name
    headers = [s for s in patch.read_text().splitlines() if s.startswith(("--- ", "+++ "))]
    if headers != ["--- a/" + relative, "+++ b/" + relative]:
        raise ValueError("Unexpected board patch paths in " + name)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sheng-board-") as tmp:
        copy = Path(tmp) / relative
        copy.parent.mkdir(exist_ok=True)
        copy.write_bytes(source)
        apply = ["git", "apply", "--no-index", "--whitespace=error"]
        subprocess.run([*apply, patch], cwd=tmp, check=True)
        subprocess.run([*apply, "--reverse", "--check", patch], cwd=tmp, check=True)
        result = copy.read_bytes()
        if result == source or copy.is_symlink():
            raise ValueError("Missing board change " + name)
        target = out / copy.name
        if target.is_symlink():
            raise ValueError("Cannot stage over a symlink")
        target.write_bytes(result)
    return target


def recompile_display(root, out, check_object):
    """Replay the shared builder's actual recipe with only the board source replaced."""
    component = root / "drivers/GopFramebuffer"
    source = stage(component, DISPLAY, out / "sheng")
    original = str(component / DISPLAY)
    recipe = root / "build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json"
    record = json.loads(recipe.read_text().strip().rstrip(","))
    args = json.loads((out / "compile-command.json").read_text())
    obj = out / "NativeLegacyDisplay.o"
    if args.count(original) != 1 or args.count("-o") != 1 or args[args.index("-o")+1] != str(obj):
        raise ValueError("Unexpected display compilation recipe")
    args[args.index(original)] = str(source)
    args += ["-iquote", str(component)]
    (out / "sheng/compile-command.json").write_text(json.dumps(args, indent=2) + "\n")
    with (out / "sheng/compile.log").open("w") as log:
        subprocess.run(args, cwd=record["directory"], stdout=log, stderr=subprocess.STDOUT, check=True)
    check_object(obj.read_bytes(), "NativeLegacyDisplay")
    # Keep the regular and late-linked archives on the same revision.
    subprocess.run(["xcrun", "ar", "rcs", out / "libNativeLegacyDisplay.a", obj], check=True)
    return source
