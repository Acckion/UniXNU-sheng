// SPDX-License-Identifier: BSD-2-Clause-Patent
// The test runner supplies count_events and run_p21_case from the pinned host suite.
// These are synthetic PM4 packets in memory. Nothing is submitted to a GPU.
for (unsigned width : {768u, 1024u, 1280u, 2048u}) {
    for (unsigned draws : {6u, 11u, 12u, 16u, 32u}) {
        for (unsigned mode : {0u, 1u, 2u}) {
            NmPm4PassEmitStats st{};
            const auto layout = mode == 2 ? NM_LAYOUT_LINEAR : NM_LAYOUT_UBWC_4;
            const auto action = mode == 1 ? NM_LOAD_ACTION_LOAD : NM_LOAD_ACTION_CLEAR;
            const auto words = run_p21_case(width, width*3u/4u, NM_FMT_BGRA8_UNORM, layout, action,
                                            draws, -1, st);
            const unsigned events = count_events(words, static_cast<unsigned>(VSC_BINNING_START));
            assert(st.gmem_emitted + st.sysmem_emitted == 1);
            std::printf("%u %u %u %u %u\n", width, draws, mode, static_cast<unsigned>(st.gmem_emitted), events);
        }
    }
}
