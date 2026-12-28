/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#include "qbt_internal.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static uint64_t clock_ns;
static uint64_t timer(void *p) { (void)p; return clock_ns; }
static size_t sink(void *p, const uint8_t *b, size_t n) { (void)p; (void)b; return n; }
static const uint8_t inquiry[]={1,1,4,5,0x33,0x8b,0x9e,4,0};
static const uint8_t success[]={4,15,4,0,1,1,4};
static const uint8_t failure[]={4,15,4,12,1,1,4};
static const uint8_t finish[]={4,1,1,0};
static const uint8_t cancel[]={1,2,4,0};
static const uint8_t ext[]={1,0x41,0x20,8,1,0,1,1,40,0,30,0};
static const uint8_t legacy[]={1,0x0b,0x20,7,1,40,0,30,0,1,0};
static const uint8_t multi[]={1,0x41,0x20,13,1,0,5,1,40,0,30,0,0,40,0,30,0};
static const uint8_t acl[]={2,1,0,12,0,1,0x41,0x20,8,1,0,1,1,40,0,30,0};

static void setup(struct qbt *q) {
    memset(q,0,sizeof(*q));
    q->ops.now_ns=timer; q->ops.receive=sink; q->info.state=2;
    qbt_set_service(q,true); sheng_bt_scan_enable(q,true);
    clock_ns=10000000000ULL;
}
static void incoming(struct qbt *q,const uint8_t *bytes,unsigned len) {
    for (unsigned i=0;i<len;i++) assert(qbt_receive(q,bytes+i,1)==1);
}
static void outgoing(struct qbt *q,const uint8_t *bytes,unsigned len,int offset,unsigned value) {
    assert(!q->tx_length);
    q->tx_head=QBT_TX_CAPACITY-3;
    for(unsigned i=0;i<len;i++) assert(!qbt_transmit(q,bytes+i,1));
    assert(q->tx_length==len);
    for(unsigned i=0;i<len;i++)
        assert(q->tx[(q->tx_head+i)%QBT_TX_CAPACITY]==((int)i==offset ? value : bytes[i]));
    q->tx_head=q->tx_length=0;
}
#define RX(a) incoming(&q,a,sizeof(a))
#define KEEP(a) outgoing(&q,a,sizeof(a),-1,0)
#define PACE(a,k) outgoing(&q,a,sizeof(a),k,80)
int main(void) {
    struct qbt q; setup(&q);
    // The same parser sees fragmented H4 writes. No command or payload byte
    // may change, and completions must not be inferred from a queued request.
    static const uint8_t adv[]={1,0x39,0x20,6,1,1,3,0,0,0}, off[]={1,0x0a,0x20,1,0};
    static const uint8_t scan[]={1,0x0c,0x20,2,1,1}, stop[]={1,0x42,0x20,6,0,0,0,0,0,0};
    static const uint8_t data[]={1,0x37,0x20,7,1,3,1,3,0xa1,0xb2,0xc3};
    static const uint8_t params[19]={1,6,0x20,15};
    static const uint8_t ok[]={4,14,4,1,0x39,0x20,0}, err[]={4,14,4,1,0x37,0x20,12};
    static const uint8_t denied[]={4,15,4,17,1,0x42,0x20}, pending[]={4,15,4,0,1,6,0x20};
    KEEP(adv); KEEP(off); KEEP(scan); KEEP(stop); KEEP(data); KEEP(params); KEEP(acl);
    RX(ok); RX(err); RX(denied); RX(pending);
    uint32_t row[ShengBtBleWords];
    const uint32_t expected[]={1, 1,1,0,0, 1,0,1,17, 1,0,1,12, 1,0,0,0, 1,1};
    _Static_assert(sizeof row==sizeof expected,"BLE row");
    sheng_bt_ble_snapshot(&q,row);
    assert(!memcmp(row,expected,sizeof row));
    setup(&q);
    sheng_bt_ble_snapshot(&q,row);
    assert(row[0]==1);
    for(unsigned i=1;i<ShengBtBleWords;i++) assert(row[i]==0);
    // Apple's background extended-scan command: 30 ms in a 300 ms interval.
    static const uint8_t background[]={1,0x41,0x20,8,1,0,1,1,0xe0,1,48,0};
    KEEP(background);
    for (unsigned mode=0;mode<=2;mode+=2) {
        for (unsigned i=0;i<64;i++) {
            qbt_set_wifi_coex(&q,sheng_bt_manual_awdl_coex(mode,i&1u));
            assert(!q.wifi_coex && !q.coex_pending_len && !q.command_length);
            KEEP(background);
        }
    }
    qbt_set_wifi_coex(&q,sheng_bt_manual_awdl_coex(1,1));
    assert(q.wifi_coex && q.coex_pending_len==sizeof background && q.coex_pending[10]==16);
    qbt_set_wifi_coex(&q,sheng_bt_manual_awdl_coex(1,0));
    assert(!q.wifi_coex && !memcmp(q.coex_pending,background,sizeof background));
    setup(&q);
    KEEP(ext); KEEP(inquiry); KEEP(ext); RX(failure); KEEP(ext);
    KEEP(inquiry); RX(success); PACE(ext,8); PACE(legacy,5); KEEP(multi); KEEP(acl);
    assert(!memcmp(q.coex_saved_cmd,multi,sizeof multi));
    sheng_bt_scan_enable(&q,false); KEEP(ext); sheng_bt_scan_enable(&q,true);
    uint8_t copy[sizeof ext];
    for(unsigned i=0;i<5;i++){
        memcpy(copy,ext,sizeof copy);
        if(i==0)copy[7]=0;     // passive
        if(i==1)copy[5]=1;     // accept list
        if(i==2)copy[6]=4;     // coded only
        if(i==3)copy[10]=41;   // invalid window
        if(i==4)copy[8]=100;   // duty below one half
        KEEP(copy);
    }
    // Preserve the pinned Wi-Fi clamp and the pre-clamp restore buffer.
    q.wifi_coex=true;
    assert(!qbt_transmit(&q,ext,sizeof ext));
    assert(q.tx[8]==80 && q.tx[10]==16 && !memcmp(q.coex_saved_cmd,ext,sizeof ext));
    q.tx_length=0;q.wifi_coex=false;
    uint8_t result[18]={4,2,15,1};
    clock_ns+=438000000ULL; RX(result);clock_ns+=54000000ULL;RX(result);
    uint32_t stats[ShengBtScanWords];
    sheng_bt_scan_snapshot(&q,stats);
    assert(stats[0]==1 && stats[3]==2 && stats[4]==1 && stats[7]==1 && stats[8]==4);
    assert(stats[10]==2 && stats[11]==2 && stats[12]==1 && stats[13]==438 && stats[16]==2);
    RX(finish);KEEP(ext);KEEP(inquiry);RX(success);KEEP(cancel);KEEP(ext);
    KEEP(inquiry); RX(success); clock_ns+=5120000000ULL; KEEP(ext);
    KEEP(inquiry); RX(success); qbt_set_service(&q,false);qbt_set_service(&q,true);KEEP(ext);
    KEEP(inquiry); RX(success);
    const uint8_t bad[]={4,14,4,1,0x41,0x20,12};
    RX(bad); KEEP(ext);
    assert(q.tablet_scan.scan_error==1);
    // All splits, including a complete inquiry with the next frame in one write.
    for (unsigned at=0;at<=sizeof(ext);at++) {
        setup(&q); KEEP(inquiry); RX(success);
        if(at)assert(!qbt_transmit(&q,ext,at));
        if(at<sizeof(ext))assert(!qbt_transmit(&q,ext+at,sizeof(ext)-at));
        assert(q.tx_length==sizeof ext && q.tablet_scan.changed==1);
        assert(!memcmp(q.coex_saved_cmd,ext,sizeof ext));
    }
    setup(&q);
    uint8_t joined[sizeof(ext)+sizeof(inquiry)];
    memcpy(joined,inquiry,sizeof inquiry);memcpy(joined+sizeof inquiry,ext,sizeof ext);
    assert(!qbt_transmit(&q,joined,sizeof joined));
    assert(!q.tablet_scan.changed && !memcmp(q.tx,joined,sizeof joined));
    RX(success);
    unsigned cases=0;
    for (unsigned iv=1;iv<=321;iv++) for (unsigned win=0;win<=iv+1;win++) {
        uint8_t m[sizeof ext];memcpy(m,ext,sizeof m);
        m[8]=iv;m[9]=iv>>8;m[10]=win;m[11]=win>>8;
        unsigned want=(iv<=160 && win>=4 && win<=iv && 2*win>=iv) ? 2*iv : iv;
        sheng_bt_command(&q.tablet_scan,m+1,sizeof m-1,clock_ns,false);
        assert(sheng_bt_get16(m+8)==want && sheng_bt_get16(m+10)==win);
        assert(!memcmp(m,ext,8));++cases;
    }
    for(unsigned n=0;n<sizeof ext-1;n++) {
        memcpy(copy,ext,sizeof ext);
        sheng_bt_command(&q.tablet_scan,copy+1,n,clock_ns,false);
        assert(!memcmp(copy,ext,sizeof ext));
    }
    printf("PASS WCN7850 inquiry, fragmented H4, original coex, scan replies and %u interval/window pairs\n",cases);
    return 0;
}
