# Working on the sheng board

Start in the board checkout for the Wi-Fi Xiaomi Pad 6S Pro 12.4. The iPadOS dual profile assumes an existing `darwin` volume. The checks below run on the host. They do not assemble a kernel, mount an OS image, flash a partition or require a connected tablet.

## Where to change code

Keep the [fuxi reference paths](fuxi-port.md) available when reorganizing sheng tools. Start with [driver selection](../drivers/README.md), [active patch lists](../patches/README.md) and [same-name script routing](../scripts/README.md).

| Task | Entry point | Implementation |
| --- | --- | --- |
| Hardware, devices and components | [board.toml](../board.toml) · [DTS](../dts/sheng.dts) | [Board sources](../package/) · [component pins](../.gitmodules) |
| Boot and storage | [Dual menu](dual-menu.md) · [prelink](../scripts/prelink-sheng.py) | [Boot menu tools](../tools/dual-menu/) · [packaging scripts](../scripts/packaging/) |
| Display, input and USB interfaces | [Display builder](../scripts/build-gop-legacy-display-27.py) | [ABI fixtures](../scripts/abi/) · [object readers, templates and compile commands](../scripts/sheng_display/) |
| Manual brightness | [System and panel responsibilities](tablet-input.md#manual-brightness) | [B1 display adapter](../scripts/sheng/brightness/) · [Panel driver](../package/AppleARMBacklight.cpp) |
| NativeMetal | [Build](../scripts/build-sheng-runtime.py) · [verify](../scripts/verify-sheng-runtime.py) | [Profile selection](../scripts/sheng_graphics/) · [ordered inputs](../patches/tablet-gpu/series.toml) |
| Release and rollback checks | [Pack](../scripts/pack-sheng-dual.py) · [verify](../scripts/verify-dual-candidate.py) | [Options, policy comparison and older control cases](../scripts/sheng_release/) |
| Reusable Python code | [Board modules](../scripts/sheng/) | Use `from sheng import …` with the board scripts directory on the module path. |
| Preparing inputs | [Generators](../scripts/generators/) · [input preparation](../scripts/prepare/) | [Component builders](../scripts/builders/) |
| Host regression | [Suite](../scripts/check-tablet-suite.py) · [input audit](../tools/workspace/check_inputs.py) | [Host fixtures](../scripts/host/) · [integration checks](../scripts/checks/) · [tests](../tests/) |
| Diagnostics | [Trace readers](../scripts/diagnostics/) · [experiments](../scripts/lab/) | Read individual usage before running hardware tools. They are separate from the host suite. |

Keep commands invoked directly by the board profile, UniXNU or a release recipe at their published paths. Put a new helper with its subsystem. File names of moved utilities are unchanged. To locate an older command, use `git ls-files 'scripts/*/check-tablet-clock.py'` or `python3 -B scripts/check-tablet-suite.py --list`. Run a moved utility by its new path. Three old root names now hold the fuxi versions. The sheng Bluetooth, Iris and firmware callers explicitly select `scripts/builders/`. Some pinned driver comments still refer to historical test names. Look for `check-*-host.py` in [host](../scripts/host/), `check-log-formats.py` in [checks](../scripts/checks/) and `gen-qmp-dp-table.py` in [generators](../scripts/generators/).

## Patch ordering

* [The iPadOS 27 device list](../patches/xnu/series) selects 9 original fuxi files and 26 tablet changes. Use [one XNU directory](../patches/README.md) for every board profile. Only the external SoC feed keeps its versioned path. The [UFS builder](../scripts/build-sheng-dual-ufs.py) consumes [dual-root.patch](../patches/tablet-ufs/dual-root.patch) separately.
* [Driver patches](../patches/tablet-gpu/driver/) affect the GPU kit. [Runtime patches](../patches/tablet-gpu/runtime/) change the pinned NativeMetal sources. [The comparison patch](../patches/tablet-gpu/comparison/) belongs to a separate experiment.
* [series.toml](../patches/tablet-gpu/series.toml) orders patches and header copies together. The existing [MSL transform](../scripts/tablet-graphics/metal_cache.py) and headers keep their source locations. Validate each input digest and the complete expanded tree after each step. [equivalence.toml](../patches/tablet-gpu/equivalence.toml) binds the reviewed old and current ordered receipts to the corresponding output digest. Rerun the expansion test before recording a new equivalence. A deliberately different output needs its own review.

### Graphics profile

For the complete R26E feature set, export `SHENG_GRAPHICS_PROFILE=transitions` to the kernel, runtime and packaging processes. An unset selector uses the legacy flags. With no flags, the runtime chooses `base`. The legacy standalone kernel still accepts `SHENG_R26=1` on its own. Avoid mixing named and legacy controls. Conflicting assignments fail.

| Cumulative profile | Adds | Corresponding legacy flag |
| --- | --- | --- |
| `base` | Baseline compatibility, reuse and composition | None |
| `ui` | Home screen geometry | `SHENG_R25_UI` |
| `textures` | Texture rotation | `SHENG_R25_TEXTURES` |
| `interaction` | Interaction policy and probes | `SHENG_R26` |
| `portrait` | Portrait sampling | `SHENG_R26D` |
| `transitions` | Portrait transition coverage | `SHENG_R26E` |

## Validate a change

Use Python 3.12 or later and the [local build prerequisites](r1-build.md). On macOS use the system compiler wrappers for host checks. Run these commands from the board root. Set `OUT` to a persistent local results directory outside the checkout. Give each suite run a new subdirectory.

```sh
: "${OUT:?Set OUT to a persistent results directory}"
python3 -B scripts/fuxi/alignment.py
python3 -B scripts/check-tablet-suite.py --list
python3 -B scripts/check-tablet-suite.py --host-only \
  --only test_layout.py --only test_display_codegen.py --only test_inputs.py \
  --out "$OUT/structure"
python3 -B tests/dual/run_offline.py
```

The dual runner blocks Python socket connections and name lookups before importing test modules. It supports `--only test_release.py`. The suite accepts a unique filename or an exact path, for example `--only tests/tablet-display/replay.py`.

For a full check, use the pinned UniXNU tree (`U`), the populated fuxi checkout at `58bfdad` (`F`) and NativeMetal checkout (`M`). Generate `status.json` and the staged tree (`T`) for the **same** board checkout and a fresh `UNIXNU_OUT`. Keep the saved kernel manifest (`XNU_INPUTS`) and patched source checkout (`XNU_WORK`) for the selected OS. The CLI's `tree` step can retain old files in a reused output directory.

```sh
python3 -B tools/workspace/check_inputs.py --unixnu "$U" \
  --status "$OUT/status.json" --inputs "$XNU_INPUTS"
python3 -B scripts/check-tablet-suite.py --host-only \
  --tree "$T" --xnu-work "$XNU_WORK" --unixnu "$U" --fuxi "$F" \
  --metal "$M" --out "$OUT/host"
python3 -B tests/tablet-gpu/expand_profiles.py --tree "$T" --metal "$M" \
  --receipt "$RUNTIME/tablet-runtime.json"
```

The last command can omit `--receipt` if no previous runtime is available. The audit compares the OS profile revision, ordered patch names and digests, command targets and the core → SoC → board script overlay. A saved receipt alone cannot establish the contents of a locally modified source tree. For the separate [fuxi inventory check](fuxi-port.md), use a tree with its patched `.cache/xnu-work` available.

When testing against an already available OS root, replace `--host-only` with `--os-root "$OS_ROOT"` and select another output directory. Host success leaves the OS-resource checks, system build, packaging and hardware validation to their respective stages. See the [build guide](r1-build.md) and [R26E observations](r26e-transitions.md).
