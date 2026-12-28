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

## Host checks

Run these from the device checkout after initializing its input drivers.

```sh
python3 -B scripts/check-tablet-input.py
python3 -B scripts/check-lid-clamshell-host.py
python3 -B scripts/check-display-standby-host.py
python3 -B scripts/check-backlight-curve-host.py
python3 -B scripts/check-touch-wake-host.py
python3 -B scripts/check-touch-lid-host.py
python3 -B scripts/check-touch-diag-export-host.py
```

Run `python3 -B scripts/check-touch-host.py` from the assembled tree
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
