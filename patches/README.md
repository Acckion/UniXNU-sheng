# Patch selection for sheng

Read [board.toml](../board.toml) and the resolved `unixnu status` order before editing a series. A directory visible in the staged tree can contain inactive comparison material.

| Target | Board series | Selection |
| --- | --- | --- |
| iPadOS 27 dual | [ipados27-dual/series](ipados27-dual/series) | 35 board entries in order, including entries from [xnu-12377](xnu-12377/). Additional core, SoC and OS entries bring the total to 144. |
| iPadOS 17 | [xnu/sheng-ipados17.series](xnu/sheng-ipados17.series) | The three original tablet entries retain their order. Their list moved so the phone can keep its original filename. |
| Xiaomi 13 reference | [xnu/series](xnu/series) | All 28 phone XNU patches are retained byte for byte. No tablet profile selects this device list. Do not confuse it with `arch:patches/xnu/series` or `os:patches/xnu/series`. |

All 31 phone diffs and the phone list remain at their original paths. The other three diffs refer to [the Adreno driver](adreno740/), [account preferences](apple-auth-store/) and [the phone bootloader](darwinboot/). The tablet already has the relevant Adreno change, uses stock account services and has its own dual menu.

## Find the active patch

For example, [the phone AMP change](xnu/fuxi-amp-edge.patch) is already applied through [the tablet AMP entry](xnu-12377/zzyf-sheng-amp.patch). The [file register](../docs/fuxi-files.tsv) gives the path used for each comparison. Check `usage` for the specific file and `resolution` for the underlying change.

```sh
python3 -B scripts/fuxi/alignment.py --explain patches/xnu/fuxi-amp-edge.patch
```

Keep tablet-specific changes in [ipados27-dual](ipados27-dual/), [tablet-gpu](tablet-gpu/) or the relevant subsystem directory. The [UFS overlay](ipados27-dual/ufs.patch) is applied by [the isolated builder](../scripts/build-sheng-dual-ufs.py). Graphics overlays follow [series.toml](tablet-gpu/series.toml). Neither should be appended to the kernel series.
