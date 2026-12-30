# R19 graphics and performance monitoring

R19 is a host-built candidate for the 16 GiB sheng dual-boot layout and J820AP 24A446. The R18A 10 GiB window, 16 KiB CPU pages, 4 KiB GPU mappings, R16 panel, governor ceilings, thermal policy and 200 ms input boost remain in place. The memory table outside the window is for handoff only. The two images contain the same menu and have different lengths because only the B-slot image includes zero padding. Neither has device results.

## What changed

| Path | Scope | Test on hardware |
| --- | --- | --- |
| [DPU scanout query](../package/ShengDpu9Backend.cpp) | Match internal slot publications at 0–3 and 8–11. The old query stopped before 8. No new allocation rights for DP slots 4–7 or writeback. | Compare upper-slot publications, hits, copy fallbacks and missing frames. |
| Layer plan | A single entry caches the validated assignment for up to two RGB layers. Recheck each active address and the layout, topology, DP reservation, multirect eligibility and lifecycle epoch. Video and contention take the full path. Leave fence order and flushes intact. | Check plan hits, misses, bypasses, multi-layer frames, wake, rotation and repeated content changes. |
| UBWC | Avoid duplicate pipe programming on the full setup path. Keep format and fallback checks. | Watch compressed flips, error counters and local flicker. |
| [Adreno owned buffers](../patches/tablet-gpu/driver/a740-owned-spans.patch) | Bound physical descriptors by CPU page count. Validate every 4 KiB. Use a single owner for a full-length range and separate clipped spans for tails. | Track live and peak MiB, refusal counts and table bytes avoided. |
| [NativeMetal V2](../patches/tablet-gpu/runtime/a740-retire-scratch.patch) | Five temporary columns in each of two resource-retirement paths use per-call storage for up to 64 items. Larger batches keep vector storage. Resource generation, reuse eligibility, fence completion and the texture pool limit stay unchanged. | Verify the signed plug-in loads. Compare long frames with matched temperature and gestures. |

For a 4 MiB aligned buffer, the physical descriptor capacity falls from 48 KiB to 6 KiB. This is metadata only. The avoided-byte counter is cumulative and cannot be added to free RAM. Avoiding five temporary allocations in a small retirement batch leaves other Metal allocations in place.

## Host verification

Follow [the local recipe](r1-build.md). Use Adreno740 9bf9160 and NativeMetal 19d7e705. The scripts apply the tablet changes in isolated build copies. Keep the original signed inputs and all output images private.

* Both independent prelinks agree. The 57-entry closure has zero missing references and six existing stubs. Mapping completeness does not qualify the system for boot.
* Decode both menu entries and compare the eight EFI files against the build inputs. Compare R19 with the qualified R18A image and the earlier controls. Require the same Android kernel, Data seed, root policy, board properties except the random seed, and the same kernel arguments except epoch and build tag.
* Only the NativeAdrenoMetal executable, gpu-build.json and CodeResources differ in the 68-file runtime. All 384 shader entries remain in the cache. Verify 8 executables, 3 original Apple modules, 9 owner entries and 612 wallpaper references.
* Host fixtures cover descriptor ownership and failures, retained and invalidated layer plans, scratch allocation boundaries, ring wrap, bad timestamps, the exact registry writer under a mock clock, and both 360-latch serialization and later recovery. The CPU mock cannot exercise physical display hardware.

## Measurements

The existing log worker publishes `ShengPerfV2` and writes `[perf2]` to the v5 ring. The USB capture format holds numeric samples only. The 10 KiB row carries up to 360 latched frames and uses at most the latest 4,096 ring events. The reader accepts V1 or V2 per session. It rejects mixed boot clocks, clipped rows, inconsistent duplicates and malformed values. A clipped stage duration is explicitly counted and excluded from timing statistics.

Each latch has its contact phase and up to three durations in microseconds. Match event 5 with event 4 on the same slot, then optional events 3 and 2 and event 1 on the same tag within 64 events of the current sample. Never join a lifetime across a gap. Fence wait is already part of validation-to-flip. The remaining stage measures flip-to-latch. A missing match is 65535 and a saturated time is 65534. Validation can overlap the previous latch. A gap before validation includes application and compositor activity and cannot by itself identify a GPU bottleneck.

`pressure` includes available pages, memory level, pressure, two free-page waiter counters and cleaned pages. `usb_link` reports a controller override and transition counters. It cannot prove a physical unplug. `input_without_latch` flags a clean interval with more HID reports and no new latch. A stationary touch can do this too. Inspect the validation count, GPU job delta, IRQ progress and memory state in the same interval. `planes`, `work` and `buffers` describe graphics changes. Their fields are sampled separately.

## Offline analysis

Use the [capture instructions](r18-monitoring.md#capture-and-replay) with a new file. Analyze previously saved data without attaching hardware.

```sh
python3 -B scripts/sheng/sheng_perf.py --input "$OUT/take.jsonl"
python3 -B scripts/sheng/sheng_perf.py --window "$OUT/window.gz" --compare-usb "$OUT/take.jsonl"
```

If a subsequent R17, R18 or R19 boot has replaced the header, keep the original 32 MiB dump private. The default command reads current committed samples only. For a displaced **R19** recording use the explicit offline recovery mode.

```sh
python3 -B scripts/sheng/sheng_perf.py --window "$OUT/window.gz" --compare-usb "$OUT/take.jsonl" --recover-r19
```

Recovery needs two consecutive, exactly matching USB samples. It validates slot positions, sequence, clocks and chronology across both sources. It skips positions claimed by the newer boot and does not fill gaps. An earlier header and its write status cannot be reconstructed. This mode rejects an overwritten ring, a matching active R19 boot and older V1 USB data. The [R18A investigation](r18-monitoring.md#later-lock-screen-incident) used independent historical evidence.

## Device acceptance still pending

1. Start with one temporary run. Confirm the new tag, the 10 GiB window, current numeric samples, both display planes and the rebuilt Metal path. Keep the separate Android entry and fallback untouched.
2. Check touch, color, brightness, power buttons, USB continuity and wake. Include an idle interval longer than 34 minutes and an unplugged lock and reconnect. Recover the reserved log before another run if anything stalls.
3. Compare the same two Home pages and the same Settings list separately. Use three warm 20-second runs per workload with the same brightness, orientation, workload and charging state. Record contact, first 200 ms after release and later motion separately. Compare FPS, P95, P99, intervals over 16.7, 33.3 and 50 ms, stage coverage, memory pressure and temperature.
4. Treat visible flash, tearing, a freeze, any additional fault, missing samples or a reset as a reason to investigate before deployment. Preserve the complete R18A control including its runtime. A one-time boot can update the iPadOS graphics plug-in on disk.
