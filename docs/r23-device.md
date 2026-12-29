# R23 and R23P on the 16 GiB sheng

Three single boots reached iPadOS 27.0.1 (24A446). The operator confirmed
normal touch and images. R23 used the R22C kernel. R23P used the same R23
graphics plugin and added a passive governor observer. Each menu prefix
matched its full 192 MiB file. Android and the permanent boot slots were
left in place. A boot can refresh runtime files on the separate darwin
volume. The labels below came from the checked payload. USB did not
publish the build label.

| Boot | Board | Tag | Prefix bytes | USB samples | Missing slots |
|---|---|---|---:|---:|---|
| R23 | ef8bef7 | dual-r23 | 125894656 | 227 | 19 |
| R22C | 1bba7d2 | dual-c22 | 125898752 | 238 | 22 |
| R23P | 05cf087 | dual-p23 | 125894656 | 197 | none |

## Frame intervals

Use one complete recent-touch run per trial. Every interval between its
first and last latch counts. Use nearest-rank percentiles. The submit and
GPU columns use complete interior snapshots, excluding the boundary slots.
E is the average busy percentage of the efficiency cores over the covering
snapshots. The compositor CP span includes GPU work, waits and memory
traffic. It does not measure shader time alone. Timestamp coverage in
each interior was 100 percent. No chosen interval crosses a gap.

| Build and scene | Slots | Seconds | Intervals | FPS | P95 ms | P99 ms | >50 ms | E % | Submits/latch | CP ms/latch |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| R23 home | 73–80 | 14.925 | 855 | 57.29 | 25.912 | 42.091 | 7 | 99.55 | 1.080 | 11.045 |
| R23 list 1 | 122–130 | 16.934 | 680 | 40.16 | 33.366 | 41.664 | 1 | 72.96 | 1.886 | 18.161 |
| R23 list 2 | 172–177 | 11.075 | 440 | 39.73 | 33.335 | 50.049 | 5 | 80.86 | 1.852 | 17.920 |
| R23 list 3 | 217–225 | 15.992 | 663 | 41.46 | 25.639 | 50.177 | 13 | 45.64 | 1.935 | 17.832 |
| R22C list 1 | 57–64 | 14.450 | 588 | 40.69 | 33.331 | 41.690 | 4 | 98.41 | 1.000 | 18.113 |
| R22C return | 178–183 | 11.192 | 463 | 41.37 | 25.397 | 41.664 | 0 | 23.43 | 1.919 | 17.619 |
| R22C relaunch | 228–234 | 12.009 | 530 | 44.14 | 25.383 | 50.000 | 5 | 16.11 | 1.004 | 17.041 |
| R23P list | 153–161 | 16.275 | 737 | 45.28 | 25.196 | 41.654 | 2 | 20.53 | 1.000 | 17.098 |
| R23P return | 185–191 | 12.700 | 565 | 44.49 | 25.333 | 50.000 | 5 | 16.06 | 1.000 | 17.105 |

R22C also reached almost two compositor submissions per latch. Closing
Settings and relaunching changed 643/335 to 447/445 on the same boot.
After an explicit home round trip R23P stayed at one (642/642 and 448/448).
Changing application state alone did not reproduce the increase. The
second submission may contain different work. Never discard it merely
because the latch count is lower. Background load and gesture timing
varied. These observations do not establish a speedup over R22C.

## Graphics and scheduling

R23 elided 80,267 viewport defaults over 7,920 compositor submissions.
At 30 dwords each this removed 9,632,040 command bytes. In the R23P
Settings blocks 1024–1536 and 3328–3584, all 34,834 SYSMEM passes used
one 1x FP16 target. Of these, 12,276 cleared and 17,654 used UBWC.
The counts are independent marginals. Their intersection, the geometry
and eligible draw counts remain unknown. The existing tablet single-tile
path accepts BGRA8 and RGBA8 only. These asynchronous counters describe
submitted commands. Pixels, DRAM bytes and precise per-frame attribution
cannot be recovered from them.

The R23P interior snapshots cover 1,566 and 1,117 governor windows. All
had the input boost and a tier-2 memory vote. The GPU busy classifier
was active for 1,542 and 1,089 windows. Neither the extra Gold ramp nor
the early memory vote qualified inside either moving interval. Across
32,272 observed windows there were no Gold opportunities and two early
memory opportunities across 121 contact events. No experimental votes
were issued. R23S and R23D were built and checked offline only. Tier 2
describes the request, without measuring DRAM throughput.

## Health and limits

Each boot reported 10,072.5 MiB managed in a 10 GiB handoff window. The
minimum available memory was 5,158 MiB. No free-page waiters, VM pressure,
GPU hangs, GPU faults, CPU display copies, panics or lost frame events
appeared in the saved records. The capture can retry transport reads.
It cannot establish long-term stability. Compression, freezing, higher
memory limits, thermal ceilings and panel timing remain unchanged.
