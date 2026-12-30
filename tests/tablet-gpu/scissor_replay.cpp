// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host only. Serialize status and emitted words, including validation failures.
#include <cassert>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <vector>
#include "native_metal/command_batch.h"
#include "pm4_a740/ib_writer.hpp"

static uint32_t noise() {
    static uint32_t seed = 0x8a5b36c9;
    seed = seed * 1664525u + 1013904223u;
    return seed;
}
static NmViewportScissorPayload payload() {
    NmViewportScissorPayload p{};
    p.viewport_count = 1;
    p.width = 3048;
    p.height = 2032;
    p.zfar = 1;
    p.scissor_x = noise()%3000;
    p.scissor_y = noise()%2000;
    p.scissor_w = 1 + noise()%(3048-p.scissor_x);
    p.scissor_h = 1 + noise()%(2032-p.scissor_y);
    return p;
}
static void capture(FILE *file) {
    unsigned ok = 0, rejected = 0;
    for (unsigned i = 0; i < 65536; i++) {
        NmViewportScissorPayload p[2] = {payload(), payload()};
        uint32_t count=1;
        bool retained = true;
        switch ((i >> 3) % 22) {
        case 0: p[0].width = -3048; p[0].origin_x = 3048; break;
        case 1: p[0].height = 0; break;
        case 2: p[0].width = 0; break;
        case 3: p[0].zfar = std::numeric_limits<float>::quiet_NaN(); break;
        case 4: p[0].origin_y = std::numeric_limits<float>::infinity(); break;
        case 5: p[0].origin_x = p[0].width = std::numeric_limits<float>::max(); break;
        case 6: p[0].viewport_index = 1; break;
        case 7: p[0].viewport_index = 16; break;
        case 8: p[0].scissor_x = 0xffffffffu; break;
        case 9: p[0].scissor_h = 0xffffffffu; break;
        case 10: p[0].scissor_w = 0; break;
        case 11: p[0].scissor_y = 0xffffffffu; p[0].scissor_h = 0; break;
        case 12: p[0].scissor_w = 3049; break;
        case 13: p[0].scissor_h = 2033; break;
        case 14: p[0].scissor_w = 3048; p[0].scissor_x = 0; break;
        case 15: p[0].scissor_h = 2032; p[0].scissor_y = 0; break;
        case 16: p[0].flags |= NM_VIEWPORT_FLAG_DEPTH_CLIP_NEG1_TO_1; break;
        case 17: p[0].guardband_horz=500; p[0].guardband_vert=12; break;
        case 18: retained = false; break;
        case 19: count=2; p[1].viewport_index=1; break;
        case 20: p[0].znear=1; p[0].zfar=0; break;
        default: break;
        }
        nm::pm4::IbWriter w(nm::pm4::IbLimits{});
        assert(w.ensure_budget(256, 0, 0, NM_IB_SEG_CONTAINS_RENDER_PASS) == NM_EMIT_OK);
        assert(w.begin_pass(1, true) == NM_EMIT_OK);
        auto mark = w.word_count();
        auto st = nm::pm4::emit_viewports_scissors_state(w,p,count,3048,2032,retained);
        const uint32_t words=w.word_count() - mark;
        if (st == NM_EMIT_OK) {
            ++ok;
            if (retained && count == 1 && p[0].viewport_index==0) assert(words == 3);
        } else {
            ++rejected;
            assert(st == NM_EMIT_ERR_INVALID_ARGUMENT && words == 0);
        }
        const uint32_t header[] = {static_cast<uint32_t>(st),words};
        assert(fwrite(header,4,2,file)==2);
        if (words) assert(fwrite(w.scratch_words().data()+mark,4,words,file)==words);
    }
    assert(ok>35000 && rejected>15000);
    printf("cases=%u valid=%u rejected=%u\n",ok+rejected,ok,rejected);
}

static void bench() {
    std::vector<NmViewportScissorPayload> rect(2048);
    for (auto &p : rect) p=payload();
    uint64_t ns = 0;
    constexpr unsigned loops=800;
    for (unsigned round=0; round<loops; ++round) {
        nm::pm4::IbWriter w(nm::pm4::IbLimits{});
        w.reserve_words(8192);
        assert(w.ensure_budget(8192,0,0,NM_IB_SEG_CONTAINS_RENDER_PASS) == NM_EMIT_OK);
        assert(w.begin_pass(1, true) == NM_EMIT_OK);
        auto mark=w.word_count();
        auto start=std::chrono::steady_clock::now();
        for (auto &p : rect)
            assert(nm::pm4::emit_viewports_scissors_state(w,&p,1,3048,2032,true) == NM_EMIT_OK);
        auto end=std::chrono::steady_clock::now();
        assert(w.word_count()-mark == rect.size()*3);
        ns += std::chrono::duration_cast<std::chrono::nanoseconds>(end-start).count();
    }
    printf("%.5f\n",double(ns)/double(loops*rect.size()));
}
int main(int argc,char **argv) {
    if (argc==1) { bench();return 0; }
    FILE *f=fopen(argv[1],"wb");
    assert(f);
    capture(f);
    assert(fclose(f)==0);
}
