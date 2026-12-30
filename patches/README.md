# Patch selection for sheng

All device XNU diffs live directly in [xnu/](xnu/). Use the manifest for your target. Line order is the application order. The [board recipe](../board.toml) uses the same device entry as Xiaomi 13 for iPadOS 27. The external SM8550 feed keeps its own `soc:` path, exactly as in fuxi.

| Target | Device list | Shared fuxi diffs | Tablet diffs | Total with external inputs |
| --- | --- | ---: | ---: | ---: |
| iPadOS 27 dual | [series](xnu/series) | 9 | 26 | 144 |
| iPadOS 26 | [sheng-ipados26-macos27.series](xnu/sheng-ipados26-macos27.series) | 7 | 20 | 130 |
| macOS 27.3 | [sheng-ipados26-macos27.series](xnu/sheng-ipados26-macos27.series) | 7 | 20 | 206 |
| iPadOS 17 | [sheng-ipados17.series](xnu/sheng-ipados17.series) | 0 | 3 | 64 |

## Choose a file

* Keep `fuxi-*.patch` unchanged. The [pinned phone list](https://github.com/Kerfand/UniXNU-fuxi/blob/58bfdad8572895ab0b5055d5af529b1aa25cfc69/patches/xnu/series) supplies the reference order for Xiaomi 13 only. The local [series](xnu/series) explains why the tablet chooses a different order.
* Use `sheng-*.patch` for a board change. For example, [AMP](xnu/fuxi-amp-edge.patch) is shared on recent kernels. [The older AMP implementation](xnu/sheng-ipados17-amp-edge.patch) applies only to iPadOS 17. Do not copy an identical diff to change its position.
* All 28 fuxi XNU patch files retain their original names and contents. Across profiles the tablet reuses ten of them. The other 18 remain references. The [file register](../docs/fuxi-files.tsv) records usage for iPadOS 27 and the tablet alternative for each reference. The three phone patches for Adreno, account preferences and the bootloader also remain in their original directories.
* Driver overlays have separate builders. [dual-root.patch](tablet-ufs/dual-root.patch) belongs to the [isolated UFS builder](../scripts/build-sheng-dual-ufs.py). [Graphics overlays](tablet-gpu/series.toml) belong to the selected graphics profile. Keep both out of XNU lists.

## Verify the order

Run from the board checkout with populated submodules. Supply the configured iPadOS 27 status file for the final check.

```sh
python3 -B scripts/fuxi/alignment.py --explain patches/xnu/fuxi-amp-edge.patch
python3 -B tests/workspace/test_fuxi_alignment.py
python3 -B scripts/fuxi/alignment.py --status "$OUT/status.json"
```

The [input checker](../tools/workspace/check_inputs.py) accepts the pre-move 24A446 receipt only for the reviewed pair of full ordered inventories. It compares each SHA-256 at its original position. A new kernel build produces a receipt with current names. The [bring-up exporter](../scripts/packaging/export-xnu-delta.sh) keeps its existing slot and verifies replay before updating the tablet diff.
