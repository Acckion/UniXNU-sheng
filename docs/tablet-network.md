# Station MTU on sheng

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

## Link quality

The tablet station publishes XNU's Link Quality Metric on en0 from the
join state, link state and station RSSI. A down link or radio reports OFF,
an absent sample reports UNKNOWN, and associated RSSI values map to the
POSIX LQM buckets (20/50/100). The value is refreshed from station
callbacks and the traffic thread so a delayed ifnet attachment recovers.
On 24A446 the network stack reports `LQM: good` and Photos iCloud sync
proceeds instead of pausing for poor network quality.

## Verification

Run these checks from the device repository.

```sh
python3 -B scripts/checks/check-tablet-network.py
python3 -B scripts/host/check-wifi-link-host.py
python3 -B scripts/host/check-wifi-scan-host.py
python3 -B scripts/host/check-wifi-scan-result-host.py
python3 -B scripts/host/check-wifi-scan-policy-host.py
python3 -B scripts/host/check-sheng-sleep-host.py
```

The tablet runner exercises the production MTU branch under address and
undefined behavior sanitizers. The IPv4 and IPv6 cases traverse the same
callback in opposite order. A host model supplies interface and radio
events for ordinary sleep, opt-in radio-off and M3, delayed teardown and
a new connection. It also checks errors, LQM transitions and unrelated
interfaces.

A connected hotspot does not establish that a DHCP lease, route or DNS
resolver is available. On the tablet, check those separately, compare
the requested and effective station MTU, then verify both small and large
transfers before and after wake. A network that never requests another
MTU will retain 1500. An MTU fault has not been established as the cause
of the reported intermittent loss of internet access.

## Xiaomi 13 station and optional peer path

The [source map](../package/fuxi-wifi/README.md) lists the imported station state machine, policy and protocol. [ShengWifiControl.inc](../package/ShengWifiControl.inc) connects them to the existing tablet callbacks and retains the tablet's association report and MTU. Station event registration stays independent for multiple listeners. The WCN RSC vote takes only TCS 0 and preserves the DSP bit and other owners. The unhandled shared TCS 2 interrupt is masked. Four 65,536-input cases exercise this rule.

The iPadOS target now compiles [WifiAwdl.cpp](../package/WifiAwdl.cpp) and [ShengWifiAwdl.inc](../package/ShengWifiAwdl.inc). The first interface publishes before the optional peer path. The previous iOS object had only return instructions. The new object and station glue link to the existing network and Bluetooth services. Registration failure does not advertise a working interface. Control remains subject to operating system privileges and sandbox checks.

R1 used a single `awdl=0` setting. R14 and R15 use a single `awdl=1` setting.
The current verifier checks the board and packaged values. Host tests exercise
synthetic peer events, receive and transmit, coexistence, sleep, registration
and failed attachment. The 42 phone assertions also pass.

### R15 discovery results

With the receiving device set to Everyone for 10 Minutes in each direction,
neither side saw a recipient. The tablet registered awdl0 and ran sharingd,
wifid, wifip2pd and bluetoothd. The Bluetooth controller reported five
advertising starts, five stops and 47 scan starts with no command failures.
The 1,706 additional extended scan reports include repeats and do not
identify the other device.

The driver never recorded a link start. The client counters measure successful
opens and one specific privilege check. Unsupported request types, an unready
interface, early errors and requests stopped before the driver can all leave
these counters at zero. The BSD control path has a separate entry point.
Disconnected samples do not read the radio frame counters. To narrow the
failure, distinguish requests at each entry point and their first returned
status while keeping the existing access checks and receiver policy.

Run `scripts/checks/check-wcn-power.py`, `scripts/checks/check-tablet-network.py`, `scripts/checks/check-wifi-association.py`, `scripts/host/check-wifi-awdl-host.py` and `scripts/checks/check-tablet-awdl.py` with Python. [verify-awdl-transport.py](../scripts/lab/verify-awdl-transport.py) checks the generated AArch64 symbols and effective payload setting. Keep the original station, radio firmware and Bluetooth clocks together.
