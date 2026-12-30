# R22 and R22C on the 16 GiB sheng

Both candidates reached iPadOS 27.0.1 (24A446) through individual Fastboot
boots. The user confirmed unlock, touch and normal output during both
workloads. The paired USB link reported a 10 GiB handoff and 10,072.5 MiB
managed by XNU. Both images retain the R20 prelink, EFI loader and Android
kernel. No boot partition was flashed. Starting a candidate can replace
the runtime copy on the dedicated darwin volume.

| Build | Board commit | Boot label | Tested menu prefix (bytes) |
|---|---|---|---:|
| [R22](r22-compositor.md) | 2e38574b09f05de0a14452f9109eeb6868d685fa | dual-r22 | 125894656 |
| [R22C](r22-air-reuse.md) | 1bba7d23b2584003a9e55f9a28e967625433d2fd | dual-c22 | 125898752 |

Every tested prefix matched the leading bytes of its local 192 MiB image.
The labels were read from the packaged payload. The USB service exposed the
new runtime counters but did not return the build label. The pre-boot
verification receipts remain unchanged.

## Display measurements

The two workloads were paging between the same two icon screens and scrolling
the right side of Settings > General with transparency enabled. Report all
recent-touch intervals in each uninterrupted latch sequence. The interior
runs from the second touch onset through the last contact latch. Preserve
every slow interval within each range. FPS is the interval count divided
by elapsed time. Percentiles use nearest rank.

| Build and scene | Slots | Seconds | Intervals | FPS | Interior FPS | P95 ms | P99 ms | Over 50 ms (interior) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| R22 home | 102–109 | 14.967 | 905 | 60.47 | 62.12 | 25.086 | 33.355 | 5 (0) |
| R22C home | 410–416 | 12.050 | 784 | 65.06 | 66.47 | 25.013 | 33.430 | 4 (0) |
| R22 Settings | 139–151 | 24.834 | 1153 | 46.43 | 46.53 | 25.178 | 41.610 | 5 (4) |
| R22C Settings | 177–185 | 17.417 | 823 | 47.25 | 47.39 | 25.121 | 25.338 | 2 (1) |

Missing slots 18–20 in R22 and 316–367 in R22C were excluded. The first
R22C home gesture overlapped the latter gap. Its Metal counters are separate
and it contributes no FPS data. Duplicate USB rows matched. Each selected
range had continuous event and slot numbers with zero reported loss.
Two latches per range lacked full stage timing. All intervals over 50 ms
had known stage durations. No CPU copy, GPU hang, mapping fault, multi-plane
presentation or UBWC flip was observed in the four measurement windows.
The final Metal stream closed on connection loss after its selected blocks.
No claim is made about sustained load, wake or applications outside the test.

## Compositor observations

| Workload | Metal submit counters | SYSMEM / submit | GMEM / submit | Mean GPU span ms | Efficiency cores busy | Time before validation on >50 ms intervals |
|---|---|---:|---:|---:|---:|---:|
| R22 home | 1792–2560 | 8.443 | 0 | 10.152 | 31.31% | 93.78% |
| R22C home | 8448–9216 | 6.932 | 0 | 8.734 | 49.08% | 94.65% |
| R22 Settings | 3584–4608 | 44.899 | 0.999 | 16.863 | 17.63% | 88.82% |
| R22C Settings | 4352–4864 | 44.988 | 1 | 16.512 | 14.82% | 94.08% |

The pass counts are adjacent block deltas within asynchronous backboardd
records. The initial R22C home run averaged 7.671 SYSMEM passes per submit
at 5632–6656. The GPU timestamp spans and CPU utilization are whole USB
sample windows. A pass is neither a displayed frame nor a distinct UI
layer. Before validation includes application timing and scheduling.
GPU timestamp spans include waits and memory traffic.

No extended fetch history occurred through 4,864 R22 or 10,240 R22C
backboardd submissions. R22C emitted one cumulative AIR sample each for
SpringBoard (14 hits in 64 requests, 127,084 accounted bytes) and
backboardd (0 in 128, 1,908,112 bytes). There is no per-scroll hit rate.
The Settings process yielded no AIR sample. No cache size change follows
from these samples.

A single run with different command workloads cannot establish causality.
The home tail and application pacing merit separate treatment. In Settings,
the average interval between validations was about 21 ms. R22C recorded
703 of 824 GPU spans above 16 ms, zero submissions queued in the measured
compositor window and zero observed display fence wait across 822 valid
latches. Characterize the repeated off-screen passes and their destination
sizes before changing synchronization or power policy. Keep the R20 control.

## Repeating the capture

Use a fresh path on persistent storage. The host now accepts a local stop
marker. It continues for up to 1200 seconds after the first sample by
default in this mode. Without a marker the prior 90 second default applies.
An explicit time limit works in either mode. Leave the reader in the
foreground. Create the marker in another terminal after the final quiet
interval. Keep one reader per stream.

```sh
python3 scripts/sheng/sheng_perf.py --usb "$RUN/perf.jsonl" --stop-file "$RUN/perf.stop" --wait 60
# In a second terminal, after the gesture and five seconds at rest
touch "$RUN/perf.stop"
python3 scripts/sheng/sheng_perf.py --input "$RUN/perf.jsonl"
```

Use the process-specific numeric collection steps in [R22C](r22-air-reuse.md)
for Metal counters. The on-device repeat used a bounded wrapper with the same
stop convention. The CLI option was added afterward and tested on the host.
It requires no device-side update.
