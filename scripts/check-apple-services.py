#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare the stock J820AP jobs, prelinked kernel, launch cache and staged service paths.

Reads only the sealed OS tree, build metadata and local images. It never reads
the mounted Data volume, contacts a service or interprets credentials.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re

from sheng_addon import require, read
import tablet_runtime as tablet
from sheng import sheng_ui_policy
from sheng import sheng_refresh
from sheng.brightness import b1

GROUPS = {
    'network_clock': 'wifid configd mDNSResponder.reloaded nsurlsessiond trustd timed nehelper networkserviceproxy',
    'nearby': 'wifip2pd bluetoothd BlueTool sharingd sharing.airdropui rapportd nearbyd devicesharingd',
    'account': 'appleidsetupd accountsd appleaccountd akd adid securityd mobileactivationd',
    'account_recovery': 'cdpd SecureBackupDaemon protectedcloudstorage.protectedcloudkeysyncing',
    'store': 'appstored itunesstored appstorecomponentsd jetpackassetd amsaccountsd '
             'amsengagementd storekitd mobile.installd mobileassetd containermanagerd',
    'icloud': 'cloudd cloudd.sync bird bird.sync FileProvider FileProvider.sync cloudphotod '
              'cloudphotod.sync contactsd calaccessd dataaccess.dataaccessd',
    'notifications': 'apsd usernotificationsd identityservicesd',
    'separate': 'backupd familycircled icloud.findmydeviced icloud.fmflocatord imagent',
    'tablet_ui': 'airplayd mediaremoted replayd ptpd assistantd siriinferenced corespeechd '
                 'assistivetouchd geod avatarsd siriappintentsd sirittsd pencil.pairing handwritingd',
    'interface': 'SpringBoard backboardd lsd runningboardd dasd tccd',
}
# In 24A446 endpoints are not always named after their executable.
# Some stock services share endpoints under different session conditions.
ENDPOINTS = {
    'pencil.pairing': 'pencil.pairing.services', 'handwritingd': 'handwritingd.pksettings',
    'airplayd': 'airplay.discoverybroker', 'ptpd': 'usbptpd.demand',
    'mediaremoted': 'mediaremoted.xpc', 'replayd': 'replayd', 'geod': 'geod',
    'assistantd': 'assistant.announcement_state.service', 'corespeechd': 'corespeech.corespeechd.xpc',
    'avatarsd': 'avatar.service', 'assistivetouchd': 'assistivetouchd.drag.xpc',
    'siriinferenced': 'sirisuggestions', 'sirittsd': 'sirittsd',
    'siriappintentsd': 'private.siriappintentsd.orchestrator',
    'wifip2pd': 'wifip2pd', 'sharingd': 'sharing.airdrop.service',
    'sharing.airdropui': 'sharing.airdropui.services',
    'nehelper': 'networkd_privileged', 'networkserviceproxy': 'networkserviceproxy',
    'timed': 'timed.xpc', 'mobileactivationd': 'mobileactivationd',
    'appleidsetupd': 'appleidsetup.xpc appleidsetupd.setup.xpc',
    'appleaccountd': 'aa.daemon.xpc aa.identity.xpc aa.accountService.xpc aps.appleaccountd',
    'cdpd': 'cdp.daemon', 'SecureBackupDaemon': 'SecureBackupDaemon SecureBackupDaemon.concurrent',
    'protectedcloudstorage.protectedcloudkeysyncing': 'protectedcloudstorage.protectedcloudkeysyncing',
    'trustd': 'trustd', 'dasd': 'duetactivityscheduler',
    'akd': 'ak.auth.xpc ak.anisette.xpc ak.aps', 'adid': 'adid',
    'accountsd': 'accountsd.accountmanager', 'securityd': 'securityd securityd.ckks',
    'appstored': 'appstored.installcoordination appstored.xpc.storequeue',
    'itunesstored': 'itunesstored.xpc', 'appstorecomponentsd': 'appstorecomponentsd.xpc',
    'jetpackassetd': 'jetpackassetd.xpc aps.jetpackassetd',
    'amsaccountsd': 'xpc.amsaccountsd', 'mobile.installd': 'mobile.installd',
    'cloudd': 'cloudd', 'bird': 'bird bird.push', 'cloudphotod': 'cloudphotod',
    'apsd': 'apsd apsd.nsxpc', 'usernotificationsd': 'usernotifications.tool',
}
APPS = {
    'AppStore': 'AppStore', 'Photos': 'mobileslideshow', 'MobileNotes': 'mobilenotes',
    'Contacts': 'MobileAddressBook', 'MobileCal': 'mobilecal', 'Files': 'DocumentsApp',
    'FaceTime': 'facetime', 'FindMy': 'findmy', 'MobileSMS': 'MobileSMS',
}
OS_CACHE = 'System/Library/xpc/launchd.plist'
OWNER = {'org.unixnu.wifi.supplicant', tablet.LABEL, tablet.ANISETTED_LABEL}
SAPD_LABEL = tablet.SAPD_LABEL
NACD_LABEL = tablet.NACD_LABEL
DAEMONS = '/System/Library/LaunchDaemons/'
STOCK_PROBE = DAEMONS + 'com.apple.backboardd.plist'
OWNER_PROBE = DAEMONS + tablet.JOB
LEGACY_PROBE = DAEMONS + 'org.blu-sharky.adrenoprobed.plist'
PRIVATE = 'System/Library/PrivateFrameworks/'
TWO_FACTOR = PRIVATE + 'AuthKitUI.framework/PlugIns/AKSecondFactorAlert.appex'
BUNDLES = [PRIVATE + s + '.framework' for s in
           ('AuthKit', 'AuthKitUI', 'JetPack', 'JetCore', 'JetEngine', 'AppleMediaServices',
            'CloudKitDaemon', 'ApplePushService', 'AppStoreComponents', 'AppStoreDaemon')]
BUNDLES += ['System/Library/Frameworks/' + s + '.framework' for s in ('Accounts', 'CloudKit', 'StoreKit')]


def actual(root, name):
    require(name and name.startswith('/') and '..' not in Path(name).parts, 'unexpected OS path')
    p = (root / name.lstrip('/')).resolve(strict=True)
    require(p.is_relative_to(root) and p.is_file() and p.stat().st_size > 0,
            'file missing from the sealed OS volume')
    return p


def path(job):
    program = job.get('Program') or job['ProgramArguments'][0]
    require(isinstance(program, str) and program.startswith('/'), 'job has no executable path')
    return program


def index(cache):
    # Several unrelated stock jobs have alternative files with the same label.
    # Compare every one by its original path, enforcing uniqueness on selected jobs.
    selected = OWNER | {SAPD_LABEL, NACD_LABEL} | {
        'com.apple.' + name for members in GROUPS.values() for name in members.split()}
    jobs = {}
    for key, job in cache['LaunchDaemons'].items():
        label = job['Label']
        if label not in selected:
            continue
        require(label not in jobs, 'duplicate launch job ' + label)
        jobs[label] = (key, job)
    return jobs


def startup_diagnostics(root, system):
    # The union probes Preferences and Weather. The sealed store executable
    # and its later LaunchServices registration are separate observations.
    def resource(relative, directory=False):
        item = root
        for part in Path(relative).parts:
            item /= part
            if item.is_symlink():
                return 'symlink-unchecked'
        if not item.exists():
            return 'missing'
        if directory:
            return 'directory' if item.is_dir() else 'unexpected-type'
        if not item.is_file():
            return 'unexpected-type'
        return 'present' if item.stat().st_size > 0 else 'empty'

    jobs = {name: [] for name in ('lsd', 'runningboardd', 'dasd', 'networkd')}
    for job in system['LaunchDaemons'].values():
        args = job.get('ProgramArguments')
        program = job.get('Program') or (args[0] if isinstance(args, list) and args else None)
        if not isinstance(program, str) or not program.startswith('/') or '..' in Path(program).parts:
            continue
        name = Path(program).name
        if name not in jobs:
            continue
        disabled = job.get('Disabled')
        jobs[name].append(dict(
            label=job['Label'], executable=resource(program.lstrip('/')),
            disabled='conditional' if isinstance(disabled, dict) else disabled is True,
            run_at_load=job.get('RunAtLoad') is True, mach_services=len(job.get('MachServices') or {})))

    return dict(system_jobs_by_program=jobs,
                union_lower_probe=resource('Applications/Preferences.app/Info.plist'),
                union_upper_probe=resource('private/var/staged_system_apps/Weather.app/Info.plist'),
                scheduler_model=resource('usr/libexec/freezer_app_ranking_model.mlmodelc', directory=True),
                store_registered='unobserved', scheduler_activated='unobserved')


def account_type_resources(root):
    """Only fixed bundle declarations. Code can reside in the shared cache."""
    declarations = {}
    for plugin, names in tablet.TYPE_PLUGINS.items():
        bundle = '/System/Library/Accounts/Authentication/' + plugin + '.bundle/'
        info = plistlib.loads(actual(root, bundle + 'Info.plist').read_bytes())
        kinds = info.get('ACSupportedAccountTypes')
        require(info.get('CFBundleExecutable') == plugin and isinstance(kinds, list),
                'unexpected authentication bundle')
        for name in names:
            require('com.apple.account.' + name in kinds, 'account type not declared')
            declarations[name] = plugin
    return declarations


def resources(root, system):
    info = plistlib.loads(actual(root, '/System/Library/CoreServices/SystemVersion.plist').read_bytes())
    require(info['ProductBuildVersion'] == '24A446', 'expected iPadOS build 24A446')
    apps = {}
    for folder, appid in APPS.items():
        location = '/private/var/staged_system_apps/' + folder + '.app/'
        meta = plistlib.loads(actual(root, location + 'Info.plist').read_bytes())
        require(meta['CFBundleIdentifier'] == 'com.apple.' + appid, 'unexpected staged application')
        apps[folder] = actual(root, location + meta['CFBundleExecutable']).stat().st_size
    require('/' + TWO_FACTOR in system['AppExtensions'], 'missing AuthKit second-factor extension')
    actual(root, '/' + TWO_FACTOR + '/AKSecondFactorAlert')
    for bundle in BUNDLES:
        meta = plistlib.loads(actual(root, '/' + bundle + '/Info.plist').read_bytes())
        require(meta.get('CFBundleIdentifier', '').startswith('com.apple.'), 'unexpected system bundle')
    jet = actual(root, '/' + PRIVATE + 'AppleMediaServices.framework/app.jetpack')
    return dict(build='24A446', staged_executable_sizes=apps, framework_metadata=len(BUNDLES),
                two_factor_extension=True, media_services_resource_bytes=jet.stat().st_size,
                startup=startup_diagnostics(root, system),
                type_declarations=account_type_resources(root),
                downloaded_jetpack_cache='unobserved', container_access='unobserved')


def compare_cache(system, candidate, owners=None):
    require(set(system) == set(candidate) and all(value == candidate[key] for key, value in system.items()
                                                  if key != 'LaunchDaemons'), 'system cache metadata changed')
    base = index(system)
    current = index(candidate)
    owners = set(OWNER if owners is None else owners)
    require(set(current) == set(base) | owners, 'missing or unexpected launch jobs')
    changed = {}
    additions = {'/System/Library/LaunchDaemons/' + name + '.plist' for name in owners}
    require(set(candidate['LaunchDaemons']) == set(system['LaunchDaemons']) | additions,
            'unexpected launch cache paths')
    for key, job in system['LaunchDaemons'].items():
        name = job['Label']
        now = candidate['LaunchDaemons'][key]
        fields = sorted(k for k in job.keys() | now.keys()
                        if k not in job or k not in now or job[k] != now[k] or type(job[k]) is not type(now[k]))
        if fields:
            changed[name] = fields
            if name == 'com.apple.BlueTool':
                require(set(fields) <= {'UserName', 'EnableTransactions', 'EnablePressuredExit', 'ThrottleInterval'},
                        'unexpected Bluetooth job changes')
            elif name == 'com.apple.iconservices.iconservicesagent':
                expected = dict(job.get('EnvironmentVariables', {}), FORCE_SOFTWARE_RENDERER='0', CI_ENABLE_METAL_GPU='0')
                require(fields == ['EnvironmentVariables'] and now['EnvironmentVariables'] == expected,
                        'unexpected icon rendering environment')
            else:
                raise ValueError('modified Apple service ' + name)
    stock = {key for job in system['LaunchDaemons'].values() for key in job.get('MachServices', {})}
    for label in owners:
        job = current[label][1]
        require(not set(job.get('MachServices', {})).intersection(stock), 'owner shadows an OS endpoint')
    return current, changed


SETTINGS = ("MultitaskingAndGesturesSettings", "PictureInPictureSettings", "AirDropSettings",
            "AirPlayAndHandoffSettings", "SiriSettings", "KeyboardSettings", "DisplayAndBrightness",
            "PencilSettings")


def preference_panes(root):
    # An installed bundle proves only that the system ships the entry point.
    for name in SETTINGS:
        bundle = "/System/Library/PreferenceBundles/" + name + ".bundle/"
        info = plistlib.loads(actual(root, bundle + "Info.plist").read_bytes())
        require(info.get("CFBundleIdentifier") and info.get("CFBundleExecutable"),
                "invalid settings bundle " + name)
        actual(root, bundle + info["CFBundleExecutable"])
    return list(SETTINGS)


def account_job(job):
    """Check 24A446 launch semantics without opening the daemon's container."""
    require(job.get('Label') == 'com.apple.adid' and path(job) == '/usr/libexec/adid',
            'unexpected system registration job')
    require(job.get('UserName') == job.get('GroupName') == 'mobile' and
            job.get('com.apple.security.system-container') is True, 'unexpected adid isolation')
    keep = job.get('KeepAlive')
    require(job.get('RunAtLoad') is False and isinstance(keep, dict) and
            set(keep) == {'Crashed'} and keep['Crashed'] is True and
            job.get('EnablePressuredExit') is True, 'unexpected adid lifecycle')
    return dict(user='mobile', system_container=True, run_at_load=False,
                restart_on_crash=True, pressured_exit=True, state_persistence='unobserved')


def declared_endpoints(suffix, job):
    expected = ['com.apple.' + name for name in ENDPOINTS.get(suffix, '').split()]
    services = job.get('MachServices', {})
    require(isinstance(services, dict) and all(
        services.get(name) is True or isinstance(services.get(name), dict) for name in expected
    ), 'missing or disabled endpoint on com.apple.' + suffix)
    return expected


def inventory(root, jobs):
    result = {}
    for key, members in GROUPS.items():
        result[key] = {}
        for suffix in members.split():
            label = 'com.apple.' + suffix
            require(label in jobs, 'missing ' + label)
            _, job = jobs[label]
            program = path(job)
            actual(root, program)
            require(job.get('Disabled') is not True, 'statically disabled ' + label)
            expected = declared_endpoints(suffix, job)
            result[key][suffix] = dict(program=program, checked_endpoints=expected, endpoints=len(job.get('MachServices', {})),
                                       conditional=isinstance(job.get('Disabled'), dict))
            if suffix == 'adid':
                result[key][suffix]['policy'] = account_job(job)
    return result


def check_probe_base(root):
    # The first path must be visible below the union, the second only above
    # it. A successful lookup is evidence of visibility, never of execution.
    stock = actual(root, STOCK_PROBE)
    require(plistlib.loads(stock.read_bytes()).get('Label') == 'com.apple.backboardd',
            'unexpected base job for visibility probe')
    require(not os.path.lexists(root / OWNER_PROBE.lstrip('/')),
            'owner probe already present on base OS')


def check_mount_probe(image):
    for name in (STOCK_PROBE, OWNER_PROBE):
        require(name.encode() + b'\0' in image, 'missing job visibility probe: ' + name)
    require(LEGACY_PROBE.encode() + b'\0' not in image, 'stale job visibility probe')


def check_addon(root, system, addon):
    check_probe_base(root)
    entries = read(addon)
    sapd = 'bin/unixnu-sapd' in entries or 'daemons/' + SAPD_LABEL + '.plist' in entries
    require(('bin/unixnu-sapd' in entries) == ('daemons/' + SAPD_LABEL + '.plist' in entries),
            'partial sapd runtime')
    nacd = 'bin/unixnu-nacd' in entries or 'daemons/' + NACD_LABEL + '.plist' in entries
    require(('bin/unixnu-nacd' in entries) == ('daemons/' + NACD_LABEL + '.plist' in entries),
            'partial nacd runtime')
    owners = OWNER | ({SAPD_LABEL} if sapd else set()) | ({NACD_LABEL} if nacd else set())
    allowed = ('addons/', 'wifi-bin/', 'bluetooth-bin/', 'bluetooth-lib/', 'etc/wifi/', 'xpc/',
               'daemons/', 'sheng-backlight/', 'firmware/', 'wallpaper/', 'wallpaper-834/',
               'wallpaper-floating/', 'wallpaper-floating-834/', 'lib/', 'bin/', 'appsync/')
    require(all(n.startswith(allowed) for n in entries), 'unexpected service or application tree')
    require({n for n in entries if n.startswith('xpc/')} == {'xpc/launchd.plist', 'xpc/launchd.plist.sig'},
            'launch cache and detached signature required')
    require(entries['xpc/launchd.plist.sig'][1], 'empty cache signature')
    candidate = plistlib.loads(entries['xpc/launchd.plist'][1])
    jobs, changed = compare_cache(system, candidate, owners)
    require({n for n in entries if n.startswith('daemons/')} == {'daemons/' + n + '.plist' for n in owners},
            'unexpected owner jobs')
    owner_paths = {
        'org.unixnu.wifi.supplicant': 'wifi-bin/unixnu-wpa_supplicant',
        tablet.LABEL: 'wifi-bin/sheng-selfcheck',
        tablet.ANISETTED_LABEL: 'bin/unixnu-anisetted',
        NACD_LABEL: 'bin/unixnu-nacd',
        SAPD_LABEL: 'bin/unixnu-sapd',
    }
    for label in owners:
        file = label + '.plist'
        key, job = jobs[label]
        require(key == '/System/Library/LaunchDaemons/' + file and
                job == plistlib.loads(entries['daemons/' + file][1]), 'launch job differs from addon')
        exe = path(job)
        require(exe.startswith('/usr/libexec/') and owner_paths[label].split('/', 1)[1] == Path(exe).name
                and entries[owner_paths[label]][0] == 0o755, 'missing executable for ' + label)
    require(jobs[tablet.LABEL][0] == OWNER_PROBE and
            jobs[tablet.LABEL][1] == plistlib.loads((tablet.HERE / 'tablet-selfcheck' / tablet.JOB).read_bytes()),
            'unexpected startup privileges')
    auth_plists = {
        tablet.ANISETTED_LABEL: tablet.HERE.parent / 'patches/apple-auth-store/plists/org.unixnu.anisetted.plist',
        NACD_LABEL: tablet.HERE.parent / 'patches/apple-auth-store/plists/org.unixnu.nacd.plist',
        SAPD_LABEL: tablet.HERE.parent / 'drivers/AppleAuthStore/sapd/org.unixnu.sapd.plist',
    }
    for label, plist_path in auth_plists.items():
        if label == SAPD_LABEL and not sapd:
            continue
        if label == NACD_LABEL and not nacd:
            continue
        require(entries['daemons/' + label + '.plist'][1] == plist_path.read_bytes(),
                'unexpected account service plist')
    require(entries.get('lib/libunixnu_apple_auth_store.dylib', (None,))[0] == 0o755 and
            entries.get('bin/unixnu-anisetted', (None,))[0] == 0o755, 'missing AppleAuthStore runtime')
    require(b'AAAbsintheSapd' in entries['lib/libunixnu_apple_auth_store.dylib'][1],
            'AppleAuthStore lacks the sheng sapd Absinthe route')
    require(b'store alignment mode=' in entries['lib/libunixnu_apple_auth_store.dylib'][1],
            'AppleAuthStore lacks the sheng store GUID alignment')
    auth_exact = {'lib/libunixnu_apple_auth_store.dylib', 'bin/unixnu-anisetted'}
    if nacd:
        auth_exact |= {'bin/unixnu-nacd'}
    if sapd:
        auth_exact |= {'bin/unixnu-sapd', 'bin/unixnu-fp-engines/libCoreFP.so',
                       'bin/unixnu-fp-engines/libstoreapi.so', 'bin/unixnu-fp-engines/AOSKit_x86_64.zlib'}
    require({n for n in entries if n.startswith(('lib/', 'bin/'))} == auth_exact,
            'unexpected account runtime tree')
    appsync_execs = {
        'appsync/lib/UniXNUAppSync.dylib', 'appsync/lib/libunixnu-ldid.dylib',
        'appsync/libexec/unixnu-appinst', 'appsync/libexec/installd',
        'appsync/helper/com.apple.MobileInstallationHelperService',
        'appsync/coreservices/SpringBoard.app/SpringBoard',
    }
    require(all(entries.get(n, (None,))[0] == 0o755 for n in appsync_execs), 'missing AppSync executable overlay')
    for marker in ('appsync/helper/UniXNUAppSync.runtime',
                   'appsync/coreservices/SpringBoard.app/UniXNUAppSync.runtime'):
        require(entries.get(marker) == (0o644, b'24A446\n'), 'missing AppSync runtime marker')
    exact = {'wifi-bin/sheng-selfcheck', 'wifi-bin/unixnu-wpa_supplicant'}
    require({p for p in entries if p.startswith('wifi-bin/')} == exact,
            'unexpected executable overlay')
    b1.verify_overlay(entries)
    return dict(original_jobs=len(system['LaunchDaemons']), final_jobs=len(candidate["LaunchDaemons"]), owner_jobs=sorted(owners),
                changed_jobs=changed, checked=inventory(root, jobs), addon_files=len(entries),
                service_layout=tablet.layout_version(entries['wifi-bin/sheng-selfcheck'][1]),
                temp_observer=tablet.temp_observer(entries['wifi-bin/sheng-selfcheck'][1]),
                type_observer=tablet.type_observer(entries['wifi-bin/sheng-selfcheck'][1]),
                addon_sha256=hashlib.sha256(addon).hexdigest(), os_jobs_preserved=True)


def check_kernel(image, args):
    for text in (b'owner-staged-apps=1', b'owner-dataprotect=1',
                 b'disable-jobs=com.apple.cameracaptured,com.apple.CommCenter,com.apple.ReportMemoryException,com.apple.fairplayd.A2 ',
                 b'jetsam-min-mb=256',
                 b'sheng_governors_touch_started', b'sheng-input-wake', b'sheng_gpu_touch_started',
                 b'qcom_iris_encoder_start_input', b'qcom_dwc3_usb_host_attached',
                 b'wifi-net: event subscription', b'armcpu-psci-idle=2',
                 b'gpu-ifpc=0 gpu-dcvs-boost-ms=200 gpu-dcvs-hid-boost=1', b'edge-pe-spill=1', b'sheng-batt-notify',
                 b' armcpu-spi-ipi=1 armcpu-self-ipi=1 ', b' platform-sleep-psci=0 platform-sleep-wake-after=15 ',
                 b'appsync=1 ios-auth-compat=1 ios-store-compat=1 unixnu-fp-pager=1',
                 b'libunixnu_apple_auth_store.dylib', b'/usr/libexec/unixnu-anisetted',
                 b'/private/var/ngpu/appsync/', b'/usr/libexec/unixnu-appinst', b'[appsync-trust]'):
        require(text in image, 'missing tablet policy ' + text.decode())
    check_mount_probe(image)
    b1.verify_kernel(image)
    require(b'libunixnu_ios_auth_compat.dylib' not in image, 'legacy account overlay in kernel')
    selected = {}
    for arg in args:
        key, _, value = arg.partition('=')
        require(key not in selected, 'duplicate boot argument ' + key)
        selected[key] = value
    sheng_ui_policy.state_tag(image)  # R25 shares the measured passive R24 kernel.
    expected = {'data-persist': '2', 'native-ufs-root': '1', 'board-clock': '8', 'lite': '0',
                'audio': '4', 'wifi': '5', 'bluetooth': '1', 'gpu-addon': '1',
                'sheng-tap-ms': '175', 'backlight': '1', 'usb': '1', 'awdl': '1',
                'dpu-ubwc': '2', 'gpu-owned-coherent': '1', 'dpu-layers': '2',
                'build-tag': sheng_refresh.profile(args), 'window-auto': '0',
                'offline-legacy-unit-scale': '2',
                'als': '1', 'adsp': '2', 'dp': '1', 'platform-sleep': '1'}
    require(all(selected.get(k) == v for k, v in expected.items()), 'unexpected tablet boot profile')
    forbidden = {'gpu-dcvs-boost-ms', 'data-reset', 'autoreset', 'passcode-reset', 'svc', 'disable-jobs', 'enable-jobs',
                 'vmm-hide', 'aks-data-identity', 'aks-keybag', 'armcpu-spi-ipi',
                 'armcpu-self-ipi', 'platform-sleep-psci', 'platform-sleep-wake-after', 'dp-uor', 'qsh-ro', 'bt-awdl-coex', 'bt-pace'}
    require(not forbidden.intersection(selected), 'unexpected boot override')
    return dict(kernel_sha256=hashlib.sha256(image).hexdigest(), profile=expected, job_visibility_probe=tablet.LABEL,
                unavailable_media_job='com.apple.fairplayd.A2',
                epoch_present=bool(re.fullmatch('[0-9]{10}', selected.get('epoch', ''))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--os-root', type=Path, required=True)
    for label in ('kernel', 'addon', 'payload-report', 'out'):
        parser.add_argument('--' + label, type=Path)
    args = parser.parse_args()
    root = args.os_root.resolve(strict=True)
    require(os.statvfs(root).f_flag & os.ST_RDONLY, 'use a read-only OS mount')
    system = plistlib.loads(actual(root, '/' + OS_CACHE).read_bytes())
    report = dict(utc_accuracy='unobserved', registration_exchange='unobserved',
                  resources=resources(root, system), preference_panes=preference_panes(root), device_verified=False,
                  sign_in='unverified', catalogue='unverified', sync='unverified', push_delivery='unverified')
    if args.addon:
        report.update(check_addon(root, system, args.addon.read_bytes()))
    else:
        report.update(checked=inventory(root, index(system)), original_jobs=len(system['LaunchDaemons']))
    if args.kernel or args.payload_report:
        require(args.kernel and args.payload_report and args.addon, 'supply kernel, addon and payload report together')
        meta = json.loads(args.payload_report.read_text())
        image = args.kernel.read_bytes()
        # The EFI builder installs the panic display after the independent
        # prelink. kernel_sha256 describes the input, payload_kernel_sha256
        # describes the actual kernel carried by the EFI volume.
        require(hashlib.sha256(image).hexdigest() == meta['payload_kernel_sha256'], 'EFI kernel hash mismatch')
        require(report['addon_sha256'] == meta['gpu_addon_sha256'], 'EFI addon hash mismatch')
        report['prelinked_kernel_sha256'] = meta['kernel_sha256']
        report.update(check_kernel(image, meta['kernel_args'].split()))
        require(report['epoch_present'], 'no clock hint')
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + '\n')
    print('24A446:', report['original_jobs'], 'stock jobs,', report.get('final_jobs', 'pending'),
          'final jobs,', sum(len(value) for value in report['checked'].values()),
          'checked native jobs. Account, Store, iCloud and APNs require device tests.')


if __name__ == '__main__':
    main()
