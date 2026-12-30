# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The 24A446 display, diagnostic job and wallpaper parts of the sheng runtime."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

from sheng import tablet_wallpaper as wall
from sheng.brightness import b1

HERE = Path(__file__).resolve().parent
CHECK = "sheng-selfcheck"
LABEL = "org.unixnu." + CHECK
JOB = LABEL + ".plist"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(ok, why):
    if not ok:
        raise ValueError(why)


def layout_version(image):
    """Distinguish an archived probe from the six-parent check in new builds."""
    check(b"layout-v1 visible=" in image, "missing original OS path probe")
    tag = b"parents-v2 visible=" in image
    fixed = b"/private/var/containers/Data/InternalDaemon\0" in image
    check(tag == fixed, "incomplete parent directory probe")
    return 2 if tag else 1


def temp_observer(image):
    """Keep the six-parent v2 mask stable. Verify the extra record independently."""
    tag = b"temp-v1 mobile=" in image
    markers = (b"/private/var/mobile/tmp\0", b"/private/var/tmp\0",
               b"/private/var/containers/Temp\0", b"/private/var/containers/Data\0",
               b"/private/var/mobile/Containers\0", b"/private/var/mobile/Library/Caches\0")
    check(all((s in image) == tag for s in markers), "partial temporary directory observer")
    if tag:
        check(layout_version(image) == 2 and b"/private/var/mobile/Containers/Temp\0" in image
              and b"/private/var/mobile/Containers/Data/InternalDaemon\0" in image,
              "unexpected temporary directory topology")
    return tag


TYPE_PLUGINS = {
    'AMSAccountAuthenticationPlugin': ('iTunesStore',),
    'AppleIDAuthentication': ('AppleID', 'AppleAccount'),
    'AppleIDSSOAuthenticationPlugin': ('AppleIDAuthentication',),
    'CloudKitAuthenticationPlugin': ('CloudKit',),
}


def type_observer(image):
    tag = b'types-v1 round=%u match=' in image
    markers = [b'types-v1 skipped\0', b'types-v1 round=%u timeout\0',
               b'accountTypeWithAccountTypeIdentifier:\0',
               *[b'com.apple.account.' + name.encode('ascii') + b'\0'
                 for kinds in TYPE_PLUGINS.values() for name in kinds]]
    check(all((s in image) == tag for s in markers), 'partial type observer')
    if tag:
        check(temp_observer(image), 'type observer requires layout context')
    return tag


def sign_owner_program(path, identifier):
    subprocess.run(["codesign", "--force", "--sign", "-", "--pagesize", "16384",
                    "--digest-algorithm", "sha256", "--identifier", identifier, path], check=True)
    subprocess.run(["codesign", "--verify", "--strict", path], check=True)


def validate(settings):
    check(settings.get("target") == "ios27" and settings.get("build") == "24A446"
          and settings.get("page_size") == 16384 and settings.get("gpu_backend") == "native",
          "require 24A446, 16 KiB and NativeMetal")
    check(settings.get("apple_auth_compat") is False and settings.get("appsync") is False,
          "this profile uses stock Apple account and installation services")
    check(not settings.get("gpu_addon") and not settings.get("trust_cache") and
          settings.get("gpu_addon_enabled", True), "build the runtime from source and original OS modules")
    check(not settings.get("init_data") and Path(settings["data_ramdisk"]).is_file(),
          "only a pre-existing matching Data seed is supported")
    check(settings.get("wifi_launchd_cache") and settings.get("wifi_bin_prefix") == "wifi-bin"
          and settings.get("wallpapers") == list(wall.SETS), "unexpected OS layout")


def install(core, tree, settings, work, plugin, os_root=None):
    """Extend only the per-call core module. Preserve the upstream signing pass."""
    validate(settings)
    mount, script, merge = core.os_mount, core.script, core.merge_launchd_cache
    endpoint = os.environ.get("SHENG_B1_ENDPOINT")
    check(endpoint, "supply the existing sheng B1 display endpoint via SHENG_B1_ENDPOINT")
    checkdir = work / CHECK
    subprocess.run([sys.executable, "-B", HERE / "tablet-selfcheck/build.py", "--out", checkdir],
                   check=True)
    sign_owner_program(checkdir / CHECK, LABEL)
    check(type_observer((checkdir / CHECK).read_bytes()), "old self-check in new build")
    report = dict(wallpapers={}, selfcheck_sha256=digest(checkdir / CHECK),
                  service_layout=2, temp_observer=True, type_observer=True,
                  build=settings["build"], account_services="stock", installer="stock")
    mounted, overlays = [], []
    extra = work / "extra"
    extra.mkdir()
    display_dir = extra / b1.OVERLAY

    @contextlib.contextmanager
    def scoped_mount(image, staging):
        with (contextlib.nullcontext(os_root) if os_root else mount(image, staging)) as root:
            version = plistlib.loads((root / "System/Library/CoreServices/SystemVersion.plist").read_bytes())
            check(version.get("ProductBuildVersion") == "24A446", "unexpected OS build")
            # Stage once from the verified OS mount, independent of the graphics backend.
            if "display" not in report:
                report["display"] = b1.stage(root, Path(endpoint), display_dir, sign_owner_program)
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
            for source, parent in ((CHECK, paths["wifi-bin"]), (JOB, paths["daemons"])):
                check(not (parent / source).exists(), "file collision")
                shutil.copyfile(checkdir / source, parent / source)
            (paths["wifi-bin"] / CHECK).chmod(0o755)
            args = (*args, b1.OVERLAY, display_dir, *overlays)
            report["staged"] = True
        return script(name, *args, **kwargs)

    core.os_mount, core.build_native_plugin = scoped_mount, native
    core.merge_launchd_cache, core.script = merge_jobs, stage
    return report


def sets_ready(paths):
    return all(k in paths and paths[k].is_dir() for k in ("wifi-bin", "daemons", "xpc"))


def receipt(report, output):
    check(report.get("staged") and report.get("display") and len(report["wallpapers"]) == 4
          and "/System/Library/LaunchDaemons/" + JOB in report["jobs"],
          "partial tablet runtime")
    (output / "tablet-runtime.json").write_text(json.dumps(report, indent=2) + "\n")
