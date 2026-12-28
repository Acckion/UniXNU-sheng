/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Exercise the actual board-staged protocol engine without a radio. */
#include "nw_awdl_proto.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    struct nw_awdl_proto p;
    const uint8_t local[6] = {2,0,0,0,0,1};
    assert(!nw_awdl_proto_init(&p,local,0));
    nw_awdl_proto_set_enabled(&p,true,NW_AWDL_OPER_MODE_AUTO,0);
    assert(!p.custom_chanseq && p.idle_chanseq[0]==44 && p.idle_chanseq[2]==149);
    for (unsigned i=0; i<16; ++i) {
        nw_awdl_proto_set_country(&p,"CN");
        assert(!p.custom_chanseq && nw_awdl_proto_master_channel(&p)==149);
        for (unsigned slot=0; slot<16; ++slot) {
            bool low = slot==0 || slot==8;
            unsigned ch = low ? 6 : 149;
            assert(p.idle_chanseq[slot]==((low || slot==2 || slot==10) ? ch : 0));
            assert(p.active_chanseq[slot]==ch);
        }
        nw_awdl_proto_set_enabled(&p,false,NW_AWDL_OPER_MODE_OFF,10+i*2);
        nw_awdl_proto_set_enabled(&p,true,NW_AWDL_OPER_MODE_AUTO,11+i*2);
        assert(nw_awdl_proto_slot_freq_mhz(&p,0,50)==NW_AWDL_SOCIAL_CH_6_MHZ);
        nw_awdl_proto_set_country(&p,"DE");
        assert(!p.custom_chanseq && nw_awdl_proto_master_channel(&p)==44);
        assert(p.idle_chanseq[0]==44 && p.idle_chanseq[2]==44 && p.idle_chanseq[8]==6);
        for (unsigned slot=0; slot<16; ++slot)
            assert(p.active_chanseq[slot]==(slot==8 ? 6 : 44));
    }
    // A valid explicit sequence on a common channel retains its priority.
    const uint16_t requested[16]={NW_AWDL_SOCIAL_CH_6_MHZ};
    assert(!nw_awdl_proto_set_chanseq_mhz(&p,requested,16));
    uint8_t saved[16];
    memcpy(saved,p.idle_chanseq,sizeof saved);
    nw_awdl_proto_set_country(&p,"CN");
    assert(p.custom_chanseq && !memcmp(saved,p.idle_chanseq,sizeof saved));
    puts("PASS tablet AWDL country refresh, 16 restarts, CN and DE defaults, explicit channels");
}
