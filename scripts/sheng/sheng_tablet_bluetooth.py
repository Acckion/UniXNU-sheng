# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Board hooks for the pinned WCN7850 core. Only adapt generated build inputs."""
import hashlib
from pathlib import Path


SOURCES = {
    'qbt_core.c': 'c247a48f0c7aa6294ca5418abe0fe2c306b07cb5041a89e488777249ff6f895f',
    'qbt_internal.h': '165d3927eedf6d421fd87092045939f5f25254d98f24c28426abb0e7b9e5b3dc',
}


def adapt(component: Path, out: Path, header: Path):
    """Apply once to assembled HCI commands and events. No UART byte rescan."""
    original = {name: (component / 'src' / name).read_bytes() for name in SOURCES}
    for name, digest in SOURCES.items():
        if hashlib.sha256(original[name]).hexdigest() != digest:
            raise ValueError(f'review sheng discovery hooks for {name}')

    def replace(buf, token, value):
        if buf.count(token) != 1:
            raise ValueError(f'unexpected QcaBluetooth input: {token!r}')
        return buf.replace(token, value)

    state = replace(original['qbt_internal.h'].decode(), 'struct qbt {\n',
                    '#include "ShengBluetoothScan.h"\nstruct qbt {\n    struct sheng_bt_scan tablet_scan;\n')
    core = original['qbt_core.c'].decode()
    cmd = '    tx_ring_push(q, q->in_cmd, q->in_cmd_len);'
    core = replace(core, cmd, '''    if (q->in_cmd_len >= 4u && q->in_cmd[0] == 1u)
        sheng_bt_command(&q->tablet_scan, q->in_cmd + 1, q->in_cmd_len - 1u, now(q), q->wifi_coex);
''' + cmd)
    event = '        discovery_event(&q->stats.discovery, e, n);'
    core = replace(core, event, event + '''
        if (n && (e[0] == 0x01 || e[0] == 0x02 || e[0] == 0x22 || e[0] == 0x2f ||
                  e[0] == 0x0e || e[0] == 0x0f))
            sheng_bt_event(&q->tablet_scan, e, n, now(q));''')
    reset = '        q->coex_saved_len = 0;'
    core = replace(core, reset, '        sheng_bt_stop(&q->tablet_scan);\n' + reset)
    core += '''
void sheng_bt_scan_enable(struct qbt *q, bool enabled) {
    q->tablet_scan.enabled = enabled;
}
void sheng_bt_ble_snapshot(const struct qbt *q, uint32_t *words) {
    const struct sheng_bt_scan *s = &q->tablet_scan;
    _Static_assert(sizeof(s->ble)+sizeof(s->off)==(ShengBtBleWords-1)*sizeof(uint32_t), "BLE counters");
    words[0] = 1;
    memcpy(words+1, s->ble, sizeof(s->ble));
    memcpy(words+17, s->off, sizeof(s->off));
}
void sheng_bt_scan_snapshot(const struct qbt *q, uint32_t *words) {
    const struct sheng_bt_scan *s = &q->tablet_scan;
    const struct qbt_discovery_stats *d = &q->stats.discovery;
    const uint32_t result[] = {
        1, s->enabled, s->running, s->requests, s->accepted, s->complete, s->cancelled,
        s->failures, s->last_length, s->last_limit, s->last_count, s->total_count,
        s->with_results, s->first_ms, s->best_ms, s->observed, s->changed,
        s->interval, s->window, s->sent_interval, s->scan_error, d->inquiry_results,
        d->le_reports, d->le_extended_reports
    };
    _Static_assert(sizeof(result) == ShengBtScanWords * sizeof(uint32_t), "board ABI");
    memcpy(words, result, sizeof(result));
}
'''
    out.mkdir(parents=True, exist_ok=True)
    (out / 'qbt_internal.h').write_text(state)
    (out / 'ShengBluetoothScan.h').write_bytes(header.read_bytes())
    (out / 'qbt_core.c').write_text(core)
    return out / 'qbt_core.c'
