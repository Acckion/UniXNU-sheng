# R26E tablet motion and audio

The RF01N integration retains the balanced R26 scheduler and fixed memory window. Build the dual payload with `--ui-review balanced` and pass both the display JSON with `--mount-tree` and the stock 24A446 J820AP IM4P with `--stock-tree`. The pinned QSH submodule provides sensor clients for the tablet transport. Display and audio defaults preserve existing preferences.

For a full kernel build, run the dual verifier with the new runtime's own
staged tree, both matching policy trial files and the archived R25T reference.
Pass the original R20 kernel with `--control-kernel`. Its pinned hash still applies.
The verifier checks the two archived display files against their digests
and the current display adapter against its own packaging rules.

## Panel and sensor axes

Face the glass with the front camera above and USB on the right. The portrait top is the short edge opposite USB. The original [R25T observations](r25-portrait.md) recorded USB down as upside down. The integrated image now sets `/product/display0/display-rotation` to 270° and `/chosen/display-boot-rotation` to 90°. Together they preserve the landscape boot frame. AssistiveTouch uses this portrait reference even without motion events.

The sensor hub already applies each chip mount. The earlier RF01 quarter turn was for a landscape frame without the panel mount. Pass the common axes through to acceleration, angular velocity, magnetic calibration and fusion. The table gives device poses reported by HID. Interface rotation uses the opposite convention for the two landscape names.

| Front camera | USB | Gravity | Device pose |
| --- | --- | --- | --- |
| Top | Right | −X | Landscape left |
| Right | Bottom | −Y | Portrait |
| Bottom | Left | +X | Landscape right |
| Left | Top | +Y | Upside down |

Rebuild both the kernel and the device tree. The packer checks the `sheng-motion-usb-down-v1` kernel stamp and both rotation words, including when reusing a saved EFI payload. Historical builds without the motion driver retain 90° and 270° respectively. Raw touch, GOP rotation, pixel density, compositor and panel timing are unchanged.

Run `python3 -B scripts/check-sheng-motion.py` and `python3 -B tests/dual/run_offline.py` for the host checks.

## Device acceptance

Earlier RF01 builds passed four-way rotation and rotation lock, audio controls, recording and one playback. The new mount still needs device verification. In Settings, unlock rotation and follow the four rows above. Check that locking holds the current view and unlocking follows the next pose. With the tablet flat, select Portrait and Upside Down in AssistiveTouch. The UI top should face away from USB and toward USB respectively. Check both landscape choices, corner taps and wake in portrait. Web motion, level and compass accuracy remain unconfirmed.
