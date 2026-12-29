// SPDX-License-Identifier: BSD-2-Clause-Patent
// The Python harness fills the three marked sites from checked upstream inputs.
#include "ShengFetchRegions.h"
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>
#include <random>
#define main upstream_main
#include "pm4_a740_test.cpp"
#undef main

#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
namespace coverage {
using BOOL = bool;
constexpr BOOL YES = true, NO = false;
struct Flags { unsigned flags; };
constexpr unsigned NM_V2_DRAW_BUNDLE_FB_FETCH_BARRIER = 1;
struct NMV2DeviceState { struct { unsigned chip_id; } _devInfo; };
struct MTLScissorRect { uint64_t x, y, width, height; };
struct Slots {
    MTLScissorRect scissors[1];
    ShengFetchRegions fetchRegions;
};
struct Step {
    MTLScissorRect sc;
    uint32_t reads = 0, writes = 1, scissors = 1;
    bool success = true;
};
enum class Gate { Tablet, NonIosClient, NoDevice, Unknown, OtherChip, NoColor, MRT, Depth,
                  DepthTex, StencilTex, Query, Resolve, SingleResolve, Array, ApiSamples,
                  HardwareSamples, Large, Tall, GL, Empty };
struct Mode {
    Gate kind = Gate::Tablet;
    uint32_t w = 3048, h = 2032;
};
struct Base {
    uint32_t _renderWidth, _renderHeight, _scissorCount;
    Slots storage{};
    Slots *_slots = &storage;
    struct Pipe { unsigned _fsFbFetchMask, _fsColorWriteMask; } pipe{};
    Pipe *_pipeline = &pipe;
    struct Pass { uint32_t color_count, has_depth_stencil, sample_count; } rp;
    unsigned derivedWidth, derivedHeight, passApiSampleCount, renderArrayLen, ssResolveCount, resolveMask;
    bool depth0Tex, stencil0Tex, visBuf, _passOpenGLModeEnabled, client, colorTextures[1];
    NMV2DeviceState device, *self;
    bool nm_v2_is_window_server_proc() const { return client; }
    NMV2DeviceState *nm_v2_cb_device_state(NMV2DeviceState *p) { return p; }
    void Settings(Mode m) {
        const auto k = m.kind;
        rp = {k == Gate::MRT ? 2u : 1u, k == Gate::Depth, k == Gate::HardwareSamples ? 4u : 1u};
        colorTextures[0] = k != Gate::NoColor;
        depth0Tex = k == Gate::DepthTex;
        stencil0Tex = k == Gate::StencilTex;
        visBuf = k == Gate::Query;
        resolveMask = k == Gate::Resolve;
        ssResolveCount = k == Gate::SingleResolve;
        renderArrayLen = k == Gate::Array ? 2u : 1u;
        passApiSampleCount = k == Gate::ApiSamples ? 4u : 1u;
        _passOpenGLModeEnabled = k == Gate::GL;
        client = k != Gate::NonIosClient;
        device._devInfo.chip_id = k == Gate::OtherChip ? NM_ADRENO750_CHIP_ID :
                                  k == Gate::Unknown ? 0u : NM_ADRENO740_CHIP_ID;
        self = k == Gate::NoDevice ? nullptr : &device;
        _renderWidth = derivedWidth = k == Gate::Large ? 4097u : k == Gate::Empty ? 0u : m.w;
        _renderHeight = derivedHeight = k == Gate::Tall ? 4097u : m.h;
    }
    void setup(Step s) {
        storage.scissors[0] = s.sc;
        _scissorCount = s.scissors;
        pipe = {s.reads,s.writes};
    }
};
/*ADAPTERS*/

// No packing or 32-bit aligned endpoint arithmetic in this reference.
// Keep an inclusive range of tile indices for each written rectangle.
struct Oracle {
    struct Box { uint64_t x0, y0, x1, y1; };
    std::vector<Box> dirty;
    unsigned mask = 0, capacity;
    uint64_t w, h;
    Oracle(const Base &b, unsigned n) : capacity(n), w(b._renderWidth), h(b._renderHeight) {}
    bool draw(Step d) {
        auto sc = d.sc;
        const uint64_t ex = std::min(sc.x + sc.width, w);
        const uint64_t ey = std::min(sc.y + sc.height, h);
        const Box all{0, 0, (w ? w-1 : 0)/64, (h ? h-1 : 0)/32};
        bool entire = d.scissors != 1 || sc.x >= ex || sc.y >= ey ||
                      (sc.x == 0 && sc.y == 0 && ex == w && ey == h);
        const Box s = entire ? all : Box{sc.x/64,sc.y/32,(ex-1)/64,(ey-1)/32};
        bool hit = false;
        if (mask & d.reads) {
            for (auto q : dirty)
                if (s.x0 <= q.x1 && q.x0 <= s.x1 && s.y0 <= q.y1 && q.y0 <= s.y1) hit = true;
        }
        if (!d.success) return hit;
        if (hit) { dirty.clear(); mask=0; }
        if (d.writes) {
            mask |= d.writes;
            if (entire) dirty.assign(1,all);
            else if (dirty.empty() || std::memcmp(&dirty.back(),&s,sizeof(s))) {
                if (dirty.size() == capacity) dirty.assign(1,all);
                else dirty.push_back(s);
            }
        }
        return hit;
    }
};

static void ranges() {
    ShengFetchRegions r{};
    r.begin(true);
    for (unsigned a = 0; a < 128; ++a) {
        for (unsigned b = a+1; b <= 128; ++b) {
            r.clear();
            r.written(false,{64*a,32*a,64*b,32*b});
            for (unsigned x = 0; x < 128; ++x) {
                const bool overlap = a <= x && x < b;
                assert(r.intersects(false,{64*x,0,64*x+64,4096}) == overlap);
                assert(r.intersects(false,{0,32*x,8192,32*x+32}) == overlap);
            }
        }
    }
    for (auto bad : {ShengFetchRegions::Rect{0,0,1,1}, {0,0,64,4097}, {0,0,8256,32},
                     {0,0,0,32}, {64,32,64,32}, {100,0,128,32}}) {
        r.begin(true);
        assert(r.intersects(false,bad));
        r.written(false,bad);
        assert(r.full);
    }
}

static uint64_t oracle() {
    std::mt19937 rng(0x7402022);
    uint64_t draws = 0;
    Old a{}; New b{};
    for (unsigned gate = 0; gate <= unsigned(Gate::Empty); ++gate) {
        for (unsigned i = 0; i < 480; ++i) {
            const Mode m{Gate(gate), i%2 ? 3048u:2032u,i%2 ? 2032u:3048u};
            a.begin(m); b.begin(m);
            assert(b.storage.fetchRegions.compact == (gate == 0));
            Oracle left(a,16), right(b,gate == 0 ? 64 : 16);
            Step prev{};
            for (unsigned j = 0; j < 112; ++j) {
                Step d{{rng()%m.w,rng()%m.h,1+rng()%125,1+rng()%93}};
                if (j >= 17+i%55) {
                    d.reads = static_cast<unsigned>(rng()%3);
                    d.writes = static_cast<unsigned>(rng()%4);
                    if (rng()%17 == 0) d.scissors = rng()%2 ? 0 : 2;
                    if (rng()%11 == 0) d = prev;
                    if (rng()%23 == 0) d.sc = {0,0,m.w,m.h};
                    if (rng()%19 == 0) d.success = false;
                    if (rng()%21 == 0) d.sc.width = 0;
                }
                prev=d;
                const bool old = a.draw(d), now = b.draw(d);
                assert(old == left.draw(d));
                assert(now == right.draw(d));
                if (gate) assert(old == now);
                ++draws;
            }
        }
    }
    return draws;
}

struct Metrics { uint32_t barriers, waits, clean, draws, dwords; };
template<class Encoder>
static Metrics render(uint32_t width, uint32_t height, bool sds, const std::vector<Step> &steps) {
    const uint64_t as_gen = 141;
    struct {bool gmem; uint32_t w,h; bool sds, ib2;} cfg{false,width,height,sds,false};
    const uint32_t sp_upd_reg = SP_UPDATE_CNTL(A7XX, .fs_state = true).reg;
    /*PIPELINE*/
    uint32_t barriers = 0;
    Encoder e{};
    e.begin({Gate::Tablet,width,height});
    for (const Step &d : steps) {
        assert(d.success && d.scissors == 1 && d.writes == 1);
        NmViewportScissorPayload vp{};
        vp.width = float(width); vp.height = float(height); vp.zfar = 1.f;
        vp.scissor_x = d.sc.x; vp.scissor_y = d.sc.y;
        vp.scissor_w = d.sc.width; vp.scissor_h = d.sc.height;
        vp.viewport_count = 1;
        auto v = cmd(NM_CMD_SET_VIEWPORT_SCISSOR,1u);
        v.payload_offset = push_pod(pl,vp); v.payload_bytes = sizeof(vp);
        cmds.push_back(v);
        if (d.reads) bind(fbA_off,fbA_sds,sds_fbA);
        else bind(norm_off,norm_sds,sds_norm);
        if (e.draw(d)) { fb_barrier(); ++barriers; }
        cmds.push_back(draw_cmd(1u));
    }
    (void)fbB_off;
    /*END_PASS*/
    Metrics out{barriers,0,0,0,uint32_t(batch.words.size())};
    const auto &seg = batch.segments[0];
    const uint32_t *words = batch.words.data()+seg.word_offset;
    for (unsigned i=0; i<seg.word_count;) {
        const uint32_t h=words[i];
        const bool four=(h>>28)==4;
        assert(four || (h>>28)==7);
        const uint32_t n = four ? h & 127u : h & 0x7fffu;
        assert(i+n+1 <= seg.word_count);
        if (!four) {
            const uint32_t op = (h>>16)&127;
            if (op == CP_WAIT_FOR_IDLE) ++out.waits;
            if (op == CP_DRAW_INDX_OFFSET) ++out.draws;
            if (op == CP_EVENT_WRITE7 && n && (words[i+1]&0xff) == CCU_CLEAN_COLOR) ++out.clean;
        }
        i += 1+n;
    }
    assert(out.draws == steps.size());
    return out;
}

static void check(const char *name, unsigned n, bool overlap, bool later, bool full) {
    unsigned oldbar=0, newbar=0, oldw=0, neww=0, oldc=0, newc=0, oldd=0, newd=0, draws=0;
    for (unsigned w : {3048u,2032u}) for (bool sds : {false,true}) {
        const unsigned h=w==3048 ? 2032:3048;
        std::vector<Step> trace;
        for (unsigned j=0; j<n; ++j) {
            trace.push_back({{(j%4)*96u+1,(j/4)*64u,64,38}});
        }
        if (full) trace.push_back({{0,0,w,h}});
        trace.push_back({{overlap ? 48u:1024u,1,72,41},1});
        if (later) trace.push_back({{2,1,31,28},1});
        Metrics a=render<Old>(w,h,sds,trace), b=render<New>(w,h,sds,trace);
        assert(a.draws==b.draws && a.draws==trace.size());
        if (n>16 && n<=64 && !overlap && !full && !later) {
            assert(a.barriers==1 && b.barriers==0);
            assert(a.waits==b.waits+1 && a.clean==b.clean+1 && a.dwords==b.dwords+6);
        } else if (later) {
            assert(a.barriers==1 && b.barriers==1);
            assert(a.waits==b.waits && a.clean==b.clean && a.dwords==b.dwords);
        } else {
            assert(a.barriers==b.barriers);
            assert(a.waits==b.waits && a.clean==b.clean && a.dwords==b.dwords);
        }
        oldbar+=a.barriers; newbar+=b.barriers;
        oldw+=a.waits; neww+=b.waits; oldc+=a.clean; newc+=b.clean;
        oldd+=a.dwords; newd+=b.dwords; draws+=a.draws;
    }
    std::printf("{\"case\":\"%s\",\"passes\":4,\"draws\":%u,\"barrier\":[%u,%u],"
                "\"wait\":[%u,%u],\"clean\":[%u,%u],\"dwords\":[%u,%u]}\n",
                name,draws,oldbar,newbar,oldw,neww,oldc,newc,oldd,newd);
}
} // namespace coverage
int main() {
    using namespace coverage;
    ranges();
    const auto draws = oracle();
    check("short", 16, false, false, false);
    check("first-extension", 17, false, false, false);
    check("separate", 32, false, false, false);
    check("last-extension", 64, false, false, false);
    check("overlap", 32, true, false, false);
    check("later", 32, false, true, false);
    check("saturated", 65, false, false, false);
    check("full", 32, false, false, true);
    std::printf("{\"done\":true,\"oracle_draws\":%llu,\"axis_probes\":2113536,"
                "\"inline_saved\":%zu,\"per_table\":%zu}\n", (unsigned long long)draws,
                sizeof(Old)-sizeof(New),sizeof(ShengFetchRegions));
    return 0;
}
