// SPDX-License-Identifier: BSD-2-Clause-Patent
// Directly exercise the same IbWriter instance methods as the A740 emitter.
#include "pm4_a740/ib_writer.hpp"
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string_view>
#include <thread>
#include <vector>

using namespace nm::pm4;
static void check(bool ok, int l) {
    if (!ok) { std::fprintf(stderr, "state check failed at %d\n", l); std::abort(); }
}
#define CHECK(v) check(static_cast<bool>(v), __LINE__)

struct Stats {
    unsigned pairs{}, hits{}, insufficient{}, ring{}, spilled{}, viewport{}, unsupported{};
};

static void open_writer(IbWriter& w, uint32_t chip, uint32_t limit, uint32_t* ring) {
    w.reset_scratch(chip, limit);
    if (ring) w.attach_direct_ring(ring, 1024u);
    CHECK(w.ensure_budget(1,0,0,NM_IB_SEG_CONTAINS_RENDER_PASS)==NM_EMIT_OK);
    CHECK(w.begin_pass(1u,true)==NM_EMIT_OK);
}

static void compare(Stats& result, unsigned w, unsigned h, bool explicit_vp, unsigned chip,
                    bool enabled, bool direct, unsigned left, bool closed=false) {
    constexpr unsigned limit = 1152;
    IbWriter a,b;
    alignas(64) std::array<uint32_t,1040> ra{},rb{};
    for (auto* o : {&a,&b}) {
        if (closed) continue;
        open_writer(*o, chip, limit, !direct?nullptr:(o==&a ? ra.data() : rb.data()));
        // Populate up to the selected capacity boundary, including odd offsets.
        unsigned pad=limit-left;
        const uint32_t data[126]={};
        while (pad) {
            unsigned n=std::min(127u,pad);
            if (pad==n+1) n--;
            CHECK(n>1);
            CHECK(o->emit_pkt4(0x8200u,data,n-1)==NM_EMIT_OK);
            pad-=n;
        }
        o->set_sysmem_mrt_dirty_mask(1u);
        o->set_sysmem_fast_chain(true,0x5u);
        o->clear_dirty_domains();
        o->mark_dirty(IbWriter::NM_DIRTY_UCHE_WRITE);
    }
    bool hit=false;
    const auto r0=emit_metal_default_dynamic_state(a,w,h,NM_DYN_RESET_ALL,explicit_vp);
    const auto r1=b.emit_sheng_defaults(w,h,explicit_vp,enabled?&hit:nullptr);
    CHECK(r0==r1 && a.word_count()==b.word_count());
    const bool match=enabled && !closed && chip==NM_ADRENO740_CHIP_ID && w && h &&
                     w<=16384u && h<=16384u && left>=(explicit_vp?39u:69u);
    if (match!=hit) {
        std::fprintf(stderr, "w=%u h=%u explicit=%u chip=%x budget=%u status=%d words=%u expected=%u hit=%u\n",
                     w,h,explicit_vp,chip,left,int(r0),a.word_count(),match,hit);
    }
    CHECK(match==hit);
    if (hit) CHECK(r0==NM_EMIT_OK);
    CHECK(a.is_direct_ring_active()==b.is_direct_ring_active());
    CHECK(a.direct_word_count()==b.direct_word_count());
    CHECK(a.dirty_domains()==b.dirty_domains() && a.barrier_wfi_done()==b.barrier_wfi_done());
    CHECK(a.sysmem_fast_chain()==b.sysmem_fast_chain());
    CHECK(a.sysmem_fast_gras_sc()==b.sysmem_fast_gras_sc());
    CHECK(a.sysmem_mrt_dirty_mask()==b.sysmem_mrt_dirty_mask());
    CHECK(a.last_pkt_was_wfi()==b.last_pkt_was_wfi());
    if (!closed && r0==NM_EMIT_OK) {
        CHECK(a.emit_a740_barrier(true,true,true)==b.emit_a740_barrier(true,true,true));
        CHECK(a.end_pass(1)==b.end_pass(1));
    }
    if (direct && !closed) {
        result.ring++;
        result.spilled+=!a.is_direct_ring_active();
        CHECK(a.direct_word_count()==b.direct_word_count());
        CHECK(std::equal(ra.begin(),ra.begin()+a.direct_word_count(),rb.begin()));
        for(size_t i=1024;i<ra.size();i++) CHECK(ra[i]==0 && rb[i]==0);
        a.spill_direct_to_vec();
        b.spill_direct_to_vec();
    }
    CHECK(a.scratch_words()==b.scratch_words());
    result.pairs++;
    result.hits+=hit;
    result.viewport+=hit&&!explicit_vp;
    result.insufficient+=r0==NM_EMIT_ERR_OUT_OF_CAPACITY;
    result.unsupported+=chip!=NM_ADRENO740_CHIP_ID;
}

static void regression() {
    // Cold initialization must remain safe when queues race on their first hit.
    std::atomic<unsigned> ready{0};
    std::array<Stats,8> workers{};
    std::vector<std::thread> pool;
    for (unsigned i=0;i<workers.size();++i) pool.emplace_back([&,i]{
        ready.fetch_add(1,std::memory_order_acq_rel);
        while (ready.load(std::memory_order_acquire)!=workers.size()) std::this_thread::yield();
        for (unsigned j=0;j<128;j++) {
            compare(workers[i], 1+((i+11)*73+j*139)%8192, 1+(j*41+i)%4096,
                    (i+j)&1,NM_ADRENO740_CHIP_ID,true,(j>>1)&1,130+(j*7)%800);
        }
    });
    for(auto& t:pool)t.join();
    unsigned concurrent=0;
    for(const auto& v:workers) { CHECK(v.pairs==128 && v.hits==128); concurrent+=v.hits; }
    Stats s;
    for (auto chip:{NM_ADRENO740_CHIP_ID,NM_ADRENO750_CHIP_ID})
    for (bool active:{false,true})
    for (bool ring:{false,true})
    for (bool vp:{false,true}) {
        for(unsigned dims[][2]={{0,0},{0,32},{1,1},{127,31},{3048,2032},{2032,3048},
                                 {1024,1024},{16384,16384},{16385,8},{16,16385}};
            auto& d:dims) {
            for(unsigned cut:{0u,1u,12u,27u,38u,39u,40u,68u,69u,70u,128u,180u,224u,1152u})
                compare(s,d[0],d[1],vp,chip,active,ring,cut);
        }
        compare(s,3048,2032,vp,chip,active,ring,1152u,true);
        for (unsigned cut=0;cut<=230;cut++) compare(s,3048,2032,vp,chip,active,ring,cut);
    }
    CHECK(s.hits && s.hits>s.viewport && s.insufficient && s.unsupported && s.spilled && s.ring>s.spilled);
    std::printf("{\"serial_pairs\":%u,\"hits\":%u,\"split\":%u,\"insufficient\":%u,"
                "\"ring\":%u,\"spill\":%u,\"a750\":%u,\"parallel_hits\":%u}\n",
                s.pairs,s.hits,s.viewport,s.insufficient,s.ring,s.spilled,s.unsupported,concurrent);
}

static double measure(bool cache, bool direct, unsigned loops) {
    // Reproduce only the ratio of explicit versus implicit viewports in the
    // R23P count. No traces, addresses, actual draws or GPU work are replayed.
    constexpr unsigned n=45;
    constexpr unsigned cap=4096;
    alignas(64) uint32_t ring[cap]{};
    IbWriter w;
    uint64_t total=0;
    auto start=std::chrono::steady_clock::now();
    for(unsigned k=0;k<loops;k++) {
        w.reset_scratch(NM_ADRENO740_CHIP_ID,cap);
        if(direct)w.attach_direct_ring(ring,cap);
        CHECK(w.ensure_budget(3200u,0,0,NM_IB_SEG_CONTAINS_RENDER_PASS)==NM_EMIT_OK);
        CHECK(w.begin_pass(1,true)==NM_EMIT_OK);
        for (unsigned j=0;j<n;j++) {
            const bool vp=(j*19u+k)%n<29u;
            const unsigned width=(j%4)?3048:256, height=(j%4)?2032:256;
            bool hit=false;
            NmEmitStatus rc=cache?w.emit_sheng_defaults(width,height,vp,&hit):
                emit_metal_default_dynamic_state(w,width,height,NM_DYN_RESET_ALL,vp);
            CHECK(rc==NM_EMIT_OK && hit==cache);
        }
        CHECK(w.end_pass(1)==NM_EMIT_OK);
        total+=w.word_count();
        CHECK(w.is_direct_ring_active()==direct);
    }
    auto end=std::chrono::steady_clock::now();
    CHECK(total==uint64_t(loops)*(39u*29u+69u*16u));
    return std::chrono::duration<double,std::nano>(end-start).count()/(loops*n);
}

int main(int argc,char** argv) {
    if (argc==1) {regression();return 0;}
    CHECK(argc==2 && std::string_view(argv[1])=="--bench");
    for (bool direct:{false,true}) {
        for(unsigned i=0;i<4;i++)(void)measure(i&1,direct,500);
        for(unsigned i=0;i<24;i++) {
            double a=measure(i&1,direct,3000);
            double b=measure(!(i&1),direct,3000);
            if(i&1)std::swap(a,b);
            std::printf("%u %u %.4f %.4f\n",unsigned(direct),i,a,b);
        }
    }
}
