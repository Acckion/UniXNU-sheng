// SPDX-License-Identifier: BSD-2-Clause-Patent
NativeIOA2Device *OSMetaClass::allocClassWithName(const char *name) {
    assert(!strcmp(name,"NativeIOA2Device"));
    return good() ? new NativeIOA2Device : nullptr;
}
static void replay(unsigned failure, unsigned permanent, unsigned attachFail, unsigned startFail) {
    assert(!objects && !devices && !attached);
    calls = fails = starts = streams = tick = 0;
    failAt = failure; drop = permanent; attachAt = attachFail; refuseStart = startFail;
    for (auto &r : sheng_ioa2_init) for (auto &v : r) v = 0;
    IOService provider; NativeIOA2Slew slew;
    NativeIOA2Device *out = nullptr, *in = nullptr;
    startShengPair(&provider, gConfig, slew, out, in);
    if (permanent || attachFail || startFail || rejectProperty) {
        assert(!in && (out != nullptr) == (startFail == 2));
        assert(starts == startFail);
        if (permanent) assert(sheng_ioa2_init[0][SAI_PREPARE] == 2 && !attached);
        if (rejectProperty) {
            const unsigned i = !strncmp(rejectProperty, "input ", 6);
            const auto *row = sheng_ioa2_init[i];
            assert(!starts && !attached && row[SAI_PREPARE] == 2 && row[SAI_MISSING] && !row[SAI_RECOVERED]);
            assert(row[SAI_STAGE] == SAI_PROPERTY_FAILED);
            if (strstr(rejectProperty, "streams")) assert(row[SAI_MISSING] == SAI_FORMAT);
        }
        if (attachFail) assert(sheng_ioa2_init[attachFail-1][SAI_STAGE] == SAI_ATTACH_FAILED);
        if (startFail) assert(sheng_ioa2_init[startFail-1][SAI_STAGE] == SAI_START_FAILED);
    } else {
        assert(out && in && starts == 2 && attached == 2 && objects == 0);
        assert(out->channels == 8 && in->channels == 4);
        assert(in->ringMem == &rings[2] && out->ringMem == &rings[0]);
        assert(fails == !!failure);
        assert(sheng_ioa2_init[0][SAI_RECOVERED]+sheng_ioa2_init[1][SAI_RECOVERED] == !!failure);
        for (auto *ep : {out, in}) {
            auto *s = initRow(ep->kind);
            assert(s[SAI_STAGE] == SAI_STARTED && s[SAI_CLIENT_IN] == 0);
            assert(s[SAI_PREPARED_MS] < sheng_ioa2_init[0][SAI_START_MS]);
            IOUserClient *client = nullptr;
            unsigned opts = 77; IOMemoryDescriptor *mem = nullptr;
            task = &provider; security = &opts; properties = nullptr; clientOut = &client;
            mapOptions = &opts; mapMem = &mem;
            for (int rc : {-3, -10, 0}) {
                expectRc = rc;
                assert(ep->newUserClient(task, security, 42, properties, clientOut) == rc);
                assert(ep->clientMemoryForType(89, mapOptions, mapMem) == rc);
                assert(!client && !mem && opts == 77);
            }
            for (auto n : {SAI_CLIENT_IN, SAI_MEMORY_IN}) {
                assert(s[n] == 3 && s[n+1] == 3 && s[n+2] == 1 && s[n+3] == uint32_t(-3));
            }
            assert(ep->getIOBufferForStream(2, &opts, &mem) == kIOReturnBadArgument);
            assert(ep->getIOBufferForStream(1, &opts, nullptr) == kIOReturnBadArgument);
            auto *saved = ep->ringMem; ep->ringMem = nullptr;
            assert(ep->getIOBufferForStream(1, &opts, &mem) == kIOReturnBadArgument);
            ep->ringMem = saved;
            assert(!mem && opts == 77 && s[SAI_STREAM_INVALID] == 7);
            assert(ep->getIOBufferForStream(1, &opts, &mem) == 0 && mem == saved && opts == 0);
            assert(mem->retains == 1);
            --mem->retains;
            assert(s[SAI_STREAM_IN] == 4 && s[SAI_STREAM_OK] == 1);
            assert(s[SAI_CLIENT_MS] && s[SAI_MEMORY_MS] && s[SAI_STREAM_MS]);
        }
        assert(streams == 2);
    }
    if (out) {out->detach(&provider); out->release();}
    if (in) {in->detach(&provider); in->release();}
    assert(!objects && !devices && !attached);
}
int main() {
    static_assert(sizeof(ShengAudioInitSnapshot) == 224);
    replay(0, 0, 0, 0);
    const unsigned points = calls;
    assert(points > 100);
    for (unsigned i = 1; i <= points; ++i) replay(i, 0, 0, 0);
    replay(0, 1, 0, 0);
    for (const char *key : {"device UID", "sample rate", "output latency", "input latency", "ptyp",
                            "custom property info", "output streams", "input streams", "controls"}) {
        rejectProperty = key;
        replay(0, 0, 0, 0);
    }
    rejectProperty = nullptr;
    for (unsigned which : {1u, 2u}) {replay(0, 0, which, 0); replay(0, 0, 0, which);}
    printf("PASS IOA2 startup: %u single faults, 9 persistent property failures, attach/start rollback, original client and memory results, invalid stream arguments\n", points);
}
