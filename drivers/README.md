# Driver selection for sheng

The 21 names from [fuxi 58bfdad](https://github.com/Kerfand/UniXNU-fuxi/tree/58bfdad8572895ab0b5055d5af529b1aa25cfc69/drivers) are Git submodules. [The board profile](../board.toml) decides which providers run. [Module notes](../.gitmodules) explain the selection at each declaration. The [driver file register](../docs/fuxi-driver-files.tsv) covers 1,194 phone paths, including test files and tools.

| iPadOS 27 status | Modules | Tablet decision |
| --- | --- | --- |
| Selected, same pin | ArmCpu, AppleKeyStoreState, NativeIOA2Audio | Shared platform, state and audio interfaces. The tablet controls clock policy and speaker routing. |
| Selected, same pin | Ath12kWifi, QcaBluetooth, QcomDwc3, QcomIris | The tablet supplies radio firmware, USB bindings and video configuration. |
| Selected, same pin | ShengHidInput, ShengUfs | Tablet key and digitizer handling, separate `darwin` volume. |
| Selected, different pin | Adreno740, GopFramebuffer, NativeMetal | Keep the graphics revisions below as a group. |
| Selected clients only | QcomQshSensors | The display builder compiles portable clients over the tablet DSP transport. No second full sensor service. |
| Reference | FuxiFtsTouch, QcomDsiDcsDisplay, QcomCs35l41Audio | Phone digitizer, panel and amplifier wiring differ. Use [tablet input](../package/HidInputProbe.cpp), [display](../package/LegacyDisplayProbe.cpp) and [audio](../package/AudioProbe.cpp). |
| Reference | FuxiCamera, QcomPmicFlash, QcomPmicHaptics | No matching camera, flash or haptic path has been verified on this tablet. |
| Reference | QcomSdx70Baseband | The tablet is Wi-Fi only and has no cellular modem service. |
| Runtime addon | AppleAuthStore | Staged by [build-sheng-runtime.py](../scripts/build-sheng-runtime.py) for Apple Account and App Store services; see [Apple services](../docs/apple-services.md). |
| Tablet additions | ShengNovatekTouch, ShengPreflight, QcomCamera | Touch and boot setup stay board-specific. The camera source alone does not establish working capture. |

## Graphics revisions

| Module | Phone | Tablet gitlink | Reason |
| --- | --- | --- | --- |
| Adreno740 | `f24b2ab3` | `9bf91609` | Display queries, buffer ownership and phase timing in the [driver patches](../patches/tablet-gpu/driver/). |
| GopFramebuffer | `94af4914` | `526b52c1` | The tablet display and standby hooks use the matching scanout lifecycle. |
| NativeMetal | `13fdbead` | `6e484f52` | The component kit is separate from the [dual runtime](../scripts/build-sheng-runtime.py), built from `19d7e705`. |

The register records the kit and runtime object IDs separately. A change in a pinned dependency belongs in its own revision or a tablet overlay. Leave the shared checkout clean.

```sh
python3 -B scripts/fuxi/alignment.py --explain drivers/GopFramebuffer/NativeLegacyDisplay.cpp
```

Run from the board root with the committed submodules initialized. See [how to read the register](../docs/fuxi-port.md).
