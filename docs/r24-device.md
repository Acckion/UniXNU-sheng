# R24 on the 16 GB sheng, 29 December 2026

**Hold R24 for diagnosis.** The first single boot froze during the swipe
to Home and restarted without a request from the operator. The second
single boot reached Home and completed both Settings tests, Home paging,
screen off, wake and unlock. The reset remains unexplained.

Both boots used the same 125,902,848-byte prefix from board e04c464,
tag dual-r24, on iPadOS 27.0.1 (24A446). The receipt matches the image
digest below. The USB policy reports R23P for all builds with the
passive observer. The state and encoding streams confirm that the new
R24 graphics path ran. Booting can refresh the graphics files on the
dedicated darwin volume. The tests did not flash a partition, switch
slots or change the menu. Recovery verified the installed RF01B boot
image on slot B after the restart.

```
85e40694d454f6f634c29e5d12a2c751a2393d94564aa113c809baf9149e8499
```

## The interrupted boot

RF01B had already replaced the header and the first 55 slots. The
remaining five R24 slots have the correct indices, tag and start clock.
Three match USB samples exactly (55, 56 and 58). USB recorded 54 samples
and recovery added 57 and 59, yielding a continuous trace from 4 to 59.
The final sample is at logger second 119. The commit state of the old
header and any later events are unknown. No recovery pstore entry or
time-matched PMIC reset cause was available.

- The last 8.087 s show 91 latches and 184 timed GPU jobs. Of these
  jobs 28 exceeded 33 ms. Every CPU was busy at least 86% of the time.
  All eight cores still counted interrupts. Available memory was
  5,611.78 MiB at the last observation. No panic, GPU hang or GPU fault
  appears in the recovered interval.
- The inner fence timeout counter rose from 37 to 42. The last timed-out
  fence, 2031, appears in the retired-job list with 33,074 microseconds
  between CP timestamps. Fences 2034 and 2037 also retired on ring 0.
  These records establish further progress. The wake deadline counter
  stayed at zero. The UFS timeout counter stayed at four. The automatic
  reset argument was absent and its duration was zero.
- The first 59 slots of each run reached the same peak of 95.5 °C in
  the four sampled temperature channels. The two boots differed in
  first touch timing and load. Neither temperature nor the earlier
  fence timeouts establish a reset cause.

## Second boot

USB captured 600 distinct snapshots from 4 through 603, spanning
1,209.137 s. The two capture files share a verified boundary at 480.
No sequence or latch records were lost. All eight cores counted
interrupts. The last count was 123 successful watchdog pings in 123
attempts. There were no recorded panics, USB failures, GPU faults or
GPU hangs. The 10 GiB physical window yielded 10,072.5 MiB managed.
Minimum available memory was 5,379.02 MiB, pressure stayed at zero and
no free-page waiters were sampled. The 28 outside ranges remain handoff
metadata.

The user reported normal touch and images in all three tests. The panel
blank count changed at 584, slots 585 and 586 had zero latches, then
touch and latches resumed at 587. The operator confirmed brightness
recovery, wake and unlock. This was a cabled test. Deep sleep, brightness
calibration and long-term stability remain unverified.

## Timing and coverage

Each row uses a complete recent-touch run, including outliers. The
interior counts omit both partial boundary slots. S is compositor
submissions, L is display latches and C is completed compositor GPU
timings. The R23P rows come from the earlier same-device captures.

| Scene | Slots | Seconds | Intervals | FPS | P95 ms | P99 ms | >50 ms | S / L / C |
|---|---|---:|---:|---:|---:|---:|---:|---|
| R23P Settings | 153–161 | 16.275 | 737 | 45.28 | 25.196 | 41.654 | 2 | 642 / 642 / 642 |
| R24 Settings | 172–179 | 13.475 | 629 | 46.68 | 25.170 | 33.316 | 2 | 569 / 569 / 570 |
| R23P return | 185–191 | 12.700 | 565 | 44.49 | 25.333 | 50.000 | 5 | 448 / 448 / 448 |
| R24 return | 337–347 | 19.267 | 863 | 44.79 | 25.177 | 41.698 | 3 | 818 / 816 / 818 |
| R24 Home | 561–568 | 14.100 | 846 | 60.00 | 25.179 | 41.704 | 6 | 856 / 749 / 855 |

Four of the six Home intervals over 50 ms are at the end of late
release. The longest measures 108.379 ms. The steady segment from the
second contact through the last contact reached 61.82 FPS. There is no
matched R23P Home trial. The Home background was updating before touch.

Using exact elapsed microseconds for the two Settings runs gives 44.9345
FPS on R23P and 45.5681 FPS on R24. Intervals over 50 ms fell from
5.38 to 3.35 per thousand, while P99 stayed near 41.7 ms. Manual cadence
and the small sample preclude attributing the difference to R24. No
near-doubling of submits occurred after returning to Settings.

Of the 37 R24 Settings intervals over 33.3 ms, 92.27% of the combined
duration preceded display validation. This includes app work, composition,
GPU work and other waits. Both list interiors had zero CPU copies and
zero recorded display waits on the GPU. No individual Metal pass can be
assigned to a particular long frame from these counters.

For a stricter check, take the longest contiguous complete interior with
equal S, L and C counts and at least two slots, breaking ties by earliest
start. Counts alone give aggregate coverage. They do not identify the
same job by frame. R24 slots 173–177 and 340–343 contain 835 GPU timings
at a mean 16.951 ms, 829 over 16 ms, with 835 top-OPP counts. R23P has
1,090 timings at 17.101 ms. GPU spans include work and waits. Home has
no qualifying window. Keep all motion intervals for the FPS statistics.

## Metal observations

The two R24 Settings windows (4608–4864 and 5632–6144) cover 768
submissions. The R23P controls use 1024–1536 and 3328–3584. These are
independent counter boundaries. Host arrival time cannot align an
individual submission with a display latch.

All 35,028 single-sample, single-color FP16 SYSMEM passes in the R24
Settings windows reused the register packet. The 22,498 direct and
12,530 split hits reused 1,366,092 dwords during construction. They do
not remove those words from the command stream. The 767 timed batches
averaged 328.198 microseconds including possible preemption. None took
1 ms. R23P lacks this timer.

The 13,298 targets over 1,048,576 pixels accounted for at least 97.92%
of summed target area. All used LOAD, 9,523 requested raster-order
feedback, none used UBWC and none had just one draw. These properties
overlap. Area gives no byte count or per-pass execution time.

The next diagnostic should preserve the first reset record across an
automatic boot. For rendering, measure actual affected rectangles and
read dependencies on the large passes before testing a load reduction.
Keep synchronization, thermal protection and image quality intact.
