#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Read only build configuration, object files and optional payload/kernel reports."""
import argparse
import json
from pathlib import Path
import subprocess
import tomllib


def suffixes(args):
    fields = args.split() if isinstance(args, str) else args
    return [v.partition('=')[2] for v in fields if v.partition('=')[0] == 'awdl']


def symbols(path, mode):
    if not path.is_file():
        raise SystemExit(f'Missing object {path.name}')
    return set(subprocess.check_output(['nm', mode, str(path)], text=True).splitlines())


def verify(label, expected, actual):
    if not expected.issubset(actual):
        raise SystemExit(f'{label} missing {sorted(expected - actual)}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--board', type=Path, required=True)
    p.add_argument('--objects', type=Path, required=True, help='Directory with WifiNet.late.o and WifiAwdl.o')
    p.add_argument('--probe', type=Path, help='Optional separate WifiProbe.o for incremental builds')
    p.add_argument('--kernel', type=Path, help='Matching unstripped sheng kernel')
    p.add_argument('--payload-report', type=Path, help='Build report with kernel_args')
    p.add_argument('--expect-payload', choices=('0', '1'), default='1')
    options = p.parse_args()
    profile = tomllib.loads(options.board.read_text())
    target = profile['os_overrides']['ipados-27.0.1-24A446']['payload']
    current = suffixes(target.get('kernel_args', profile['payload']['kernel_args']))
    desktop = suffixes(profile['os_overrides']['macos-27.3-26C5035r']['payload']['kernel_args'])
    if current != ['1'] or desktop != ['1']:
        raise SystemExit('Expected one enabled tablet argument and unchanged desktop setting')
    effective = None
    if options.payload_report:
        effective = suffixes(json.loads(options.payload_report.read_text())['kernel_args'])
        if effective != current or effective != [options.expect_payload]:
            raise SystemExit('Missing, duplicate or unexpected payload setting')
    elif options.expect_payload != current[0]:
        raise SystemExit('Profile and requested AWDL setting differ')

    probe = symbols(options.probe or options.objects / 'WifiProbe.o', '-uj')
    net = options.objects / 'WifiNet.late.o'
    glue = options.objects / 'WifiAwdl.o'
    sources = (net, glue)
    netdefs, gluedefs = (symbols(f, '-gjU') for f in sources)
    netuses, glueuses = (symbols(f, '-uj') for f in sources)
    verify('Primary probe', {'_sheng_wifi_net_start'}, probe)
    if '_sheng_wifi_awdl_start' in probe:
        raise SystemExit('Check for multiple AWDL startup paths')
    verify('Station', {'_nw_wifi_set_events', '_sheng_wifi_awdl_start', '_sheng_wifi_awdl_radio_power',
                       '_sheng_wifi_awdl_interface_power', '_sheng_wifi_awdl_platform_power',
                       '_kauth_cred_issuser', '_kauth_cred_get',
                       '__ZN12IOUserClient18clientHasPrivilegeEPvPKc'}, netuses)
    bridge = {'_sheng_ethernet_awdl_' + s for s in ('attach', 'link', 'ifnet', 'post_event')}
    verify('Network exports', bridge | {'_sheng_wifi_net_start', '__GLOBAL__sub_I_WifiNet.cpp',
           '__ZN19IO80211P2PInterface10gMetaClassE', '__ZN20IO80211APIUserClient10gMetaClassE'}, netdefs)
    verify('Glue', {'_sheng_wifi_awdl_' + s for s in ('start', 'radio_power', 'panel_power', 'platform_power',
           'sleep_quiesce', 'interface_power')}, gluedefs)
    bridge |= {'_nw_wifi_awdl_' + s for s in ('set_events', 'configure', 'set_chanseq',
               'status_get', 'set_service_tlvs', 'sleep_quiesce', 'tx', 'tx_action')}
    verify('Hardware and network path', bridge | {'_PE_parse_boot_argn', '_sheng_bt_set_awdl_coex'}, glueuses)
    external = netuses.union(glueuses) - netdefs - gluedefs
    aliases = {n for n in external if n.startswith('l_') and n.endswith('.ptrauth')}
    for alias in aliases:
        if alias != 'l_sheng_wifi_awdl_radio_power.ptrauth' or '_sheng_wifi_awdl_radio_power' not in gluedefs:
            raise SystemExit('Unexpected weak import alias')
    external -= aliases
    if options.kernel:
        verify('Kernel symbols', external, symbols(options.kernel, '-gjU'))
    print(json.dumps(dict(tablet=current, desktop=desktop, serialized=effective, primary_start=True,
          optional_interface=True, driver_events=True, imports=len(external), known_weak_aliases=len(aliases),
          all_imports_matched=True if options.kernel else None, peer_discovery='untested',
          data_transfer='untested'), indent=2))


if __name__ == '__main__':
    main()
