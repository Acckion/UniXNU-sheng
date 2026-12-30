# Tablet scripts and phone references

Start from [the project layout](../docs/project-layout.md) for sheng commands. Use [the file register](../docs/fuxi-files.tsv) to look up any of the 49 original phone paths. Five are selected by the iPadOS 27 build and one serves the separate packaging workflow. The remaining 43 paths preserve the phone sources, fixtures and tools for comparison.

| Shared path | Tablet use |
| --- | --- |
| [fetch-sheng-dts.py](fetch-sheng-dts.py) | Unchanged tablet DTS input step. |
| [build-ath12k-wifi.py](build-ath12k-wifi.py) | Shared radio with tablet exports and a private AWDL source copy. |
| [build-bluetooth-userspace.py](build-bluetooth-userspace.py) | Controller payload with sheng firmware and Data staging. |
| [build-wifi-userspace.py](build-wifi-userspace.py) | Tablet calibration and supplicant layout. |
| [stage-video-firmware.py](stage-video-firmware.py) | Iris firmware and tablet digest check. |
| [package.sh](package.sh) | Inherited sheng profile workflow. Use [pack-sheng-dual.py](pack-sheng-dual.py) for the dual menu. |

## Same basename, different provider

| Reference at the script root | Tablet implementation | Caller |
| --- | --- | --- |
| `build-qca-bluetooth.py` | [builders/build-qca-bluetooth.py](builders/build-qca-bluetooth.py) | [Display and board assembly](build-gop-legacy-display-27.py) |
| `build-qcom-iris.py` | [builders/build-qcom-iris.py](builders/build-qcom-iris.py) | [Display and board assembly](build-gop-legacy-display-27.py) |
| `stage-bluetooth-firmware.py` | [builders/stage-bluetooth-firmware.py](builders/stage-bluetooth-firmware.py) | [Bluetooth payload](build-bluetooth-userspace.py) |

The dual runtime uses [build-sheng-runtime.py](build-sheng-runtime.py) and [extracted Metal helpers](fuxi/metal.py). The full phone builder, V57AP bindings, phone policy fixtures and phone service tools remain unselected. The [layout audit](fuxi/alignment.py) checks same-name paths and the three explicit calls above.

Run these from the board root. Keep new tablet work in a dedicated helper or subsystem folder. Annotate shared source edits with `sheng vs fuxi:` and a concrete reason. Update the matching register entry.

```sh
python3 -B scripts/fuxi/alignment.py --explain scripts/build-qca-bluetooth.py
python3 -B scripts/check-tablet-suite.py --list
```
