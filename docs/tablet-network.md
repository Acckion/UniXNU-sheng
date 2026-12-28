# Wi-Fi on sheng

## R3N scan completion

This branch pairs the sheng adapter with [Ath12kWifi 73de387](https://github.com/UniXNU/Ath12kWifi/commit/73de387dd94181a11ce4146f1ae5b6904b4e7580).
The [driver ABI](https://github.com/UniXNU/Ath12kWifi/blob/73de387dd94181a11ce4146f1ae5b6904b4e7580/include/nw_abi.h#L72-L84)
now passes an outcome to the scan callback. Update the device repository and
its submodule together. The original transport on R3D and the pinned Xiaomi 13
reference at aa9a1b0 only supply a completion. Source remains in the upstream
repository through the gitlink. The station headers retain their
[original license and provenance](../package/fuxi-wifi/README.md).

| Input | iPadOS 27 behavior |
| --- | --- |
| Request accepted | Copy the bounded frequency list while the caller owns it. Keep the previous successful scan history until completion. |
| `scan_done(1)` | Release the live wait once and record its successful scan time and applicable channel history. The result list may be empty. |
| `scan_done(0)` | Failure, cancellation and transport timeout share this value. Release the wait once. Leave the last valid history unchanged. |
| Optional cache notification | The driver already published the snapshot. Leave this callback unset to avoid reporting a second completion. |
| Power off or explicit cancellation | Drain the outstanding hardware callback across power-on. Fresh eligible cache requests may proceed. Otherwise return busy until the acknowledgement arrives or the 22 s guard expires. |
| Missing completion | The station watchdog releases its waiter at 22 s without extending the previous success window. |

The interface carries no hardware request ID. A callback that arrives after
the guard expired and another hardware scan began can still be ambiguous.
The upper layer retains its own scan and power generations for cached timers.
The adapter issues no autonomous retries. Each retry below came from the
test client. Other OS profiles keep their previous policy.

The comparison used fresh synthetic BSS entries and injected a failed
completion. In two OS profiles the next passive disconnected request,
connected same-channel request and power-save request reached the radio
model 0 of 6 times on R3D and 6 of 6 times on R3N. The
[replay](../tests/tablet-network/replay.inc) also checks successful
cooldowns, maximum power save, synchronous callbacks, cache clear, lost
acknowledgement and 32 rapid power cycles per profile. Run
`python3 -B scripts/check-tablet-network.py`. The upstream tests in
`drivers/Ath12kWifi/tools` use a simulated radio and the Linux network
stack. Run `test-mainline-runtime.py` and `test-cfg80211-control.py`
with the pinned inputs and an existing `out` directory.

Compare R3N against [R3D](https://github.com/Acckion/UniXNU-sheng/tree/c9bc38aa180d6aef774fe762b943d871d6bc9ac3)
only after confirming a stable boot on the same tablet. Check list refresh,
joining, network change, ordinary sleep, wake and reconnection one at a time.
Confirm IP addressing, DNS and a page load separately. Neither a failure on
the tablet nor its cause can be established from this replay.

## Station MTU on sheng

The iPadOS 27 sheng station starts with an MTU of 1500. On 24A446,
the original board callback acknowledged SIOCSIFMTU without changing
the interface. The port restores the previous sheng MTU handling on
the station that this driver owns. The tablet accepts values from
1280 through 1500 inclusive, so the interface can carry IPv6 and IPv4.
It returns EINVAL for malformed requests or invalid values and ENXIO
for an unregistered or different interface. Errors from ifnet_set_mtu
propagate to the caller.

The change applies only to iOS 27.x on the direct station path.
The older iPadOS profiles and macOS retain their existing handlers.
There is no additional boot argument. Removing the SIOCSIFMTU branch
and returning its case to the original group restores the old behavior.

## Network recovery

In the 24A446 build tree, bsd/net/if.c handles SIOCSIFMTU and performs
the existing privilege check. After a successful interface callback
it posts KEV_DL_SIFMTU. If the value changed, it updates route MTUs,
IPv6 neighbor discovery and the transmit queue. The driver only
applies the requested value. It leaves addressing, DNS and link
notifications to their existing owners.

The [fuxi station implementation](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/package/WifiNet.cpp#L1518)
also acknowledges the MTU command without applying it. Both boards
post BSD link and Apple80211 events. The phone coordinates its own
power state machine with its display. This change keeps sheng's
existing wake policy and the station's teardown and rejoin handling.

## Verification

Run these checks from the device repository.

```sh
python3 -B scripts/check-tablet-network.py
python3 -B scripts/check-wifi-link-host.py
python3 -B scripts/check-wifi-scan-host.py
python3 -B scripts/check-wifi-scan-result-host.py
python3 -B scripts/check-wifi-scan-policy-host.py
python3 -B scripts/check-sheng-sleep-host.py
```

The tablet runner exercises the production MTU branch under address and
undefined behavior sanitizers. The IPv4 and IPv6 cases traverse the same
callback in opposite order. A host model supplies interface and radio
events for ordinary sleep, opt-in radio-off and M3, delayed teardown and
a new connection. It also checks errors and unrelated interfaces.

A connected hotspot does not establish that a DHCP lease, route or DNS
resolver is available. On the tablet, check those separately, compare
the requested and effective station MTU, then verify both small and large
transfers before and after wake. A network that never requests another
MTU will retain 1500. An MTU fault has not been established as the cause
of the reported intermittent loss of internet access.

## Xiaomi 13 station and optional peer path

The [source map](../package/fuxi-wifi/README.md) lists the imported station state machine, policy and protocol. [ShengWifiControl.inc](../package/ShengWifiControl.inc) connects them to the existing tablet callbacks and retains the tablet's association report and MTU. Station event registration stays independent for multiple listeners. The WCN RSC vote takes only TCS 0 and preserves the DSP bit and other owners. The unhandled shared TCS 2 interrupt is masked. Four 65,536-input cases exercise this rule.

The iPadOS target now compiles [WifiAwdl.cpp](../package/WifiAwdl.cpp) and [ShengWifiAwdl.inc](../package/ShengWifiAwdl.inc). The first interface publishes before the optional peer path. The previous iOS object had only return instructions. The new object and station glue link to the existing network and Bluetooth services. Registration failure does not advertise a working interface. Control remains subject to operating system privileges and sandbox checks.

R1 sets `awdl=0` once. It does not advertise an active peer interface. A separate development profile would replace that argument and need its own acceptance checks. The production verifier rejects a second value and requires zero. Tests exercise synthetic peer events, receive and transmit, coexistence, registration and release, sleep and failed attachment. The 42 phone assertions also pass. This does not establish system discovery, AirDrop transfer, Continuity or background reliability.

Run `scripts/check-wcn-power.py`, `scripts/check-tablet-network.py`, `scripts/check-wifi-association.py`, `scripts/check-wifi-awdl-host.py` and `scripts/check-tablet-awdl.py` with Python. [verify-awdl-transport.py](../scripts/verify-awdl-transport.py) checks the generated AArch64 symbols and effective payload setting. Keep the original station, radio firmware and Bluetooth clocks together.
