# iPadOS 27 station control

The following files are unchanged from [Kerfand/UniXNU-fuxi at 5449614](https://github.com/Kerfand/UniXNU-fuxi/tree/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/package). Each carries the BSD-2-Clause-Patent identifier.

| Source under package | Local path relative to package |
| --- | --- |
| WifiStateMachine.h | fuxi-wifi/WifiStateMachine.h |
| WifiScanPolicy.h | fuxi-wifi/WifiScanPolicy.h |
| WifiProtocol.h | WifiProtocol.h |
| tests/wifi_state_machine_host.cpp | tests/wifi_state_machine_host.cpp |
| tests/wifi_protocol_host.cpp | tests/wifi_protocol_host.cpp |

ShengWifiControl.inc connects the fuxi state transitions to the tablet's existing scan, association, disconnect, sleep and power callbacks. A short spin lock protects the transitions. Driver calls and event delivery stay outside it. The event filter follows the phone's shared notification model. Storing a listener's 33-byte registration leaves other listeners' event delivery intact. The 16-byte RSSI bounds describe the station. Received signal measurements still come from Ath12kWifi.

The [R4N adapter](../../docs/tablet-network.md#r4n-scan-completion) consumes the Ath12kWifi scan result. The tablet retains explicit channel lists, regulatory path, power-save policy, MTU checks, display sleep policy and 548-byte association event. The fuxi 32-channel fallback applies to requests without a frequency list. The tablet's existing MTU test selects the same OS versions as this adapter. Other targets use the previous scan policy.

Run `python3 scripts/check-tablet-network.py` and `python3 scripts/check-wifi-association.py` from the device repository. Host tests replay callbacks and synthetic scan records without using a radio. Cached scan timers carry their own generation. The radio ABI has no scan request ID, so the adapter waits for an aborted hardware scan to drain or time out before issuing a replacement. Late callbacks after a hardware timeout still need device testing.

For device acceptance, check initial scan, network switching, sleep and wake, then idle connectivity beyond 60 seconds. Verify a normal page load before testing store browsing, background sync and push separately.
