# R26 host checks

Use a **staged copy** of the pinned NativeMetal input. Keep host test patches separate from the shipping source. The tests do not need a connected device.

- `python3 run_nir.py <staged-NativeMetal> <UniXNU-host-tree>` runs synthetic NIR, sampler and coordinate checks using the prepared host Mesa archives.
- `python3 ../r26_gate.py <staged-NativeMetal> <package-parent>` compiles the actual selector against synthetic textures, real packed boot arguments and ASan/UBSan. Match the package label to the staged source.
- `host-ubwc-quiescence.patch` applies only to a copy for the upstream macOS Objective-C++ host suite. Use `git apply --check` and `git apply` from that copy with the absolute path to the patch. Keep its device driver unchanged. Run `test_ubwc_companion_state_machine` in isolation with `NMV2_OBJC_TEST_FILTER` and again in the full suite with the filter unset. Test the mock and AIR builds.

## Intermittent host fixture failure

When the test moves from a landscape texture back to a portrait texture of the same surface, the command can finish before the previous wrapper is released. In an instrumented host copy the exclusive-linear-wrapper guard rejected the promotion. The candidate remained eligible and the retry count stayed at zero. The test expected the first injected resource error to have already been consumed. Waiting only for the command queue to drain still reproduced the failure.

The condition reproduced in R26, R26D and R26E. The test-only patch waits at most 500 one-millisecond polling iterations for the old anchor to leave the existing test map before injecting any error. An anchor still present then fails an assertion. No resource is force-released. The original retry, layout and recovery assertions are unchanged.

Each patched backend passed 64 isolated retries, all registered cases individually (60 mock and 66 AIR), and three full-suite repeats. This concerns deterministic resource lifetime in the host fixture. It does not establish a device-side compression or performance change. The patch is never applied by the iPadOS build.
