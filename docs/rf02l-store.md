# R26E native Store integration

The RF02L subset adds a single owner process, its library and launch job. System services retain authentication and authorization. See the [source and license record](../drivers/AppleAuthStore/NOTICE.md). The diagnostic reports availability and error categories only. The optional metadata client stays outside the boot payload.

The integrated archive has 71 files and 718 jobs in the launch cache. The 715 system jobs are retained. The original R26E graphics plugin and data seed are unchanged. The experimental directory writer and service overrides are excluded. The optional template layout tool never runs at boot.

Use the matching independent component output with `--store-stage` when verifying the dual image. Offline checks do not demonstrate Store browsing, downloads, account login or synchronization.
