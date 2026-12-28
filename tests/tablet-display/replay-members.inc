// SPDX-License-Identifier: BSD-2-Clause-Patent
    int shownSlot=0, scanBlank=0;
    uint64_t lastConfirmedLatchUs=0;
    void getDisplayDimensions(uint32_t *x,uint32_t *y){*x=16;*y=16;}
    void noteScanTaken(const OriginalLegacySwapRequest*,const void*){}
    void note(int event,int,const OriginalLegacySwapRequest*){assert(event==8);}
    void stat(int event){assert(event==8);}
    void mlSyncValidatedStateLocked(){}
    bool runTrueBlackHead(const OriginalLegacySwapRequest *request){
#include "black.inc"
    }
