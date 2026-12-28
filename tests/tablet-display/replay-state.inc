// SPDX-License-Identifier: BSD-2-Clause-Patent
// Model the locked sheng standby fields consulted by the actual mode-0 hook.
#include "state.inc"
struct StandbyState {
    IOLock *lock = nullptr;
    bool active = true, inSystemSleep = false, clocksGated = false, wantOff = false;
    unsigned mode = SHENG_DISP_MODE_OFF, state = SHENG_DISP_STATE_AWAKE;
};
static uint32_t gStandbyWaitNeeded = 0, gMmioReady = 1, sheng_battery_panel_epoch = 0;
static StandbyState *volatile gState = nullptr;
#include "board.inc"
static uint32_t fakeBootPage[16*16];
struct PE_Video {
    uint64_t v_baseAddr=0x100000;
    unsigned v_width = 16, v_height = 16, v_depth = 32, v_rotate = 0, v_rowBytes = 64;
};
static unsigned prepares=0, fills=0, submits=0, blankAccepted=0;
static bool rejectBlank = false;
static bool testBlank(void*,bool blankOn) {
    assert(blankOn && !gSystemSleeping && gMmioReady && gMmioReadyReturn.load());
    ++submits;
    for (uint32_t px:fakeBootPage)assert(px==0xff000000U);
    if (rejectBlank)return false;
    ++blankAccepted;
    return true;
}
static bool PE_current_console(PE_Video *){return false;}
#include "NativeLegacyRequest.h"
static bool native_legacy_prepare_scanout(){++prepares;return true;}
static int countFill(volatile void *dst,uint64_t len,uint64_t stride,unsigned w,unsigned h,uint32_t px){
    assert(dst==fakeBootPage && stride==w*4 && len>=uint64_t(stride)*h && w==16 && h==16);
    ++fills;
    return native_legacy_fill_pixels(dst,len,stride,w,h,px);
}
#define native_legacy_fill_pixels countFill
static void native_legacy_frame_observed(int,int,int,int,int,int){}
static uint64_t native_legacy_direct[12] = {};
