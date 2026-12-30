// Fixture omits planar IOSurface getters; strong zero/null fallbacks keep static arm64e links free of chained-fixup imports.
extern "C" uint64_t native_legacy_surface_plane_offset(OSObject *,uint32_t) {return 0;}
extern "C" uint64_t native_legacy_surface_plane_stride(OSObject *,uint32_t) {return 0;}
extern "C" uint64_t native_legacy_surface_plane_width(OSObject *,uint32_t) {return 0;}
extern "C" uint64_t native_legacy_surface_plane_height(OSObject *,uint32_t) {return 0;}
extern "C" uint64_t native_legacy_surface_plane_element(OSObject *,uint32_t) {return 0;}
extern "C" uint64_t native_legacy_surface_plane_size(OSObject *,uint32_t) {return 0;}
extern "C" OSObject *native_legacy_surface_copy_value(OSObject *,const char *,uint32_t *) {return nullptr;}
