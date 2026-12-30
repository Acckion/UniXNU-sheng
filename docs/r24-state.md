# R24 compositor register reuse

R24 is a host-verified sheng candidate for iPadOS 27.0.1 (24A446). The measured
control is [R23P](r23-device.md), board commit `17af874`. R23F remains a
separate small-tile experiment. This version keeps the passive kernel,
10 GiB physical window, dedicated darwin partition, display geometry and
Android entry. It leaves the thermal policy, graphics quality, clock votes,
rendering mode and shader cache unchanged. Boot, touch, wake and hardware
performance still need device checks for this build.

## Scope

The two R23P Settings windows cover 768 compositor submissions with 34,834
SYSMEM passes. All used one 1x FP16 color target. The compositor skipped
22,406 default viewports. The 13,198 targets over 1,048,576 pixels account for
at least 97.91 percent of summed target area. The bound subtracts the largest
possible area in each smaller bin. Neither target area nor pass counts
determine actual pixels shaded, transferred bytes or elapsed GPU time.

The export starts at [NativeMetal 19d7e705](https://github.com/UniXNU/NativeMetal/tree/19d7e705ad716b3659908a7bc2eb7536de0b65e0).
The control already has the indexed resource lookup and borrowed submission
path reviewed against [the Xiaomi 13 changes](https://github.com/Kerfand/NativeMetal/commit/a3d20eb3854ffef10781f8d8aceaeaf10409d4f4).
[The upstream ordering changes](https://github.com/UniXNU/LLM-Docs/commit/c9434ef0384194f715f0d182c27e2373a5b73b50)
need separate validation for resource barriers and overlapping framebuffer
fetch. R24 retains the measured control's ordering.

The [compositor patch](../patches/tablet-gpu/runtime/a740-compositor.patch)
includes the [viewport work](r23-viewport.md) and state replay. The exporter
checks the patch digest and the full expanded source tree. Replay follows these rules.

- Enable reuse only after compositor identification and only for A740 SYSMEM
  passes with one valid color target, a single sample, no extra layers and no
  depth or stencil attachment. All other callers retain the original encoder.
- Derive the immutable 39-word image using the existing register encoder on
  a private CPU writer. Check the packet headers, length and 27-word prefix.
  Reuse no GPU addresses, surfaces, prior frame contents or viewport values.
- Copy 39 words together only when the existing proof allows viewport elision.
  Otherwise emit 27 words, the normal dimensions and scissor state, then 12
  words. Keep the packet order and existing command writer bookkeeping.
- Check both command buffers' budget before writing. A miss takes the original
  path, including its partial output on errors. Setting
  `NATIVE_METAL_DISABLE_SHENG_STATE=1` before process start disables reuse.
  It keeps the new counters. No system setting is needed for normal use.

## Offline validation

Use complete exports from the control and this branch. The host harness uses
Python 3.11 or later and Clang with the requested sanitizers.

```sh
python3 -B -m unittest discover -s tests/dual
python3 -B tests/tablet-gpu/state_replay.py "$R23P_NATIVE_METAL" "$R24_NATIVE_METAL" --mode address,undefined
python3 -B tests/tablet-gpu/state_replay.py "$R23P_NATIVE_METAL" "$R24_NATIVE_METAL" --mode thread
python3 -B tests/tablet-gpu/state_replay.py "$R23P_NATIVE_METAL" "$R24_NATIVE_METAL" --mode opt
```

Both driver test suites passed. A cold call plus 6,957 batches emitted
28,347,092 identical bytes across the control, candidate and opt-out runs.
This includes command and secondary buffers, patches, segments, relocations,
buffer references and fences. The candidate replayed 3,738 passes, including
2,382 with a separate viewport. Writer checks cover 5,952 pairs, including
1,776 insufficient budgets, and 1,024 concurrent calls across eight workers.
Address, undefined behavior and thread sanitizers passed on the Mac.

Each timing round uses 24 balanced triples, with 64 warm and 400 timed
borrowed submissions per process. A synthetic 45-pass batch contains
29 elided and 16 ordinary viewports. Two host runs measured about 12 percent
less encoding time for a 256 by 256 load and 10 percent less for a 3048 by
2032 clear. Both runs measure CPU-side command generation on a Mac.
The driver still emits the same GPU work.

## Device evidence to collect

1. Match the accepted image receipt to the `dual-r24` package and record a
   fresh single-process Metal stream. Profile 0 is common to R23P, R23F and
   R24. A kernel profile alone cannot identify the loaded plugin.
2. Check startup, input, wallpaper, brightness after wake and USB recovery.
   Keep orientation, window size, transparency, brightness and thermal
   conditions comparable. After idle, open Settings, scroll the General list,
   leave to Home, return and repeat. Capture Home paging separately.
3. Use `sheng_scene_phases.py` on complete latch runs. Report contact and
   inertia, long intervals, submissions per latch, GPU timings, clock votes,
   temperature and memory pressure. Require comparable submit counts.
4. Use the Metal counters only within consecutive complete submission
   windows in one process. Example offline commands follow.

```sh
python3 -B scripts/sheng/sheng_state_windows.py "$R24_COUNTERS" "$FIRST_N" "$LAST_N"
python3 -B scripts/sheng/sheng_state_windows.py "$CONTROL_COUNTERS" 1024 1536 --baseline
```

The reader joins size, render target, state, encoding and general pass
snapshots by submission number. It rejects missing observations, resets,
lost batches and impossible deltas. The initial general counter can include
work before the first observer snapshot. The reader compares deltas.
The encoding clock includes CPU preemption and covers batches containing
instrumented SYSMEM passes. The 250 microsecond, 1 ms and 3 ms buckets are
nested. Reused words count host work reused. They do not reduce submitted
bytes. The large FP16 fields are overlapping subsets, except for clear and
load actions. Never use log arrival times as per-frame timestamps.

Roll back to the retained R23P image on any corruption, flicker, input
regression, crash or sustained regression in matched frame tails. Recheck
the active plugin after each switch because a single boot can update the
runtime files on the separate iPadOS volume.
