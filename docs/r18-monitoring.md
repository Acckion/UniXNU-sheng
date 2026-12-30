# R18A memory and performance measurements

This release is for the **16 GiB** sheng with a separate darwin partition, J820AP 24A446, the R16 panel and the R17 200 ms GPU input boost. The second R18 trial is named R18A. Its embedded tag stays `dual-r18` because renaming the tested artifact must leave its bytes intact. Identify the revision by the image digest and the four extra counters. The first trial reproduced a panic and must stay out of the deployment directory.

| Item | SHA-256 of the qualified input or result |
| --- | --- |
| 16 GiB FD | `ae63ac9668e4c332229be0a3bc859028301e495f8607c785f547d8149e998573` |
| Embedded DarwinBoot PE | `bf2ef92644333f7d2df94804d9c8f9bbc2edb16604e10949b017de2f6253b1cc` |
| Prelinked kernel before EFI packaging | `8f6652f55f7027f82806cec058d39ca419f6edddb1dc182da754a05be79ae679` |
| Menu used for one-time boot | `5347d0e08a8e1d63c4106228a0d3872a0265ef6e0cfe9dec16fcba5f322bbadf` |
| Zero-padded 192 MiB candidate | `d1ed0da411df987f85c2bf13bd5cf51cc529a833de57b9402135769ad4db197f` |

## RAM ownership

* Build [uefi-sheng f8cd578](https://github.com/UniXNU/uefi-sheng/tree/f8cd5789f33614fabee0901fbb512b050efbaa58) with SHENG_BOOT_GUARD=1 and SHENG_RAM_GB=16. Keep [DarwinBoot e27fa7b](https://github.com/UniXNU/DarwinBoot/tree/e27fa7b0708023282b7bc9850e2b913efe96b51c), the 32 MiB placement rule and 16 KiB XNU pages. Follow the [build recipe](r1-build.md). The 8 GiB map has only about 6,067 MiB in the high banks in the host replay. Replacing a size field alone would be unsafe.
* The [fuxi reference](https://github.com/Kerfand/UniXNU-fuxi/blob/911327155c262359f58d28c087629714cbea505e/board.toml#L272-L279) describes a different board. Reuse its 64 exclusion slots, 64 outside slots and the 448 KiB fixed DMA reservation. The [sheng firmware changes](https://github.com/UniXNU/UniXNU-sheng/pull/214) and [10 GiB macOS experiment](https://github.com/UniXNU/UniXNU-sheng/pull/199) informed the choice of test size.
* Set the window to 0x280000000 bytes, floor 0x8c0000000 and window-auto=0. The floor is a lower bound. A synthetic 16 GiB map proposed an automatic 14 GiB span before live firmware allocations. The current XNU uses the exclusion patch. Keep 0xd0000000:0x70000 reserved. Disable the outside GPU pool probe on this iPadOS profile and leave all outside ranges unowned. The USB reader emits counts and sizes only.
* On each trial the loader reported 10,737,418,240 bytes, zero holes, and 28 outside entries totaling 5,346,811,904 bytes. XNU reported 10,240 MiB max and actual, 10,113.65625 MiB sane, and 644,640 managed 16 KiB pages (10,072.5 MiB, about 9.84 GiB). Managed memory includes pages in use. Free pages fluctuate. Individual applications have separate limits. The outside total is excluded from all of these figures.
* Before enlarging the window, compare the final EFI descriptors against actual board reservations, firmware, GPU, audio and FastRPC DMA owners. Validate alignment, resume and full-memory workloads separately. The 12 GiB synthetic placement has no hardware acceptance here.

## Freeze investigation

R17 recorded the same AppleImage4 encryption failure in two boots. One record first showed it at logger second 62 and continued to second 88. The first 10 GiB trial recorded the same call chain at second 64 with about 2,940 MiB free. CPU 3 stopped entering idle while the other seven counters advanced. The last USB sample was slot 81. The on-device writer continued to slot 169. All 78 USB samples matched their retained rows, including the panic marker. The status bar and input stopped even though the clock icon continued to animate.

The matched stack leads from the Image4 proposal handler into the sysctl path. The diagnostic panic handler parks the calling CPU. A working display animation, successful watchdog pings or a visible USB device cannot independently establish that the UI is responsive. The records do not identify the final reset source on R17. Older firmware left a persistent Fastboot reason. The revised firmware removed that behavior and the initial 10 GiB boot still reproduced the stall.

R18A returns ENOTSUP for the exact unsupported Image4 proposal request after the existing permission checks. It leaves image validation, normal service authorization and the J820AP software-key path intact. No proposal or hardware-backed secret is substituted. A caller that needs this capability still fails. Login, activation and updates have no new acceptance from this change. The report about [a separate nezha port](https://github.com/ht94911/UniXNU-nezha/blob/99b1af65d6f269ae20e8391a2c4b48fc05d14345/porting.toml) was a lead only. The sheng build uses the [in-tree implementation](fuxi-port.md#platform-service-and-audio).

## Capture and replay

Use Python 3.12 or later. Live recording requires pymobiledevice3, a previously paired host and just this tablet on USB. The tool never pairs a device. Use a new private path for each recording. Capture and replay read only counters, never the screen. Keep the original recovery window private because it also has system diagnostic messages.

```sh
umask 077
python3 -B scripts/sheng/sheng_perf.py --usb "$OUT/take.jsonl" --wait 60 --seconds 1200
python3 -B scripts/sheng/sheng_perf.py --input "$OUT/take.jsonl" > "$OUT/report.json"
python3 -B scripts/sheng/sheng_perf.py --input "$OUT/take.jsonl" --from-slot 22 --to-slot 29
python3 -B scripts/sheng/sheng_perf.py --window "$PRIVATE_WINDOW" --compare-usb "$OUT/take.jsonl"
```

Use the last command only with a previously saved 32 MiB v5 window from the same boot, raw or gzip. A window retains up to 509 committed slots. With a two-second period a 20-minute test outlives the first slots. A comparison checks the common rows and distinguishes overwritten rows from missing internal rows. A USB timeout preserves prior samples and returns nonzero. Replay the file even if the USB command failed.

| Data | Interpretation |
| --- | --- |
| seq, us, logger_s, panic_us | Committed slot sequence on disk, absolute sample clock in microseconds, logger second, absolute time of first **observed** panic. Use differences to compare clocks. |
| unsupported, irq, idle | Cumulative unsupported requests and per-core IRQ and idle-entry counters. Examine consecutive samples and both counters before diagnosing one core. Quiet counters alone are inconclusive. |
| wdt | Ping attempts, successes, failures, last status, ages in ms, pinging and stopped state. The observer does not initiate any pings. |
| mem | XNU maximum, actual, sane bytes, managed, excluded, free, free thresholds, wired, active, inactive, speculative and logical compressed pages. Page classes can overlap. |
| cpu, heat, gpu | Three CPU policies with MHz, busy percent and cumulative clipped windows. Four thermal readings in millidegrees Celsius. GPU level, busy percent, failed votes, hangs, faults and boost starts. CPU and GPU load reports use the governor's 10-second windows. |
| events, frames, touch | Swap ring bounds, confirmed latch timestamps with contact phase, cumulative contact edges and HID reports. The worker samples up to 4,096 events and 360 latches. No touch coordinates or frame pixels are exported. |
| dpu, lost, usb_fail | Flip, latch, copy, mapping and wait counters. Overflow or unknown contact phase invalidates the affected batch. Registry publication failures are distinct from host transport errors. |

The kernel publishes the same bounded row to ShengPerfV1 under /chosen and the existing log worker. No new timer or periodic interrupt runs. The reader computes intervals from latch event 5. It splits on quiet latches, missing samples, event discontinuity and loss. Contact and release groups use the later latch and require recent touch on both ends. Release bins cover up to 200 ms and 200 to 1,000 ms. The nearest-rank P95 and P99 and strict 16.7, 33.3 and 50 ms thresholds include long intervals.

Each touch run has a full recent-touch result and one bounded by the first and last contact latches. The latter can omit the last inertial tail. A single touch has no bounded rate. Hardware counters cover whole slots including their edges, so do not sum overlapping runs or assign a CPU or GPU sample to a single frame. The reader has no app identities.

## Acceptance

On the revised image the owner unlocked the tablet, swiped between icon pages, left it idle beyond the first stall, and confirmed wake, touch, time and button response during a second scrolling check. The first four unsupported requests appeared at slots 67 through 69 without the earlier panic. The two longest recent-touch runs during those checks were as follows.

| Workload and slots | Intervals | Duration | FPS | P95 ms | P99 ms | Over 50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Home, 23–29 | 741 | 12.475 s | 59.40 | 25.701 | 74.968 | 17 |
| Later scrolling, 195–207 | 1,135 | 24.117 s | 47.06 | 25.204 | 41.433 | 9 |

The corresponding first-to-last contact rates were 59.34 and 47.72 FPS. Neither whole-slot interval recorded an 8 ms display-side GPU wait, a copy fallback or a GPU hang. Shorter runs and all phase statistics remain in the local report. Different warm-up and gestures prevent a claim of an FPS improvement over R17. The one-time boot does not change the installed menu or verify long-term stability.

## Later lock-screen incident

This update supersedes any inference of long-term stability from the first 19 minutes. The one-time boot did not replace R17 on slot B. The owner reported no deliberate restart before the lock-screen failure.

* The earlier R18A USB trace covered slots 4–568. After a reboot the remaining 316 R18A slots covered 455–508 and 702–963. All 54 overlaps matched and both residual ranges carried the same board clock record. Slots 569–701 are missing from both sources. There is no previous header.
* The last R18A record was about 2,001 seconds into that boot. In the preceding 2.017 seconds, 50 additional touch reports and 74 timed GPU jobs coincided with zero new validations, flips or latches. All eight interrupt counters moved and no GPU fault, hang or panic was visible in those samples. USB power had just returned. Free memory fell from 211.5 to 26.0 MiB, with about 1,592 MiB speculative. Free pages alone cannot establish memory exhaustion.
* The newest committed header belongs to R17. Its 193 slots include 172 with the previous Image4 encryption failure. The first observation is slot 21, logger second 42, around 83 seconds after that boot began. Its first six frames match the previous R17 and first R18 incidents.

The R17 panic explains the later unresponsive session. The earlier R18A reset remains unresolved. A retained panic, a unique power reset reason and a complete final log are all absent. Keep this distinction when evaluating [R19 telemetry](r19-monitoring.md).
