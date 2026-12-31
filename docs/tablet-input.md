# Tablet input and backlight on iPadOS 27

This board profile targets sheng and iPadOS 27.0.1 build 24A446. The K2
measurements came from an earlier kernel. The current revision still needs
hardware checks with the new HID and display services.

## Target selection

The K2 timing option and the paired polling path require an iOS kernel
target with an iPhone OS deployment version in the range 27.0 through
27.x. The board build selects this at compile time. A missing version
macro disables both changes. iPadOS 17 and 26 retain the original key
edges even if someone adds `sheng-tap-ms=175` to the command line.
macOS retains its 420 ms hold. The original interrupt attachment and
BL_EN defaults remain in effect on all three earlier paths. The bounded
touch snapshot is shared across targets and preserves the existing
coordinates for all in-range reports. The USB source is unchanged.

## R9 power activity

After a reliable short power press on a blank display, issue at most one
root-domain user activity request on release. Both edges must have the same
sink and a blank, awake display with an open lid. Do not synthesize an extra
press, override sleep, unblank the panel or bypass the first frame wait.
The observed R9I trace has 38 consecutive events with no overflow. One
activity request was followed by a content validation after 738 ms, another
blank 28 ms later and content 5186 ms after that. This sequence does not
prove that the first frame reached the panel.

## R8 power reports

On this target the combined touch and Consumer Control device already
registers a button sink. A second power-key device could later replace
that sink. Keep the combined owner throughout startup, including after
the digitizer guard starts. Retain the K2 hold and the B1 brightness
restore. Earlier deployment targets keep their original owner selection.

The optional boot log includes up to 16 relative millisecond and event
pairs per snapshot. Reconstruct their positions from the total count
and the number of pairs, removing overlap between adjacent samples.
A nonzero lost count or a gap between samples prevents a complete trace.

| Event | Observation |
| --- | --- |
| 1 | Primary device started on the combined path |
| 2, 3 | Physical power press, release |
| 4, 5 | State delivered to the button sink with power set, cleared |
| 6, 7 | HID submission succeeded, failed |
| 8, 9 | First blank, first content validation after a state change |
| 10 | R9 requested root-domain user activity after an eligible tap |

Other Consumer Control activity can produce 5 and 6. Count physical
power taps with 2 and 3 only. A successful submission does not prove the
system acted on it. Validation does not confirm panel light. Compare
the display, backlight and key records with the physical observation.

## Runtime behavior

* Keep `buttons=1 offline-hid-input=1 offline-hid-home=1`.
  The Consumer Control service receives the power and volume keys.
  `sheng-tap-ms=175` enables K2 timing for an isolated power tap. The
  button worker sends the down edge immediately and holds the release
  until 175 ms from the press. A second press or volume edge first
  flushes a pending release. Longer presses retain their physical
  duration. An unreadable PMIC state or a consumed wake press disables
  the hold for that press. Omitting the argument restores raw timing.
* Keep `touch=4 touch-hid=1` and the default iPadOS digitizer routing.
  The tracker and HID publisher use the same bounded 12-slot panel
  snapshot. The selected HID descriptor reports up to ten fingers.
  The existing adapter sends lifts before new contacts and retains
  its last accepted contact set when submission fails.
* With `backlight=1`, both KTZ8866 engines must initialize. A shared
  timer polls active transfers and sleeps at idle. The first engine
  to finish reading waits for its peer. A transfer failure restarts
  the byte pair after 8 ms and then 16 ms. Further failures park the
  affected channel until another request or power transition.
  `native_backlight_pair` exposes both confirmed levels, the retry
  count and the number of exhausted attempts. A level of -1 means
  unknown or in flight. Matching completed levels update the shared
  confirmed value. The iPadOS default leaves BL_EN untouched as in K2.
  `backlight-bl-en=1` opts into the board's additional gating.
* Display state, lid, power and wake generation checks remain in
  force. A key press alone does not restore brightness. The B1
  user-space brightness adapter is a separate payload dependency.
* Keep `usb=1` for ordinary QcomDwc3 publication. The existing board
  entry and system USB stack handle normal attachment and pairing.

## Manual brightness

On 24A446, iPadOS chooses brightness and owns the slider. The ambient
light service only reports samples. If iPadOS does not consume them,
the driver leaves manual brightness alone.

* [BacklightMode.m](../scripts/sheng/brightness/BacklightMode.m) adapts
  two calls in `backboardd`. It selects the physical CoreBrightness
  controller when the virtual controller would discard requests. After
  a matching fade to zero it forwards a full wake restore through
  `DisplayBrightnessFactor` with the original value. It never chooses
  a light level or sends a hardware command.
* [ShengBacklight](../package/AppleARMBacklight.cpp) converts the system
  `brightness-nits` request into a panel level. It owns the two KTZ8866
  writes, their readback, retries and display power checks.
* [b1.py](../scripts/sheng/brightness/b1.py) builds
  `/usr/lib/ShengBacklight.dylib` from source. The 24A446 board stages
  the library and its matching display service in `sheng-backlight` on
  the first verified OS mount. Building the GPU plugin is independent.

The [kernel display overlay](../patches/xnu/sheng-display-only.patch)
expects the dedicated library and service together. The 24A446 runtime
stages them alongside the AppleAuthStore and AppSync runtime. There is no
fallback to the old library name. Rebuild the kernel and runtime together. For an existing checkout,
[import the previous display service once](r1-build.md#prepare-the-display-input).
Keep the [historical license notice](../scripts/sheng/brightness/LICENSE)
with the Objective-C source. The other components mentioned in that
notice are absent from the display package.

## Host checks

Run these from the device checkout after initializing its input drivers.

```sh
python3 -B scripts/checks/check-tablet-input.py
python3 -B scripts/host/check-lid-clamshell-host.py
python3 -B scripts/host/check-display-standby-host.py
python3 -B scripts/host/check-backlight-curve-host.py
python3 -B tests/brightness/test_restore.py
python3 -B tests/brightness/test_packaging.py
python3 -B scripts/host/check-touch-wake-host.py
python3 -B scripts/host/check-touch-lid-host.py
python3 -B scripts/host/check-touch-diag-export-host.py
```

Run `python3 -B scripts/host/check-touch-host.py` from the assembled tree
with QcomGeniSpi, ShengNovatekTouch, the board kit and the Novatek
firmware available.

The tablet test compiles the production worker and adapters with host
stubs under AddressSanitizer and UndefinedBehaviorSanitizer. It replays
23 relative tap timings and 25,000 randomized traces in each timing
mode. The paired backlight tests cover mismatched startup levels,
rapid slider changes, partial writes, retry exhaustion, same-level
recovery, lid and display gating, BL_EN faults and read timeouts.
The HID test exercises publisher and report construction. Its explicit
retry checks report state only. The USB test checks publication decisions.
The runner also compiles the worker and backlight with simulated iPadOS
17 and 26, the 28 boundary, missing version information and macOS 27.
These cases verify that the original timing and IRQ path remain active.

## Hardware acceptance

Verify quick isolated taps, a normal long press, individual volume keys
and combined key presses. Confirm both backlight levels converge before
and after wake. Check that changing brightness still works after unlock.
Verify touch lift, rapid retaps and four-finger gestures in an app and on
the home screen. Check USB enumeration, ordinary pairing and reconnect.
Record any failures separately from host results.
