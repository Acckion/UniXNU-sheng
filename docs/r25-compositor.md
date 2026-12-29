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

The last two profiles need the runtime built with `SHENG_R25_UI=1`.
Only R25B requests the alternative CA option. Its diagnostic flag reports
whether the option was confirmed. Check active texture reads before using it.
Neither profile records images, window text or user input content.

All four profiles publish the J820AP built-in display capability
`/arm-io/disp0/supports-apt` as one little-endian 32-bit word set to 1.
The ordinary display driver still owns scanout. The variable profiles
allow the client to choose a longer frame interval. There is no change
to the physical clock, DSI sequences or panel mode table. A visible
Limit Frame Rate switch, the OS maximum, measured display latches and
a physical panel refresh transition are separate observations.

## Validation

Run the dual tests and the GPU policy checker in the board checkout.
The standalone A740 comparison lives in `tests/tablet-gpu/compose.py`.
For the host observer use `scripts/sheng_ui_session.py` with a new private
folder. Set `--probe-only` for scalar checks. Unavailable or deprecated
services leave unknown fields. The numeric relay filters by process,
stream name, schema and valid ranges.

Use `scripts/sheng_cadence.py` on a single uninterrupted touch run.
The contact interval excludes the inertial tail. The recent-touch interval
retains it. Match orientation, app state and background load. Use
`scripts/sheng_state_windows.py --compose` for an aligned range of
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
