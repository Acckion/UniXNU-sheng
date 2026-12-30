# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The 24A446 display, diagnostic job and wallpaper parts of the sheng runtime."""
import contextlib
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import appinst_policy
import tablet_appinst
import tablet_validation as validation
import tablet_wallpaper as wall

# Keep the existing import surface for mounted builds and verification tools.
from tablet_display import display, sign_owner_program
from tablet_validation import DISPLAY_ABI, ENDPOINT, ORIGINAL, check, digest, validate

HERE = Path(__file__).resolve().parent
CHECK = "sheng-selfcheck"
LABEL = "org.unixnu." + CHECK
JOB = LABEL + ".plist"


def install(core, tree, settings, work, plugin, os_root=None):
    """Extend only the per-call core module. Preserve the upstream signing pass."""
    appinst_policy.check_request(settings)
    validate(settings)
    mount, script, merge = core.os_mount, core.script, core.merge_launchd_cache
    endpoint = validation.display_endpoint()
    checkdir = work / CHECK
    subprocess.run([sys.executable, "-B", HERE / "tablet-selfcheck/build.py", "--out", checkdir],
                   check=True)
    sign_owner_program(checkdir / CHECK, LABEL)
    report = dict(wallpapers={}, selfcheck_sha256=digest(checkdir / CHECK),
                  build=settings["build"], account_services="stock", installer="stock")
    client, report["appinst_sha256"] = tablet_appinst.build(tree, work / "native-appinst")
    mounted, overlays = [], []
    extra = work / "extra"
    extra.mkdir()
    display_dir = extra / "sheng-b1"

    @contextlib.contextmanager
    def scoped_mount(image, staging):
        with (contextlib.nullcontext(os_root) if os_root else mount(image, staging)) as root:
            validation.validate_system(root)
            mounted.append(root)
            try:
                yield root
            finally:
                mounted.pop()

    control = settings.get("hardware_runtime")
    if control:
        # The caller verified the control archive and original IPSW modules.
        # Reuse the Wi-Fi program only. The graphics plugin must always be
        # built from the tablet sources and checked by the normal signing pass.
        import sheng_addon
        base = Path(control["root"]).resolve(strict=True)
        paths = json.loads((base / "generated.json").read_text())
        addon = Path(paths["gpu_addon"]).resolve(strict=True)
        check(addon.parent == base and addon.stat().st_size <= 192 << 20, "control runtime path")
        raw = addon.read_bytes()
        check(hashlib.sha256(raw).hexdigest() == control["sha256"], "hardware control drift")
        entries = sheng_addon.read(raw)
        report["hardware_runtime_sha256"] = control["sha256"]

    def native(target, pagesize=None):
        check(target == "ios27" and pagesize == 16384 and len(mounted) == 1, "unexpected plugin request")
        report["display"] = display(mounted[0], Path(endpoint), display_dir)
        result = plugin(tree, mounted[0], work / "plugin")
        report["graphics"] = json.loads((work / "plugin/sources.json").read_text())
        return result

    def merge_jobs(source, directory, destination, *args, **kwargs):
        check(not (directory / JOB).exists(), "duplicate self-check")
        shutil.copyfile(checkdir / JOB, directory / JOB)
        original = merge(source, directory, destination, *args, **kwargs)
        report["jobs"] = original["added_jobs"]
        return original

    def stage(name, *args, **kwargs):
        if name == "make-wallpaper-overlay.py":
            script(name, *args, **kwargs)
            root, standard, profile = args
            prefix = wall.SETS[profile] + "-834"
            small = extra / prefix
            report["wallpapers"].update(wall.make_layout(tree, root, profile, standard, small))
            overlays.extend((prefix, small))
            return
        if name == "addon-add-dir.py" and "wifi-bin" in args[2::2]:
            check(len(overlays) == 4 and display_dir.is_dir(), "missing tablet resources")
            paths = dict(zip(args[2::2], args[3::2], strict=True))
            check(sets_ready(paths), "missing Wi-Fi or launchd overlay directory")
            if control:
                mode, data = entries["wifi-bin/unixnu-wpa_supplicant"]
                program = paths["wifi-bin"] / "unixnu-wpa_supplicant"
                check(mode == 0o755 and program.is_file() and not program.is_symlink(), "control Wi-Fi tool")
                program.write_bytes(data)
                program.chmod(mode)
                subprocess.run(["codesign", "--verify", "--strict", program], check=True)
            dest = paths["wifi-bin"] / appinst_policy.NAME
            check(not dest.exists() and not dest.is_symlink(), "appinst collision")
            shutil.copyfile(client, dest)
            dest.chmod(0o755)
            for source, parent in ((CHECK, paths["wifi-bin"]), (JOB, paths["daemons"])):
                check(not (parent / source).exists(), "file collision")
                shutil.copyfile(checkdir / source, parent / source)
            (paths["wifi-bin"] / CHECK).chmod(0o755)
            args = (*args, "sheng-b1", display_dir, *overlays)
            report["staged"] = True
        return script(name, *args, **kwargs)

    core.os_mount, core.build_native_plugin = scoped_mount, native
    core.merge_launchd_cache, core.script = merge_jobs, stage
    return report


def sets_ready(paths):
    return all(k in paths and paths[k].is_dir() for k in ("wifi-bin", "daemons", "xpc"))


def receipt(report, output):
    check(report.get("staged") and len(report["wallpapers"]) == 4
          and "/System/Library/LaunchDaemons/" + JOB in report["jobs"],
          "partial tablet runtime")
    (output / "tablet-runtime.json").write_text(json.dumps(report, indent=2) + "\n")
