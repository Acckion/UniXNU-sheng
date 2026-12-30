# Portrait transitions on sheng, R26E

## Tested behavior

The tester reported correct corners on [R26D](r26d-portrait.md) with a brief landscape image, including the icons, while entering App Library and at the end of pulling down Notification Center. The same observer confirmed both transitions looked correct on R26E in portrait on a Xiaomi Pad 6S Pro running 24A446. No extra home screen relayout or wallpaper changes were needed. This was a temporary boot through the existing dual-boot menu. These observations cover the two requested transitions. Other animation paths and the second portrait orientation were not separately exercised on R26E.

## Boundary and scope

The fixed fragment program reads a reversed, logical 2032 by 3048 FP16 framebuffer through a normalized sampler. R26D used the area and long edge of the temporary destination to decide whether to correct those source coordinates. A synthetic pass with an unchanged source and pipeline lost its correction when its attachment grew from 2048 by 3024 to 2048 by 3025. R26E instrumentation observed a 3072 by 2048 destination while SpringBoard reported a 1016 by 1524 point portrait window.

R26E adds a branch for these independent offscreen targets up to the panel axes rounded to a multiple of 64 pixels (2048 and 3072). The source sampling transform stays the same as in R26D. Exact native-size targets in both orders remain excluded. The branch requires the fixed fragment family, slot 3, a single reflected sampler mask of 1, a single-level unrotated destination, a valid render rectangle and no resolve or extra color attachment. It excludes memoryless textures, IOSurface targets, views, missing backing, overlapping address ranges and token aliases with the sampled root or its physical view. Destination state is captured under its own lock after the existing source packing operation returns. The viewport and scissor only categorize the operation. They do not independently trigger a switch. No extra frame copy or rendering pass is requested.

## Evidence

The following are counter intervals selected around the observations. Their workloads and lengths differ. A draw may reuse a descriptor. One command buffer can include several draws and does not identify a displayed frame.

| Metric | R26D | R26E |
| --- | ---: | ---: |
| Counter endpoints | 2560–3840 | 512–1536 |
| Common observations | 6 | 5 |
| Relevant texture descriptor emissions | 3242 | 5827 |
| Paired program bound | 3002 | 5827 |
| Original program bound | 240 | 0 |
| New branch draw selections | unavailable | 100 |
| New branch descriptor emissions | unavailable | 100 |

The R26E interval contains 5506 fixed and 321 other descriptor emissions. All 100 additional draw selections were for landscape-shaped targets covering the panel dimensions. The most recently observed size was 3072 by 2048. Earlier R26D counters did not encode individual destination dimensions. We cannot assign every old fallback to an exact geometry or to a visible flash.

The new `fsedge` and `fsdrop` numeric streams share the compositor reporting interval. The WH fields are last-observed sizes and can be older than the current interval. The high 16 bits encode width and the low 16 bits encode height. Zero indicates no measurement. Rejection categories account for actual unpaired fixed descriptors. A shader with a paired program available can still use its original program. The reader checks monotonic counters, matching submission endpoints and conservation of draw and emission totals independently.

## Reproduction and rollback

Use the pinned NativeMetal 19d7e70 input with the [R26](r26-interaction.md) and R26D patch steps. Add `SHENG_R26E=1` to the R26D build environment for the new step. The release verifier checks the ordered patch list, plugin markers, loadable payload and runtime receipt. R26, R26D and R26E share the `dual-r26` boot tag. Identify the image by the plugin digest and confirm both new streams before assigning measurements to R26E.

For a clean comparison use the original R26D build with `SHENG_R26E=0` or its saved image and matching addon. The measured kernel and shader pack match between D and E. Of 68 entries in the combined runtime, only the Metal program, its build manifest and signature resource list changed. The controller firmware, wireless services, display setup and thermal policy were preserved. The test is about visual correctness. No matched speed or power comparison was performed.

Host checks include `tests/tablet-gpu/r26_gate.py` using the packed kernel arguments. It exercises 5106 destination sizes in both axis orders combined plus alias, invalid format, sampler, viewport, clip, resource, mode and state changes. Use `scripts/sheng/sheng_r26_review.py R26E portrait <numeric-log>` on one portrait interval with common endpoints. The USB workload reader takes the same label. Private firmware, photos, raw diagnostics, signing data and device identifiers stay outside the repository.
