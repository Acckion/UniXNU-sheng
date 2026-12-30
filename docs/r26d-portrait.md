# R26D portrait composition on sheng

R26D is a private runtime build on the same kernel and device tree settings as [R26](r26-interaction.md). Use the existing 24A446 build with `SHENG_R25_UI=1 SHENG_R25_TEXTURES=1 SHENG_R26=1 SHENG_R26D=1`. Check the `portrait_probe` receipt and signed plugin digest. The boot tag alone (`dual-r26`) cannot identify a graphics change. Leave the earlier image and its addon together for rollback.

## Sampling change

The NativeMetal patches apply after the R26 patches on [19d7e70](https://github.com/UniXNU/NativeMetal/commit/19d7e705ad716b3659908a7bc2eb7536de0b65e0) under BSD-2-Clause-Patent. The normal pipeline remains available. Only the compositor can select the paired fragment program. Selection requires a known reversed root surface, the single logical 2032 by 3048 FP16 image in slot 3, compatible pipeline layouts, and an independent offscreen destination. The alternate program uses (1-v,u) for the normalized inverse sampling transform. Its coordinate queries and constant texel offsets use swapped axes and (-dy,dx) where required. Panel timing, scanout, thermal controls and CPU policy stay at R26.

- Resolve mixed inline samplers by their reflected descriptor indices.
- Accept bounded query and rim patterns and the two matching fixed fragment entry points. The fixed path checks specialization, nullable texture operations, sampler shape and final binding. Reject incomplete transforms as a unit.
- Avoid pointless pipeline variants for identical code. Keep the alternate cache key out of the ordinary program cache.
- Count a candidate pipeline, a selected draw and an emitted texture descriptor separately. Descriptor reuse makes their totals different. Command buffer split and rotation counters help check costs without reading pixels.

## Host validation

Run `tests/tablet-gpu/r26/run_nir.py <staged-NativeMetal> <tree>` with the locally built Mesa host archives, and `tests/tablet-gpu/r26_gate.py <staged-NativeMetal> <package-parent>` with the actual boot arguments. The tests use generated data. The latter runs a sanitizer build with isolated processes for positive and negative boot arguments.

The sheng build passed 197 Python tests and 14 isolated Objective-C processes including 100 state round trips per process. The NIR tests cover all pixel centers along the two logical axes, rejection cases, query swizzles, 289 offsets and generated A740 code. The host mock and AIR suites passed 60 and 66 cases. One earlier combined run failed in a UBWC retry assertion. Isolated runs and repeats on both R26 and R26D passed. Keep this as an intermittent host test observation.

Local 24A446 compiler comparison covered 156 QuartzCore entries, 58 RenderBox entries and 222 generated specializations. All 380 successful baseline ordinary binaries stayed byte-identical with matching paired layouts. The other 56 entries failed in both compilers under those inputs. The private binary changed for 14 QuartzCore entries and 142 specializations. Compilation alone does not establish which shaders run on the tablet. No platform binaries or extracted source data are included.

## Tablet observation

R26D was booted once from RAM with the permanent dual menu retained. Corners and most portrait blur appeared correct to the tester. A short sideways image still affected the wallpaper and icons at the App Library transition and the end of Notification Center expansion.

Through the aggregate ending at command buffer 5376, 14,733 relevant descriptor emissions had candidates and 14,430 used the paired program. The fixed family accounted for 13,084 of 13,387, leaving 303 original-program emissions. All 1,346 other emissions used their paired program. No directly counted rim or SDF emission occurred in that window. This does not attribute the visual changes to either shader family. The gap concentrates in a few intervals and does not count visible flashes. The precise destination type was unknown in this build. Confirm it before broadening unrelated paths. No controlled speed or energy claim is implied.
