// SPDX-License-Identifier: BSD-2-Clause-Patent
    nm_pm4_a740_set_a740_prefer_sysmem_1x_override(1);
    const bool optout = std::getenv("NATIVE_METAL_DISABLE_SHENG_STATE") != nullptr;
    (void)optout;
    uint32_t batches=0, hit=0, split=0, gmem=0, sys=0, other=0, big=0;
    const uint32_t dims[][2]={{64,64},{192,96},{256,256},{256,512},{1024,1024},
                              {1536,1536},{3048,2032},{2032,3048}};
    auto exercise = [&](unsigned width,unsigned height,unsigned fmt,unsigned layout,
                         unsigned load,unsigned draws) {
        NmPm4PassEmitStats st{};
        ShengPassStats before{},after{};
        if (!cold) assert(sheng_pm4_compositor_snapshot(&before,true));
        auto words=run_p21_case(width,height,fmt,layout,load,draws,-1,st);
        assert(!words.empty());
        if (cold) return;
        assert(sheng_pm4_compositor_snapshot(&after,true));
        if (bench) {
            // One result plus 64 warm and 400 timed borrowed submissions.
            constexpr unsigned calls = 1u + 64u + 400u;
            assert(!after.dropped && after.sys-before.sys == 45u*calls);
            assert(after.elided-before.elided == 29u*calls);
#ifdef STATE_REPLAY
            assert(after.timed_batches-before.timed_batches == calls);
            assert(after.replayed-before.replayed == (optout ? 0u : 45u*calls));
            assert(after.direct-before.direct == (optout ? 0u : 29u*calls));
#endif
            return;
        }
        assert((st.gmem_emitted+st.sysmem_emitted)==copies);
        const unsigned n=a750 ? 0u : static_cast<unsigned>(st.sysmem_emitted);
        assert(after.sys-before.sys==n && after.single-before.single==n);
        const unsigned large=(fmt==NM_FMT_RGBA16_FLOAT && width*height>1048576u)?n:0u;
        gmem+=st.gmem_emitted;
        sys+=n;
        other+=a750?copies:0;
        big+=large;
        ++batches;
#ifdef STATE_REPLAY
        assert(after.large_fp-before.large_fp==large);
        assert(after.big_load-before.big_load==(load==NM_LOAD_ACTION_LOAD?large:0));
        assert(after.big_clear-before.big_clear==(load==NM_LOAD_ACTION_CLEAR?large:0));
        assert(after.big_ubwc-before.big_ubwc==(layout==NM_LAYOUT_UBWC_4?large:0));
        assert(after.big_one-before.big_one==(draws==1u?large:0));
        assert(!after.dropped && after.big_feedback==0);
        assert(after.timed_batches-before.timed_batches==(n!=0));
        assert(after.elapsed_ns>=before.elapsed_ns);
        assert(after.timed_batches>=after.over_250us && after.over_250us>=after.over_1ms &&
               after.over_1ms>=after.over_3ms);
        assert(after.replayed-before.replayed==(optout?0:n));
        assert(after.direct-before.direct==(optout?0:after.elided-before.elided));
        hit+=after.replayed-before.replayed;
        split+=after.replayed-before.replayed-(after.direct-before.direct);
#endif
    };
    if (bench) {
        // A single serialized 45-pass batch. Unchanged draws and attachment
        // descriptors. This measures host encoding, not execution on a GPU.
        mode=1; route=0; copies=45; a750=0; tables=false;
        if (!std::strcmp(std::getenv("SHENG_BENCH"), "panel"))
            exercise(3048,2032,NM_FMT_RGBA16_FLOAT,NM_LAYOUT_UBWC_4,NM_LOAD_ACTION_CLEAR,1);
        else
            exercise(256,256,NM_FMT_RGBA16_FLOAT,NM_LAYOUT_UBWC_4,NM_LOAD_ACTION_LOAD,2);
        return 0;
    }
    // No compositor snapshot before this call. Cold startup must be identical.
    cold=true;
    exercise(3048,2032,NM_FMT_RGBA16_FLOAT,NM_LAYOUT_UBWC_4,NM_LOAD_ACTION_LOAD,2);
    cold=false;
    for(const auto& sz:dims)
    for(unsigned f:{NM_FMT_BGRA8_UNORM,NM_FMT_RGBA16_FLOAT})
    for(unsigned l:{NM_LAYOUT_UBWC_4,NM_LAYOUT_LINEAR})
    for(unsigned load:{NM_LOAD_ACTION_DONT_CARE,NM_LOAD_ACTION_LOAD,NM_LOAD_ACTION_CLEAR})
    for(unsigned count:{1u,8u})
    for(route=0;route<2;++route)
    for(a750=0;a750<2;++a750)
    for(mode=0;mode<9;++mode) {
        tables=((mode+load+sz[0]/64)%2)!=0;
        copies=1;
        exercise(sz[0],sz[1],f,l,load,count);
    }
    route=0; a750=0;
    for(unsigned n:{2u,3u,8u,16u,45u})
    for(unsigned a:{NM_LOAD_ACTION_DONT_CARE,NM_LOAD_ACTION_LOAD,NM_LOAD_ACTION_CLEAR})
    for(mode=0;mode<3;++mode) {
        copies=n;
        tables=false;
        exercise(256,256,NM_FMT_RGBA16_FLOAT,NM_LAYOUT_UBWC_4,a,3u);
    }
    assert(!std::fclose(packets));
    std::printf("%u %u %u %u %u %u %u\n",batches,sys,gmem,other,hit,split,big);
