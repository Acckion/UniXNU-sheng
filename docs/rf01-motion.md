# R26E tablet motion and audio

The RF01N integration retains the balanced R26 scheduler, mounted display geometry and fixed memory window. Build the dual payload with `--ui-review balanced` and pass both the display JSON with `--mount-tree` and the stock 24A446 J820AP IM4P with `--stock-tree`. The pinned QSH submodule provides sensor clients for the tablet transport. Display and audio defaults preserve existing preferences.

## Device acceptance

Earlier RF01 builds passed four-way rotation and rotation lock, audio controls, recording and one playback. The combined release needs device verification. Web motion, level and compass accuracy remain unconfirmed.
