# R26 display and interaction tests for sheng

This is a host candidate for iPadOS 27.0.1 (24A446). The R25T baseline has a 10 GiB XNU window, scale 2, a nominal 294 PPI, a 90 degree panel mount and a 270 degree boot reference. The tablet retains its 120 Hz timing and the system frame-rate control. Actual presentation cadence depends on the workload. Dynamic panel timing remains unmeasured.

## Profile matrix

| Boot tag | Candidate | Optional CPU floors | Portrait sampling |
| --- | --- | --- | --- |
| dual-r26 | R26 | adaptive | conditional correction |
| dual-c26 | R26C | adaptive | observe |
| dual-b26 | R26B | previous policy | observe |

All three use the same kernel, ramdisk inputs, graphics bundle and display geometry. The EFI device tree gets a fresh seed. Compare R26 against R26C for sampling and R26C against R26B for CPU policy. Changes common to all three include GPU level reconciliation, barriers and scissor handling. R26B is a control within this experiment. Keep R25T outside the experiment for comparison. Normal builds without `SHENG_R26=1` do not select this path.

## Basis for the experiment

The user saw blurred content rotated clockwise relative to the other UI in both portrait orientations. A single physical panel transform would also rotate the correctly oriented foreground. In fixed R25T capture windows, 6,108 and 9,434 source bindings used rotation 3 in portrait. In a landscape window none of 6,222 fragment bindings used that mode. These counts describe bound descriptors. Only an observed matching draw followed by a visual check can establish a fix.

| R25T Settings | Contact-related latches, seconds | FPS | P99 ms | Interior submits / latches | Interior fence waits ≥8 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Portrait, slots 238–245 | 14.542 | 44.84 | 33.398 | 787 / 546 | 535 |
| Landscape, slots 266–274 | 15.025 | 43.79 | 50.038 | 623 / 619 | 0 |

Interior counters span complete logger intervals between the two edge slots. Frame percentiles use consecutive presentation timestamps and include long intervals. No controlled FPS or temperature improvement has yet been measured on R26.

## Rendering

The [interaction patch](../patches/tablet-gpu/runtime/a740-interaction.patch) combines four operations. The following list retains their historical source names. The baseline is [NativeMetal 19d7e70](https://github.com/UniXNU/NativeMetal/commit/19d7e705ad716b3659908a7bc2eb7536de0b65e0) with the earlier sheng changes. It is licensed under BSD-2-Clause-Patent.

1. `sheng-fs-uv-paired.patch` prepares a second fragment pipeline for a restricted A740 class. The compiler rewrites eligible normalized samples to `(1-v, u)`. The device checks the actual draw, slot, sampler, resource generation and source and destination geometry. The 2032 × 3048 RGBA16F source must have a 16,256-byte logical stride, a proven reverse load and one matching nonzero fragment texture slot. Surface targets, feedback, writes, unknown inputs and incompatible pipelines retain the normal path. The compiler does not add a full-screen pass. The extra pipeline has compilation, register and memory costs. Track these costs on hardware.
2. `a740-barriers.patch` ports [pipeline handling](https://github.com/UniXNU/NativeMetal/commit/3975925c25864b4ae24f88286d524406b0dd4bb5), [serial compute dependencies](https://github.com/UniXNU/NativeMetal/commit/e162c42b09488876d561613ec1917f41334bc88a), [texture visibility](https://github.com/UniXNU/NativeMetal/commit/ec29141aa4221f12fce0b773e467255e7a266d92) and [clear synchronization](https://github.com/UniXNU/NativeMetal/commit/9cb2f089fa59112ed365e947c16dce049f1a1a4b). The [depth/stencil guard](https://github.com/UniXNU/NativeMetal/commit/044b9cec85a499807ca2f9ea72fa6aacdbaef709) was already present. The stronger synchronization can cost time. The replay records 39 changed command streams out of 843. Restoring the previous barrier options reproduces all 843.
3. `sheng-retained-scissor.patch` skips redundant CPU work for proven identical retained viewport state. Bounds checks remain. Empty, indexed and changed viewports retain the existing path. The host test compares all accepted packets and rejections for 65,536 cases, including 23,840 rejections.
4. `sheng-paired-clone.patch` preserves the UV request and binding tag on compiled clones. Fresh compilation retains its independent identity. Its host fixtures also cover typed read-only 420v views, live versus released scanout surfaces and enqueued failures. The BC7 fixture checks the original combined command buffer and independently decodes and replays frozen upload, rectangle and download commands in mock memory. Actual Adreno execution needs the tablet.

## Scheduling and stability

The interaction governor runs in Auto with a fresh thermal snapshot and usable GPU/render counters. It leaves the first 144 ms alone and requires sustained GPU work for 192 ms. Under sustained rendering only the input and frame floors may relax. Domains at 70% utilization or above keep their vote. A warmer profile enters at 82 °C and leaves below 76 °C. These are sensor inputs to a performance policy. Existing temperature ceilings remain in force. The quiet tail requires both 208 ms since input and 64 ms of quiet before ending the optional boost. Only light idle shortens L3 and memory hold times. Touch wake and regular polling fallback remain available.

The GPU governor reconciles a stale local level with a confirmed request after quiescence. A failed HFI request cannot publish a new level. This is an acknowledgement of a vote. It does not measure a physical GPU clock. References include the [fuxi idle policy](https://github.com/Kerfand/UniXNU-fuxi/commit/967b9ec5cf932b8a6829dc29e4d4c417676a9c69) and [fuxi GPU resynchronization](https://github.com/Kerfand/UniXNU-fuxi/commit/8f1d1edc611c0b8b886c547cc07e263e511cd8d9), both BSD-2-Clause-Patent. The port keeps sheng's clocks, voltage tables and thermal policy.

The [fuxi queue incident](https://github.com/Kerfand/UniXNU-fuxi/commit/760e54d115a9d0802066d2190f8fd1b1ebf7efc3) and [ios-hyper queue changes](https://github.com/melvincarroz/ios-hyper/commit/9692d35df5400aecef2fc63e7b1e1b55a5c00026) motivated the FIFO test. The local NativeMetal V2 queue drained all 32 failure/follower sequences on the host. The separate backend's workaround and other SoCs' clock programming were left out.

In four selected interrupted R25G/T sessions the last saved interval included all CPUs above 90%, a graphics allocation burst and an increase in GPU tables. The same combined signature occurred in 12 of 756 earlier comparable intervals. Wallpaper clients are a lead. The logs do not establish who submitted every job or the cause of the freeze. The adaptive policy preserves high CPU demand. It cannot be assumed to resolve this failure.

## Verification

Build the existing mounted 24A446 profile with `SHENG_R25_UI=1`, `SHENG_R25_TEXTURES=1` and `SHENG_R26=1`. Use the original sheng layout and display mount input. Select `--ui-review=balanced`, `--ui-review=uv-probe` or `--ui-review=baseline`. Pass the independently checked R25T image, payload and two verification receipts to `verify-dual-candidate.py --reference-r25t`. Preserve the independent darwin volume and Android entry. The local lab stores firmware and receipts outside Git.

```sh
python3 -B -m unittest discover -s tests/dual -p 'test_*.py'
python3 -B scripts/host/check-cpufreq-snapshot-host.py --interaction
python3 -B tests/tablet-gpu/r26_gate.py "$NATIVE_METAL" "$PACKAGES"
python3 -B scripts/sheng/sheng_r26_review.py R26 runs "$PERF"
python3 -B scripts/sheng/sheng_r26_review.py R26 portrait "$BACKBOARDD"
python3 -B scripts/sheng/sheng_r26_load.py R26 "$PERF"
```

Use one fixed orientation per graphics clip or give explicit submission endpoints. The `runs` report retains bounded touch sequences of at least eight seconds and flags incomplete ones. It cannot identify the app. The UV report needs matching boundaries across every counter family. A nonzero active count only means the alternate shader was selected. Compare the actual foreground, corners, glass background and text. A missing record stays unknown.

On the tablet first check idle stability and both portrait directions. Check landscape next. Keep brightness, motion settings, background load, cooling time, USB state and view size comparable. Record touch and release separately. Compare delivered frames, P95/P99, long frames, thermal samples, failures and actual governor counters. Use an idle observation beyond the prior ten-minute failure window before trying lock-screen editing. On a hang, preserve the records before another automatic boot can overwrite them. Do not promote a candidate on visual improvement alone.
