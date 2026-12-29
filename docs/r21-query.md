# R21Q compositor capability experiment

The test baseline is [R20](r20-performance.md) at `19b1eae`. R21Q ran once on a sheng tablet through the temporary boot menu. The regular kit build still emits the R20 driver.

## Observation

The 16 GiB sheng with 24A446 reported 14,436 latches in 506 unique R20 snapshots over 1,019.639 seconds. Its DPU reported ready with mode 2 in each snapshot. The board counted three high-slot publications, zero DPU surface queries, zero compressed flips and no pending entry at a sample boundary. It recorded zero CPU copies. Display plan reuse worked.

| R20 workload | Average FPS | GPU timestamp span for compositor jobs | Sample scope |
| --- | ---: | ---: | --- |
| Home pages | 58.95 | 9.76 ms | 1,307 timed compositor jobs |
| Settings first scroll | 40.51 | 17.91 ms | 1,117 timed compositor jobs |
| Settings repeat | 42.08 | 18.05 ms | 855 timed compositor jobs |
| Settings, Reduce Transparency on | 40.42 | 16.54 ms | 911 timed compositor jobs |
| Settings, original off state restored | 46.77 | 16.61 ms | 1,231 timed compositor jobs |

FPS covers contiguous recent-touch latch intervals. Whole-sample GPU deltas can include adjacent activity. Input speed and background work varied. The transparency run includes one 850 ms interval. Steady contact brackets gave 42.64 FPS for that run and 46.81 FPS for the restored run. These data do not establish a causal effect or an application frame rate.

## One change

The [Adreno ABI](https://github.com/UniXNU/Adreno740/blob/9bf9160945029173f2c64a688f8caed8d74927c5/NativeAdrenoABI.h#L64) reserves bits 10 and 11. [NativeMetal](https://github.com/UniXNU/NativeMetal/blob/19d7e705ad716b3659908a7bc2eb7536de0b65e0/rust/backend-xnu-adreno/src/lib.rs#L1133-L1140) decodes the mode in these bits. R20 leaves them clear. The Metal reader can fall back to sysctl and caches the answer for two seconds. R20 did not record the fallback result. This experiment tests one potential reason for the absent DPU queries.

The digest-checked overlay adds bit 11 to an existing reply only when all four conditions hold.

- The client is already classified as the render server by the board's iPadOS build.
- The existing companion-state protocol is available.
- The DPU reports its decoder ready.
- The live display policy equals 2.

No other client receives new flags from QUERY. Existing sysctl behavior stays unchanged. The trial leaves display policy, memory, clocks, synchronization, surface format and DPUQ checks intact. The producer still has to qualify a real scanout slot. In particular, sheng's panel does not acquire the 3000-pixel shortcut used by another panel. No new surface is forced into compressed layout.

## Offline checks

Run on a private completed 16 KiB sheng arm64e build. TREE denotes its staged kernel tree with this board script. DEVICE denotes this checkout. METAL denotes the pinned R20 Metal export with its board overlays.

```sh
env UNIXNU_DEVICE="$DEVICE" UNIXNU_IPSW_BUILD=24A446 UNIXNU_XNU_TARGET=ios \
    UNIXNU_IOS_VERSION=27.0 UNIXNU_XNU_ARCH=arm64e \
    python3 -B "$TREE/scripts/build-adreno740-kits.py" --sheng-dpu-query-trial

env -u NM_DISABLE_UBWC_SCANOUT python3 -B "$DEVICE/tests/tablet-gpu/dpu_query_ab.py" \
    --tree "$TREE" --metal "$METAL" \
    --trial-source "$TREE/build/adreno740-query-trial/sheng/NativeAdrenoUserClient.cpp"
```

Each trial requires a fresh output directory. It emits `libAdreno740-query-trial.a` in `build/adreno740-query-trial`. This kit archive precedes the late accelerator and binding steps. It must stay separate from a final release archive. The trial does not add another loader or change the B-slot boot menu.

The fixture calls the actual user-client dispatcher over software peers. It checks the pinned Rust decoder expression, uses an equivalent host decoder and compiles the actual Metal reader against simulated sysctls. With the fallback unavailable, the R20 control advertised mode 2 in 0 of 56 combinations. The trial advertised it in 1 of 56. Both readers also returned 2 with a working fallback and observed expiry of the two-second cache. This does not test actual sysctl access or display scanout.

The R20 trace source ID is `782da7f4ceb22747`. Trial ID is `8e994f4d1986c997`. The host link used an isolated copy of the completed archive, preserving the original bindings and late accelerator, with the 45 kit objects rebuilt. Replaying the original link matched the R20 native binary exactly. Recompiling the unmodified control in a new directory preserved every mapped section. Its link metadata varied with paths.

The trial's two independent prelinks produced candidate SHA-256 `88db5a159d67782de40d097b16f5296c059379630177d8549cd4de5fd78aabc6`, 57 closure members, zero missing references and six carried stubs. The embedded user-client code calls the real DPU readiness hook, reads the board policy and sets the expected flag on the eligible path. The offline tool retains pending runtime qualification.

## Device run on 29 December 2026

The tablet booted the experimental menu once via Fastboot. No boot partition was flashed. The menu kept Android and iPadOS entries and the dedicated darwin root policy. Booting can update the iPadOS runtime copy. The tablet reported 24A446, the 10 GiB memory window, about 10,072.5 MiB managed and a two-layer display. The operator confirmed normal touch, wallpaper, Home and Settings with no visible artifacts during the requested gestures.

For this separate link, pass the original R20 tree plus `--query-trial PRELINKED NATIVE` to `scripts/verify-dual-candidate.py`. Keep the native binary, prelink map and receipt together. The verifier checks the R20 control digest, the trial input and output identities, and the common Adreno ABI. The native binary also feeds the transport cross-check. The first 320 bytes of the packed arm64e query matched the trial prelink and differed from the control. The recorded payload kernel digest was `22421736d0583c558611d46c131b5c7c922f3ef5c601c6432c33c57df38fe334`. The build retains the R20 boot argument profile. The USB capture did not independently expose the GPU trace ID.

Across 285 contiguous samples in 573.37 s, the board reported 8,033 display latches, zero CPU copies and zero GPU hangs or faults. DPU mode 2 and decoder readiness were present in every sample. At logger second 42, before the first touch, the DPU surface lookup count increased by two. Neither lookup matched. No further lookup occurred, and no compressed flip or compressed pipe program was counted. This tests a capability advertisement. It provides no evidence of an active compressed display path. R20 remains the control.

| Workload | R20 FPS | R21Q FPS | R21Q P95, ms | R21Q intervals over 50 ms |
| --- | ---: | ---: | ---: | ---: |
| Home | 58.95 | 55.82 | 25.50 | 10 of 1,221 |
| Settings with about 78% efficiency CPU activity | 42.08 | 41.94 | 26.60 | 15 of 1,290 |
| Settings, lower load, both trial runs pooled | 46.77 | 46.09 | 25.21 | 20 of 2,592 |

The lower-load runs were 44.87 and 47.00 FPS. Divide their combined interval count by 56.243 seconds of active runs. The 258.318 ms tail is included. Gesture speeds and temperatures varied. The lower-load efficiency core averages differed between R20 and R21Q. No reliable performance gain follows from these samples.

For all 45 intervals over 50 ms, the reconstructed delay from the previous latch to validation of the next frame accounted for at least 82% of the interval. That delay can include user pauses, application work, scheduling and composition. The maximum display-side GPU wait over the whole run was 1.375 ms. More evidence is needed to identify a single cause.

Before considering a new policy, count producer eligibility and candidate rejection reasons ahead of DPU surface lookup. Keep the existing geometry, ownership and synchronization checks. Rotation, long sleep and screenshot capture need separate validation. This run cannot qualify compressed rendering.
