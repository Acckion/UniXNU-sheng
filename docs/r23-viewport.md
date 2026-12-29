# R23 compositor viewport

## Evidence and scope

[R22C on the tablet](r22-on-device.md) used 23,034 SYSMEM passes in a
512-submit Settings interval and 5,324 in a 768-submit home interval.
These are asynchronous block counts. They do not identify individual
layers, blurs, screen frames or DRAM bytes. R23 keeps the same 10 GiB
handoff, XNU image, firmware, R22 region tracker, R22C AIR cache, shader
pack, display routing, power limits, Android kernel and separate darwin
partition.

## Change

The board applies sheng-viewport.patch to NativeMetal 19d7e705 after the
existing patches. It uses the existing process detector, pass scanner and
per-pass viewport state. The first 16 submits retain the original behavior.
Only backboardd and WindowServer select the A740 optimization. A single
color, single sample SYSMEM pass can omit its initial default viewport
when the inspector proves an explicit viewport zero with a nonempty scissor
precedes the first draw. The real viewport command keeps all validation.
The issuer replaces all 13 context registers and two screen-scissor values.
The reset mask stays complete so LRZ disables still run. Missing or late
viewports, multiple viewports, indirect draws, depth, resolves, visibility
queries, feedback, unknown commands and GMEM retain the reset. No changes to
barriers, fences, the lifetime of surfaces, GPU frequency or thermal caps.

Set NATIVE_METAL_DISABLE_SHENG_VP=1 before process start to retain the
original packet sequence and the new counters. R22C is the full rollback.

## Host checks

Run tests/tablet-gpu/viewport.py with the R22C and R23 NativeMetal exports.
The test builds both PM4 implementations with ASan and UBSan and runs both
upstream suites. The synthetic matrix covers 864 pairs. In 90 cases the
only delta was removal of one 30-dword viewport sequence before the same
register group was written again. The other 774 streams were identical.
The region oracle checked 1,075,200 draws. AIR replay used the actual 384
packed shaders under ASan/UBSan and TSan. Unit tests also cover truncated
records, version isolation, a lost batch, and the R22C image comparison.

Host verification compares the active payload to R22C and earlier controls.
Only the Metal binary, its manifest and signature differ among 68 addon files.
The selected boot prefix is 125,894,656 bytes. The candidate has not been
booted. Host packet savings cannot be converted into a frame rate.

## Device acceptance

Use dual-r23. Capture ShengPerfV2 plus sheng_metal_stats.py for backboardd.
Use the same Settings list and home pages as R22C. Keep transparency, brightness
and app layout fixed. Repeat after startup settles. Check for flashes, row
tearing, clipped edges, stale layers, wake failures and recovery events.
Compare FPS and P95/P99 in uninterrupted intervals with no lost events.

The existing log cadence samples at 16, 64 and multiples of 256 submits.
The size group bins effective SYSMEM render area at 65,536, 262,144 and
1,048,576 pixels. Pixels count render extents with repeats. The rt group
counts layout and load/store actions on single color 1x passes only.
A lost publish invalidates the affected interval. A zero elision count
rules out this mechanism in the captured workload. Use actual panel
latches and GPU timestamps to judge performance.
