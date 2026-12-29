// SPDX-License-Identifier: BSD-2-Clause-Patent
    // A740 iPadOS prefers SYSMEM for persistent 1x surfaces. The host
    // build would otherwise use the desktop default.
    nm_pm4_a740_set_a740_prefer_sysmem_1x_override(1);
    unsigned w, h, draws, fmt, layout, load, active;
    while (std::scanf("%u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u",
                      &w, &h, &box_x, &box_y, &box_w, &box_h,
                      &draws, &mode, &pattern, &prims, &route, &a750,
                      &tables, &fmt, &layout, &load) == 16) {
        if (std::scanf("%u", &active) != 1) return 2;
        NmPm4PassEmitStats st{};
        ShengPassStats before{}, after{};
        auto snapshot=[&](ShengPassStats *p) {
#ifdef CANDIDATE
            return sheng_pm4_compositor_snapshot(p, active != 2, active == 1);
#else
            return sheng_pm4_compositor_snapshot(p, active != 2);
#endif
        };
        assert(snapshot(&before));
        const auto words = run_p21_case(w, h, fmt ? NM_FMT_BGRA8_UNORM : NM_FMT_RGBA16_FLOAT,
                layout ? NM_LAYOUT_UBWC_4 : NM_LAYOUT_LINEAR,
                load ? NM_LOAD_ACTION_CLEAR : NM_LOAD_ACTION_LOAD, draws, -1, st);
        assert(snapshot(&after));
        assert(after.dropped == 0u && st.sysmem_emitted + st.gmem_emitted == 1u);
        std::printf("%u %u %u %u %u %u ", unsigned(st.gmem_emitted), unsigned(words.size()),
            count_events(words, CCU_CLEAN_COLOR), count_pkt7(words, CP_WAIT_FOR_IDLE),
            count_pkt7(words, CP_DRAW_INDX_OFFSET), unsigned(after.elided-before.elided));
#ifdef CANDIDATE
        for (const auto x : {after.linear-before.linear, after.fetch-before.fetch,
                after.planned-before.planned, after.bounded-before.bounded,
                after.reads-before.reads, after.barriers-before.barriers,
                after.offered-before.offered, after.kept-before.kept,
                after.tiles-before.tiles, after.saved-before.saved, after.scissors-before.scissors}) {
            std::printf("%llu ", (unsigned long long)x);
        }
#else
        std::printf("0 0 0 0 0 0 0 0 0 0 0 ");
#endif
        for (uint32_t word:words) std::printf("%x ", word);
        std::puts("");
    }
