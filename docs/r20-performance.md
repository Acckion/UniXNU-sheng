# R20 display and GPU timing

Target sheng with the 16 GiB firmware map and the iPadOS 27.0.1 J820AP ABI.
The control is [R19](r19-monitoring.md), commit `e2e163bbc8a74283713b24c013016a81330f37eb`.
The 10 GiB window, panel geometry, 200 ms input policy, CPU and GPU bounds,
thermal controls and the dual menu are unchanged. Compare the linked
kernel and private runtime before collecting phone or tablet measurements.

## Changes

* The display interface hands the backend a four-entry table even when
  one layer is active. Use the number of active entries to qualify simple
  RGB plans and preserve the original indices. Recheck each active address.
  The cache key includes the slot layout, mode, allocation constraints,
  topology, epoch, multirect eligibility and external display reservation.
  Busy, incompatible and video queries still use normal validation.
* The display backend and Adreno have separate wait counters. After the
  display adapter confirms the frame and drops its layer lock, call the
  existing Adreno release function. Adreno checks its own waiting clients
  and revalidates the surface. The early CTL poll never wakes the producer
  in this build. The verifier checks the call in the packed kernel.
* Use [Kerfand NativeMetal e682eb81](https://github.com/Kerfand/NativeMetal/blob/e682eb81b780d8a8592c15d657942c3ba766baa1/rust/metal-plan/src/batch_builder.rs#L5168-L5207)
  on [NativeMetal 19d7e705](https://github.com/UniXNU/NativeMetal/tree/19d7e705ad716b3659908a7bc2eb7536de0b65e0)
  under BSD-2-Clause-Patent. Apply the unmodified loop patch first, then
  mix the resource ID block number into the 256-entry first-slot index.
  Clusters of IDs with the same low byte otherwise collide. Preserve full
  token equality, first use order, all access flags and the hash map fallback.
  No new shader cache ABI or phone-specific display hooks.
* Collect A740 timestamps around command buffers and independent software
  intervals. [The retirement path](https://github.com/UniXNU/Adreno740/blob/9bf9160945029173f2c64a688f8caed8d74927c5/NativeAdrenoSubmit.cpp#L262-L287)
  can report wall-clock spans when GPU stamps are absent. Do not compare
  its old buckets as hardware execution times. Keep replayed jobs and
  ambiguous ring slots out of CP averages. The 19.2 MHz CP interval covers
  GPU commands and possible stalls. It ends before final completion and
  does not isolate shader time.

## Host replay

The tests use mock registers or CPU-only loops. No command buffer is
submitted to a GPU. Supply an unmodified pinned NativeMetal checkout as
`M`, the patched private source export as `STAGED`, and the matching
framebuffer and SM8550 kit headers. The display replay needs the R19
commit in the local repository.

```sh
python3 -B tests/tablet-gpu/planner_ab.py "$M" --reference-index
python3 -B tests/tablet-gpu/planner_ab.py "$M"
python3 -B tests/tablet-gpu/dpu_ab.py "$GOP" "$SM8550"
python3 -B tests/tablet-gpu/panel_routes.py "$STAGED"
python3 -B -m unittest discover -s tests/dual
```

Check ordering and per-stage access masks first. Report host timings
separately from device FPS. The panel test uses the pinned PM4 fixture
with aligned pitch, synthetic color passes and the iOS sysmem default.
It reports route decisions, with no claim that these fixtures match
every command buffer emitted by the installed runtime.

## Capture and compare

On the paired Mac use a new, private JSONL file per session. Check the
tablet hardware, OS and counter revision, then start capture before each
gesture. Keep screen brightness and network state stable. Compare the same
two Home Screen pages and the same right pane in Settings separately.
Do not assume that the program can infer the foreground app.

```sh
python3 -B scripts/sheng/sheng_perf.py --usb "$OUT/run.jsonl" --seconds 240 --wait 120
python3 -B scripts/sheng/sheng_perf.py --input "$OUT/run.jsonl"
python3 -B scripts/sheng/sheng_perf.py --window "$OUT/window.gz" --compare-usb "$OUT/run.jsonl" --recover
```

The last command applies only to a displaced run whose header was
overwritten. It needs two consecutive exact matches to USB. R19 and
R20 use different field sets. Never merge them. A missing, clipped,
nonmonotonic or lost stage breaks adjacent reconstructed intervals.

The recent-touch run includes long frames at either edge. The steady
bracket starts at the second contact segment and ends at the last contact.
Always publish the full run as well. Report the arithmetic rate as the
number of intervals divided by elapsed seconds. Report P95, P99 and
intervals strictly above 50 ms. A histogram around 50 ms is useful when
the refresh quantization makes a few microseconds straddle a bin boundary.

Use adjacent complete two-second counter windows for GPU work. The first
and final windows of a gesture can include unrelated work. No job or
individual frame can be assigned exact responsibility from those counts.
Do not add overlapping durations. The fence measurement is already part
of validation to flip. CPU busy share comes from differences in per-core
idle time. Frequency and busy samples in the older governor group describe
a separate ten-second interval. Keep the existing temperature protections.
