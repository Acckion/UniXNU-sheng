# OpenGL ES and shader compilation on sheng

The iPadOS 27.0.1 build (24A446) uses the tablet's existing Adreno740
and NativeMetal V2 pair. See [tablet GPU policy](tablet-gpu.md) for their
pins. The changes here address two separate stages of rendering.

## OpenGL ES renderer selection

[Kerfand's device change](https://github.com/Kerfand/UniXNU-fuxi/commit/2ae5faa075f9867ec5f7bfb6c62ac4bafe1d6166)
adds three IOKit properties that select the system OpenGL ES renderer.
[GpuPowerProbe.cpp](../package/GpuPowerProbe.cpp) now publishes the same
values for iPadOS 27.x. The tablet retains its original desktop renderer
property. The host test compares the three statements with
[fuxi 5449614](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/package/GpuPowerProbe.cpp#L2075-L2085).

The inspected 24A446 OS volume has OpenGLES.framework and
`System/Library/Extensions/AppleMetalGLRenderer.bundle/default.metallib`.
These remain system resources. Their presence alone cannot establish
EAGL context creation. The WebKit and WebGPU framework links on the bare
OS volume point to a separate OS Cryptex. Neither resolved on this mount.
Check both web APIs in the booted browser.

## NativeMetal compiler cache

[Kerfand's PR #139](https://github.com/UniXNU/NativeMetal/pull/139)
is separate from the [fuxi build pin](https://github.com/Kerfand/UniXNU-fuxi/blob/5449614749f2d9ea230fdf8d51f4c715a8a56bfe/.github/workflows/package.yml#L77-L110).
The [local patch](../scripts/tablet-graphics/native-metal-msl.patch) takes
only the process-local cache and one compile retry from
[5c0e930](https://github.com/Kerfand/NativeMetal/commit/5c0e930fcc813bda4cbf4852c4cb6711b082ccda).
The fuxi policy file and the patch carry BSD-2-Clause-Patent notices.
The [upstream license](https://github.com/Kerfand/NativeMetal/blob/5c0e930fcc813bda4cbf4852c4cb6711b082ccda/LICENSE)
matches this repository's [LICENSE](../LICENSE). Retain it with distributions.

[The runtime builder](../scripts/build-sheng-runtime.py) exports NativeMetal
19d7e705 to its own directory and applies the tablet function and AIR changes
first. [The cache helper](../scripts/tablet-graphics/metal_cache.py) verifies
the full input, patch and output hashes. It accepts the unmodified pin for
isolated validation and the reviewed tablet source for the runtime build.
Before the private texture patch the Objective-C++ SHA-256 is
`c0600aba0c02224cdcc14a100c9a28e662effd6e4f088a34981f4e3008144802`.
Record the patch hashes from `sources.json` alongside the normal plugin
metadata. The driver revision alone identifies only the original pin.

The MSL cache holds up to 256 entries and 16 MiB of payload per process.
A single entry can contain 4 bytes to 2 MiB. Metadata costs extra. The key
includes OS version, compile options and source, even without a disk cache
directory. NativeMetal validates the library before storing it. If a compile
with a module cache argument fails, the driver retries once without that
argument. An invalid shader may therefore incur a second failed compile.

The tablet keeps its existing GPU-family reporting, WebKit defaults,
compiler priority and module directories. No browser-specific capability
override or shared cache is installed. This subset cannot guarantee a
WebGL 2 context or WebGPU adapter. The Xiaomi 13 author's Safari timings
and feature counts do not measure this build.

## Offline checks

The [offline workflow](project-layout.md#validate-a-change) exercises the complete NativeMetal expansion for every profile. The [ordered input manifest](../patches/tablet-gpu/series.toml) also records the MSL transformation and header copies.

Run from this device checkout on a Mac with Python 3.11+, Git, Xcode and
the iOS 27 SDK. Set `U` to the pinned UniXNU checkout, `Y` to fuxi `58bfdad` (or `6f0cb0d` for the historical GPU comparison)
and `OS_ROOT` to a mounted 24A446 system root. The optional `--web` check
uses Node and glslangValidator. Drop `--os-root` or `--fuxi` if unavailable.

```sh
python3 -B scripts/tablet-graphics/check.py --native-metal "$M" \
    --unixnu "$U" --fuxi "$Y" --os-root "$OS_ROOT" --web
```

Set M to the unmodified 19d7e705 checkout. Check the final plugin using
verify-sheng-runtime.py and the isolated layout fixture described below.

| Check | Host result |
| --- | --- |
| Property selectors | iOS 27.0 and 27.3 enabled. iOS 17, 26, 28 and macOS 27.3 left unchanged. |
| Cache and retry blocks extracted from the actual source | ASan and UBSan passed key separation, both limits, replacement, 8,000 concurrent iterations and eight simulated retry paths. |
| NativeAdrenoMetalV2.mm | Both source variants compiled for arm64e iOS 27. The object contains the cache lookup function and store routine. |
| [EAGL test client](../tests/tablet-graphics/gles.m) | Compiled against the public iOS SDK. |
| [Offline browser test](../tests/tablet-graphics/web.html) | JavaScript syntax and four GLSL ES stages passed. WGSL compilation and GPU execution require a browser. |

The normal plugin build, signature checks and boot tests remain separate.
The host cache test uses synthetic payloads and a stub compiler to exercise
retry behavior. It measures no tablet performance.

## On-device checks

1. Confirm the first frame, wallpaper and normal wake on the existing tablet
   UI. Watch for rendering regressions after returning from a graphics app.
2. In a development test app, invoke `ShengCheckGLES` on a worker thread
   with `kEAGLRenderingAPIOpenGLES2` and `kEAGLRenderingAPIOpenGLES3`.
   Each call creates an offscreen framebuffer and verifies a green pixel.
3. Open the self-contained browser test from a trusted secure context.
   Select **Run checks**. WebGL 1 and 2 each compile shaders, draw and read
   back a pixel. WebGPU requests an adapter, compiles WGSL, dispatches one
   compute workgroup and checks the four returned values. The page sends
   no requests. Record unavailable contexts separately from failed draws.
4. Repeat once in the same browser process. Timings include context setup,
   compilation, GPU work and readback. They cannot isolate compiler latency.

## Texture layout and compiler limits

[The Xiaomi 13 update](https://github.com/Kerfand/UniXNU-fuxi/commit/876163e) describes [NativeMetal #147](https://github.com/UniXNU/NativeMetal/pull/147). Its [workflow](https://github.com/Kerfand/UniXNU-fuxi/blob/6f0cb0da31890bd6b0b8b56804c2adaed4c3002c/.github/workflows/package.yml#L88-L110) still selects 13fdbead by default. The original proposal is a [test input](../tests/tablet-graphics/pr147-upstream.patch). The tablet applies only [the guarded version](../patches/tablet-gpu/runtime/a740-private-sampling.patch) after its MSL cache. The final Objective-C++ digest is `65090eff346419b79f8395e2dd25ddb225aff90117904b59d28ea959e1c33642`.

On iOS A740, only GPU-optimized, private, shader-read textures with at least 16,384 pixels outside the compositor enter this extra tiled path. Allocation, heap sizing and placement use the same rule. The wider proposal changed CPU access for 22 of 36 ordinary shared test textures. The guarded branch preserved all 36, including the small-image and direct-read cases. It changed 14 of 70 descriptors. Each variant passed 8 synthetic surface imports including landscape, portrait and two-plane video under the host transport. The test uses generated pixels.

```sh
python3 -B tests/tablet-graphics/layout/check.py --native "$M" --unixnu "$U" \
  --output "$OUT/layout" --surfaces
```

Add `--upstream-tests` in a separate work directory to reproduce the 12 upstream assertions. Two failures also occurred on the original driver, one in mock BC7 copying and one in the lifetime expected for a retained UBWC binding. One retry test failed on the first guarded run, then passed in six paired reruns. Host transport cannot run real GPU blits.

The AIR empty-block guard resolved sanitizer faults on six libraries without changing 762 earlier results. The original compiler suite still has nine failures. Of 1,523 separately surveyed entry points, 1,116 compiled, 314 compiled with synthesized constants and 93 remained unresolved. Those include implicit image blocks, unsupported metadata and external linkage. The 384-entry packaged cache is a separate dataset. A passing archive check cannot establish compatibility with every shader or app.
