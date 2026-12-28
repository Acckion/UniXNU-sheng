// SPDX-License-Identifier: BSD-2-Clause-Patent
    // Model two blanks followed by a content request. Device counters omit the per-frame type.
    {
        resetGlobals();
        IOWorkLoop wl;
        IOMemoryMap bootMap;
        IOTimerEventSource wt;
        NativeLegacyDisplay d;
        NativeLegacyDisplay::MultiLayerState ml{};
        StandbyState st;
        st.lock=IOLockAlloc();
        gState=&st;
        NativeDpuBackendOps ops{};
        ops.blank=testBlank;
        gDpuBackendOps=&ops;
        pStandbyMmioReady=sheng_display_standby_mmio_ready_fn;
        initActiveDisplay(d,wl,bootMap,wt);
        d.ml=&ml;
        d.directBoot=false;
        d.backendActive=true;
        d.displayAwakeConfirmed=true;
        d.directOn=true;
        bootMap.va=reinterpret_cast<uint64_t>(fakeBootPage);
        OriginalLegacySwapRequest q[4]{};
        const auto kick=[](OSObject *o,void *req,void*,void*,void*) -> IOReturn {
            auto *p=static_cast<NativeLegacyDisplay*>(o);
            assert(p->runTrueBlackHead(static_cast<OriginalLegacySwapRequest*>(req)));
            return kIOReturnSuccess;
        };
        auto issue=[&](unsigned i) {
            d.pendingReq=q+i;
            d.validated[0]=q+i;
            assert(d.publishValidationBlankIntent(true));
            assert(wl.runAction(kick,&d,q+i)==kIOReturnSuccess);
            if(d.finishTransferCalls.load()==i+1)d.pendingReq=nullptr;
            assert(native_legacy_panel_off==1 && gPanelBlanked);
        };
        issue(0);
        assert(d.finishTransferCalls.load()==1 && blankAccepted==1 && fills==1 && d.directBoot);
        issue(1);
        const auto onlyBlank=d.finishTransferCalls.load();
        assert(d.publishValidationBlankIntent(false));
        assert(!native_legacy_panel_off && !gPanelBlanked);
        if(d.pendingReq) {
            assert(wl.runAction(kick,&d,&q[1])==kIOReturnSuccess);
            for(unsigned n=0;n<2422 && d.wakePollArmed;++n) {
                const unsigned count=d.kickCalls.load();
                d.wakePollTick();
                if(d.kickCalls.load()>count)assert(wl.runAction(kick,&d,&q[1])==kIOReturnSuccess);
            }
        }
        std::printf("R9I host replay: after duplicate=%u prepared=%u fills=%u accepted=%u retired=%u poll=%u wait_worker=%u\n",
            onlyBlank,prepares,fills,blankAccepted,d.finishTransferCalls.load(),wt.setCalls.load(),gWaitAwakeCalls.load());
        assert(blankAccepted==d.finishTransferCalls.load());
#if defined(SHENG_IPADOS27_LOGICAL_BLANK)
        assert(onlyBlank==2 && prepares==2 && blankAccepted==2 && wt.setCalls.load()==0);
        assert(!d.standbyRequested && !gPhysicalStandbyOff && d.displayMmioReady());
        assert(sheng_battery_panel_epoch==2);
        // A failed backend submission must never release the pending head.
        rejectBlank=true;
        issue(2);
        assert(d.finishTransferCalls.load()==2 && submits==3 && blankAccepted==2);
        rejectBlank=false;
        assert(wl.runAction(kick,&d,q+2)==kIOReturnSuccess);
        assert(d.finishTransferCalls.load()==3 && blankAccepted==3 && sheng_battery_panel_epoch==3);
        d.pendingReq=nullptr;
        // Physical PM-off and system sleep must never issue new DPU writes.
        assert(d.setPowerState(0,nullptr)==kIOReturnSuccess && d.panelPowerOff && gPhysicalStandbyOff);
        gSystemSleeping=1;
        assert(wl.runAction(kick,&d,q+3)==kIOReturnSuccess);
        assert(d.finishTransferCalls.load()==3 && blankAccepted==3 && sheng_battery_panel_epoch==3);
        gSystemSleeping=0;
        // Independent control: physical PM happened between black frames. The
        // subsequent PM-on stays logically black until the next content intent.
        assert(d.setPowerState(1,nullptr)==kIOReturnSuccess && !d.panelPowerOff && gPhysicalStandbyOff);
        d.pendingReq=q+3;
        d.validated[0]=q+3;
        assert(d.publishValidationBlankIntent(false));
        const auto beforeWait=gWaitAwakeCalls.load();
        assert(wl.runAction(kick,&d,q+3)==kIOReturnSuccess);
        waitCallIdle(d.pmWakeCall);
        if(!gPhysicalStandbyOff)assert(wl.runAction(kick,&d,q+3)==kIOReturnSuccess);
        std::printf("Hardware-PM interleave: wake_workers=%u accepted_extra=%u retired_extra=%u\n",
            gWaitAwakeCalls.load()-beforeWait,blankAccepted-3,d.finishTransferCalls.load()-3);
#if defined(TEST_RECOVERY)
        assert(gWaitAwakeCalls.load()==beforeWait+1 && !gPhysicalStandbyOff);
        assert(blankAccepted==4 && d.finishTransferCalls.load()==4);
#else
        assert(gWaitAwakeCalls.load()==beforeWait && gPhysicalStandbyOff);
        assert(blankAccepted==3 && d.finishTransferCalls.load()==3);
#endif
        // Rejected logical-only cases must not mutate the battery epoch.
        for (unsigned mode: {1u,2u,3u}) {
            st.mode=mode; assert(!sheng_display_note_logical_blank());
        }
        st.mode=0;
        for(bool *v: {&st.wantOff,&st.inSystemSleep,&st.clocksGated}) {
            *v=true;assert(!sheng_display_note_logical_blank());*v=false;
        }
        st.active=false;assert(!sheng_display_note_logical_blank());st.active=true;
        st.state=2;assert(!sheng_display_note_logical_blank());st.state=SHENG_DISP_STATE_AWAKE;
        gMmioReady=0;assert(!sheng_display_note_logical_blank());gMmioReady=1;
        gStandbyWaitNeeded=1;assert(!sheng_display_note_logical_blank());gStandbyWaitNeeded=0;
        gSystemSleeping=1;assert(!sheng_display_note_logical_blank());gSystemSleeping=0;
        gState=nullptr;assert(!sheng_display_note_logical_blank());
        assert(sheng_battery_panel_epoch==3);
#else
        (void)sheng_battery_panel_epoch; (void)gStandbyWaitNeeded;
        assert(onlyBlank==1 && blankAccepted==1 && d.finishTransferCalls.load()==1);
        assert(wt.setCalls.load()>=2422 && prepares>=2422 && gPhysicalStandbyOff);
        assert(gWaitAwakeCalls.load()==0);
#endif
        d.ml=nullptr;
        d.pendingReq=nullptr;
        d.backendActive=false;
        d.stop(nullptr);
        gState=nullptr;gDpuBackendOps=nullptr;
        IOLockFree(st.lock);
    }
