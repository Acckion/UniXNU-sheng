// SPDX-License-Identifier: BSD-2-Clause-Patent
// The real upstream lambdas create the command records and PM4 streams.
#ifdef CANDIDATE
    ShengPassStats before{}, after{};
    assert(!sheng_pm4_compositor_snapshot(nullptr, true));
#endif
    for (a750 = 0; a750 <= 1; ++a750)
    for (route = 0; route <= 1; ++route)
    for (unsigned w : {256u, 512u, 1536u})
    for (auto fmt : {NM_FMT_BGRA8_UNORM, NM_FMT_RGBA16_FLOAT})
    for (auto layout : {NM_LAYOUT_LINEAR, NM_LAYOUT_UBWC_4})
    for (auto action : {NM_LOAD_ACTION_CLEAR, NM_LOAD_ACTION_LOAD})
    for (mode = 0; mode < 9; ++mode) {
        NmPm4PassEmitStats st{};
        auto execute = [&]() { return run_p21_case(w, w, fmt, layout, action, 2u, -1, st); };
#ifdef CANDIDATE
        assert(sheng_pm4_compositor_snapshot(&before, false));
        const auto control = execute();
        assert(sheng_pm4_compositor_snapshot(&after, true));
        assert(before.elided == after.elided && before.dropped == after.dropped);
        before = after;
#endif
        const auto words = execute();
        assert(st.sysmem_emitted + st.gmem_emitted == 1u);
#ifdef CANDIDATE
        assert(sheng_pm4_compositor_snapshot(&after, true));
        const bool sampled = st.sysmem_emitted && !a750;
        assert(after.sys == before.sys + sampled);
        assert(after.small + after.medium + after.large + after.panel == after.sys);
        assert(after.single == after.sys && after.pixels == before.pixels + (sampled ? w*w : 0));
        assert(after.elided - before.elided == (words != control));
        assert(after.ubwc - before.ubwc == (sampled && layout == NM_LAYOUT_UBWC_4));
        assert(after.fp16 - before.fp16 == (sampled && fmt == NM_FMT_RGBA16_FLOAT));
        assert(after.clear - before.clear == (sampled && action == NM_LOAD_ACTION_CLEAR));
        assert(after.load - before.load == (sampled && action == NM_LOAD_ACTION_LOAD));
        assert(after.store == after.sys && !after.dropped);
#endif
        std::printf("%x %x %x %x %x %x", mode, route, a750, unsigned(st.gmem_emitted),
                    unsigned(fmt), unsigned(layout));
        for (uint32_t word : words) std::printf(" %x", word);
        std::puts("");
    }
