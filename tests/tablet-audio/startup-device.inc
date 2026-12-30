// SPDX-License-Identifier: BSD-2-Clause-Patent
static const char *rejectProperty;
struct NativeIOA2Device final : IOAudio2Device {
    EndpointKind kind = EndpointKind::Speaker;
    uint32_t channels = 0, selectorValue = kSelectorIMic, volumeValue = 100;
    IOBufferMemoryDescriptor *ringMem = nullptr;
    const char *manufacturerOverride = nullptr;
    bool mounted = false, *clockLock = nullptr;
    NativeIOA2Device() { ++devices; }
    ~NativeIOA2Device() override { assert(!mounted); --devices; }
    void release() { delete this; }
    bool init() { return good(); }
    void configureEndpoint(EndpointKind k, IOBufferMemoryDescriptor *mem, uint32_t ch,
                           const char *mfg, const NativeIOA2Slew &) {
        kind = k; ringMem = mem; channels = ch; manufacturerOverride = mfg;
    }
    void pathFlag(unsigned mask) { assert(mask == 1); }
    void writeEngineStatus(int, uint64_t, int, bool) {}
    template<class... T> bool setProperty(const char *key, T...) {
        assert(!mounted && starts == 0);
        if (rejectProperty && !std::strcmp(key, rejectProperty)) return false;
        return good();
    }
    bool attach(IOService *) {
        assert(clockLock && !mounted && starts == 0 && devices == 2 && !objects);
        if (attached + 1 == attachAt) return false;
        mounted = true; ++attached; return true;
    }
    void detach(IOService *) { assert(mounted); mounted = false; --attached; }
