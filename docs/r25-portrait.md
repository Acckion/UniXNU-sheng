# R25T portrait texture observations on sheng

## Build and isolation

R25T is an opt-in observation build for iPadOS 27.0.1 (24A446). Start
from the R25G configuration, set `SHENG_R25_UI=1 SHENG_R25_TEXTURES=1`
for the isolated runtime and pass `--ui-review=textures --mount-tree PATH`
to the dual packer. The plugin adds four numeric groups. It captures no
pixels, addresses, function names or application data. The shader pack,
scanout, input transform, power limits and frequency policy are unchanged.

The local comparison checked the 192 MiB image, the 125,911,040-byte
short image, the stock Android kernel and both menu entries. The timeout
is five seconds and the default is iPadOS 27. Storage still requires
the independent darwin partition. R25G and R25T use the same prelinked
R23P kernel and 10 GiB window. Their device trees agree after removing
only the fresh random seed. The boot arguments differ in epoch and
build tag. The signed runtime retained 65 identical files out of 68.
Only NativeAdrenoMetal, its build manifest and signature resources
changed. The two offline verification reports agree.

## Orientation

The operator observed the same clockwise quarter turn of the blurred
background in both portrait orientations. The foreground stayed upright.
With the USB connector above the panel, the background top pointed right,
towards the edge without the camera. With USB below it pointed right,
towards the camera edge. This corrects the initial left-edge report.
Preserve the R25G mount, 294 PPI, scale 2 and 66-pixel corner radius.

| Portrait observation | Submission endpoints | Rotated fragment bindings | Rotated render targets |
| --- | --- | ---: | ---: |
| USB below, orientation 2 | 1024 to 2048 | 6,108 of 6,108 | 7,213 of 7,231 |
| USB above, orientation 1 | 2560 to 3840 | 9,434 of 9,434 | 10,844 of 10,868 |

In these intervals every observed mode-3 source was a logical FP16 texture
whose first initialization encoded a reverse copy. The read bound an
offscreen target outside the two full-screen sizes. Source address,
extent and pitch checks passed. No read used the physical view and no
recognized backdrop capture compute call ran. These are descriptor
observations. They cannot identify a particular shader invocation, the UV
matrix or a stale image. Do not apply a global turn to the panel or all
textures.

Use `scripts/sheng/sheng_rotation_paths.py FILE START END` on the filtered
backboardd JSONL. Endpoints are submission counts from one process.
Unmatched partitions, incomplete streams, resets and legacy traces do
not provide a usable correction rule.

## Frame timing

The two right-hand Settings list runs used the same boot and unmodified
transparency settings. Intervals come from delivered frame timestamps.

| Orientation | Seconds | FPS | P95 ms | P99 ms | Over 50 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Portrait, slots 238 to 245 | 14.542 | 44.84 | 25.157 | 33.398 | 0 |
| Landscape, slots 266 to 274 | 15.025 | 43.79 | 25.226 | 50.038 | 10 |

Whole interior samples measured 787 compositor submissions for 546
portrait latches and 623 for 619 landscape latches. The estimated sum
of compositor GPU execution time per latch was 21.09 and 17.18 ms
respectively. Those counters and the full touch windows have different
boundaries. Background work, geometry and timing varied. One run per
direction cannot isolate the cost of rotation or demonstrate a change
in physical panel refresh rate.

## End of run

A single temporary boot reached the UI. The operator later reported a
freeze or black screen. The host subsequently saw Fastboot. The recovery
copy contains 288 consecutive slots spanning 579 logger seconds. All
283 USB samples matched. Slots 0 to 3 and 287 came from storage only.
There were no lost events, unreadable slots, recorded panics, GPU hangs
or GPU faults. All 60 watchdog pings succeeded through the last sample.

Between slots 286 and 287 (2.017 seconds) the display latched 39 frames
and the GPU job counter advanced by 109. CPU busy fractions rose to 90.8–96.6%.
System graphics buffers rose from 209 to 295 MiB while about 5,071 MiB
remained available. Direct storage requests increased by 4,803 and
18 additional interrupt waits expired. The latter counts short waits
in hostWaitCompletion, without establishing a failed I/O request. The
power-event query could not be saved after the recovery connection ended.
The final sample precedes the unknown failure point. The reset cause
remains open. No permanent image was written or slot selected by this test.
