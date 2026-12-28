// SPDX-License-Identifier: BSD-2-Clause-Patent
// Offline replay of NativeIOA2's 19.2/24 MHz ZTS behavior.
#include "NativeIOA2Core.h"
#include <stdio.h>
#include <assert.h>
#include <inttypes.h>
static void run(uint32_t n, uint32_t d, int legacy) {
 struct NativeIOA2Config c;
 native_ioa2_config_init_defaults(&c);
 if (legacy) {
  native_ioa2_config_set_slew_19_2mhz(&c);
 } else {
  const struct { uint32_t numer, denom; } tb = { n, d };
  #define cfg c
  #include "audio_gate.inc"
  #undef cfg
  assert(c.enable_zts_slew == (n == 625 && d == 12));
 }
 struct NativeIOA2Slew s = { c.enable_zts_slew, {c.zts_slew_cum_extra[0], c.zts_slew_cum_extra[1], c.zts_slew_cum_extra[2]} };
 struct NativeIOA2Timebase tb = {0};
 assert(native_ioa2_timebase_init(48000, n, d, &tb));
 struct NativeIOA2ClockState clock = {0};
 const uint64_t start = 3333;
 native_ioa2_clock_reset(&clock, start);
 printf("tb=%u/%u ticks/frame=%"PRIu64"/%"PRIu64" prior=%d slew=%u", n,d,tb.ticks_num,tb.ticks_den,legacy,s.enabled);
 const uint64_t r = NATIVE_IOA2_RING_FRAMES;
 for (uint64_t w=1; w<=4; w++) {
  uint64_t t = native_ioa2_slew_target_hw_frames(w, &s), sample=0, host=0;
  uint64_t h = start+native_ioa2_frames_to_ticks(t,&tb);
  assert(!native_ioa2_clock_tick(&clock,&tb,&s,h-1,&sample,&host));
  assert(native_ioa2_clock_tick(&clock,&tb,&s,h,&sample,&host));
  assert(sample==w*r && host==h);
  if (n==125 && !legacy) assert(t==w*r);
  printf(" %"PRIu64"f+%"PRIu64,t,t-w*r);
 }
 printf("\n");
 for (unsigned period = 48; period <= 384; period *= 2) {
   struct NativeIOA2ClockState dma={0};
   native_ioa2_clock_reset(&dma,start);
   unsigned reports=0;
   for(uint64_t pos = 0; pos <= 45*r; pos+=period) {
     uint64_t sample=0,host=0,now=start+native_ioa2_frames_to_ticks(pos,&tb);
     if (!native_ioa2_clock_on_dma_clamped(&dma,&tb,&s,pos,now,&sample,&host)) continue;
     ++reports;
     const uint64_t expected= native_ioa2_slew_target_hw_frames(reports,&s);
     assert(sample == reports*r);
     assert(host == start+native_ioa2_frames_to_ticks(expected,&tb));
     if (n==125 && !legacy) assert(sample==expected);
   }
   assert(reports>=43);
 }
 printf("PASS DMA 48/96/192/384 frame periods (45 ring lengths)\n");
}
int main(void){run(625,12,1);run(625,12,0);run(125,3,1);run(125,3,0);return 0;}
