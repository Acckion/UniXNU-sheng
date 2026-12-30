# R25 on the 16 GB sheng

R25 tests graphics command generation and display cadence on iPadOS 27.0.1
(24A446). Keep the passive R23P kernel, the 10 GiB physical window, voltage,
frequency and thermal controls, the sheng touch transform, 294 PPI, scale 2
and the 66-pixel panel corner radius. The five-second dual menu defaults to
iPadOS. It retains the stock Android kernel. The data volume must use the
dedicated darwin partition.

## Graphics

Apply [NativeMetal 1a15702](https://github.com/UniXNU/NativeMetal/commit/1a15702d6b413f4e0077d2705b7677f50d9094db)
after the R24 patches. This backport handles overlapping primitives within
a framebuffer-fetch draw on A740. Keep the original license with the GPU
source. See the patch order and checksums in the runtime builder.

The sheng compositor can omit repeated viewport setup for eligible linear
FP16 framebuffer-fetch passes and keep unchanged viewport state when only
a valid scissor changes. The new scissor and synchronization packets remain
in the stream. State stays local to the current pass. The default enables
the extra elision only for the A740 compositor after at least 1,024 submissions
and 120 seconds of uptime since the first logger checkpoint. A snapshot with
`on=1` marks the start of a measurement interval. Exclude mixed intervals.
Setting `NATIVE_METAL_DISABLE_SHENG_COMPOSE=1` in a test process opts out.

The separate tile trial stays off. Five draws in one host case replaced
five color cleans with two at the cost of increasing idle waits from six
to 23. A different five-draw scissor case reduced the command stream from
1,114 to 976 words with both synchronization counts preserved. Neither
observation measures GPU execution time.

## Display profiles

| Build | Packer option | Frame requests | Additional observation |
| --- | --- | --- | --- |
| R25 | default | variable | compositor counters |
| R25F | `--fixed-refresh` | fixed 120 | same graphics bundle as R25 |
| R25U | `--ui-review=observe` | variable | scene sizes and backdrop counters |
| R25B | `--ui-review=render` | variable | request the render path for backdrop capture |
| R25G | `--ui-review=mount --mount-tree PATH` | variable | portrait display coordinates with the R25U runtime |
| R25T | `--ui-review=textures --mount-tree PATH` | variable | R25G with numeric texture observations |

The last four profiles need the runtime built with `SHENG_R25_UI=1`.
R25T also requires `SHENG_R25_TEXTURES=1`.
Only R25B requests the alternative CA option. Its diagnostic flag reports
whether the option was confirmed. Check active texture reads before using it.
These profiles record no images, window text or user input content.

All six profiles publish the J820AP built-in display capability
`/arm-io/disp0/supports-apt` as one little-endian 32-bit word set to 1.
The ordinary display driver still owns scanout. The variable profiles
allow the client to choose a longer frame interval. There is no change
to the physical clock, DSI sequences or panel mode table. A visible
Limit Frame Rate switch, the OS maximum, measured display latches and
a physical panel refresh transition are separate observations.

## Validation

Run the dual tests and the GPU policy checker in the board checkout.
The standalone A740 comparison lives in `tests/tablet-gpu/compose.py`.
For the host observer use `scripts/sheng/sheng_ui_session.py` with a new private
folder. Set `--probe-only` for scalar checks. Unavailable or deprecated
services leave unknown fields. The numeric relay filters by process,
stream name, schema and valid ranges.

Use `scripts/sheng/sheng_cadence.py` on a single uninterrupted touch run.
The contact interval excludes the inertial tail. The recent-touch interval
retains it. Match orientation, app state and background load. Use
`scripts/sheng/sheng_state_windows.py --compose` for an aligned range of
submission counters from one compositor instance. The clocks are distinct.

On the host, 843 cases agreed across optimized and sanitizer runs.
The inactive candidate matched the reference in all 843. Of the active
comparisons, 813 preserved the normalized reference and 30 had the
upstream ordering correction. The first R25U boot ended unexpectedly
after the last USB record at logger second 155. There was no recorded
panic or GPU fault before the interruption. The next installed boot
overwrote that interval. Keep this build experimental.

The second R25U boot reached the desktop. With USB at the bottom the
foreground measured 1016 by 1524 points and the orientation value was 3.
A 1524 by 1016 window previously reported 1. Its fixed reference stayed
wide. The operator confirmed the grid, notification and portrait blur
issues. During the portrait Today view, submissions 4352 through 4864
added 2,203 rotated fragment bindings and zero additional recognized
compute captures. Recheck the physical mount and fragment sources before
changing backdrop computation or the panel timing.

## Display orientation on R25G

Use the decoded stock 24A446 J820AP tree as the mount input. Only the
two checked display resource names are read. The panel described by
`/product/display0` has a native rotation of 90 degrees, scale 2 and four
33-point corner radii. The chosen boot rotation is 270 degrees. Together
these keep the hardware startup transform at zero. The system reported
boot rotation 270, display rotation 0 and scale 2 on USB. The direct
display0 query returned no scalar fields. The packaged tree was checked
separately. Leave the GOP, touch transform and panel timing unchanged.

All seven captured Home samples reported native bounds of 2032 by 3048
pixels, a fixed reference of 1016 by 1524 points and a 1524 by 1016
landscape window with orientation 4. The operator confirmed the visible
layout correction. A later portrait check still showed a landscape
backdrop. See [R25T observations](r25-portrait.md).
The active interval from submission 1792 to 6144 skipped 1394 viewport
and 3351 scissor setups. This measures command bytes only.

## Cadence on the second R25U boot

| Scene | Slots | Seconds | Latches per second | P99 ms | Gaps near 8.33 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| Home | 307–315 | 16.450 | 66.38 | 58.381 | 417 of 1092 |
| Settings | 395–400 | 11.509 | 44.23 | 33.401 | 1 of 509 |
| Home with Limit Frame Rate selected | 432–439 | 13.425 | 68.97 | 58.334 | 414 of 926 |

These are the recent-touch intervals. The operator restored the original
setting. No 60 fps cap is evident at this measurement point. The UI reports
a maximum of 120 Hz. Neither a sustained 120 fps nor variable panel timing
has been demonstrated. R25G lacks a comparable paging run.

## R25G stability hold

The operator reported a freeze while trying to edit the lock screen and
manually restarted to Fastboot. The installed RF01B boot had already
replaced the log header and six slots. Its boot image remained intact.
Only a single boot of R25G was requested. The exact test image SHA-256 is
`ae4ad1651c526c33c09cc09333750c07a2ef6c19f9fbd622ba26ac83ab780200`.

Run `python3 scripts/sheng/sheng_ui_tail.py R25G USB.jsonl WINDOW.gz` on saved
files. The reader requires two consecutive exact USB matches and a
continuous event timeline. It only reports numeric observations. Here
235 overlapping records matched. Slots 238 and 241 fill the two USB gaps.
The combined 239 samples span 480.126 seconds and end at logger second 488.
The state of the old commit header and events beyond that point are unknown.

From second 484 to 488 all eight CPUs were at least 99.99 percent busy.
The Mercury poster extension's GPU open count rose from 1 to 5 with
zero refusals. Live GPU page tables rose from 13 to 22 and system graphics
buffers from 283 to 558 MiB. Imported buffers can overlap these allocations.
Free pages dropped to 40.7 MiB while estimated available memory was still
4539.9 MiB. Recorded VM pressure and free-page waiter counts were zero.
This is evidence of an allocation burst. It does not prove exhaustion.

During these two intervals 188 GPU jobs completed and the display latched
72 more frames. The last inner wait timeout referenced fence 8668. A later
completion recorded fence 8704. UFS timeouts stayed at five. There was no
recorded panic, GPU hang, GPU fault or watchdog failure. Preserve the mount
change for further testing. Compare idle lock, editor entry and exit with
the same wallpaper before altering allocation or thermal policy.
