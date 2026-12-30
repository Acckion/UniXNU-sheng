// SPDX-License-Identifier: BSD-2-Clause-Patent
};
int main(){(void)gActuatorCfg;
 for(unsigned fail=0;fail<=4;++fail) {
    Mock::reset(fail);
    auto *list=makeMicControlsArray(kSelectorSMic);
    if(!fail) {
      assert(list&&list->what=='m'&&list->count==1 && Mock::selCount==1 && Mock::readonlyFlag);
      assert(Mock::source==kSelectorIMic&&Mock::current==kSelectorIMic);
      list->release(); assert(Mock::allocs==4 && Mock::releases==4);
    } else assert(!list && Mock::allocs==4 && Mock::releases==3);
 }
 Mock::reset();Test h;
 uint32_t result=99;
 assert(h.setControlValue(kDataSourceControlID,kSelectorIMic,&result)==0 && result==kSelectorIMic);
 assert(h.setControlValue(kDataSourceControlID,kSelectorIMic,nullptr)==0);
 assert(h.setControlValue(kDataSourceControlID,kSelectorSMic,&result)==kIOReturnBadArgument);
 assert(h.setControlValue(kDataSourceControlID,0x696d6931,&result)==kIOReturnBadArgument);
 assert(h.setControlValue(0,kSelectorIMic,&result)==kIOReturnBadArgument);
 assert(!h.writes && h.selectorValue==kSelectorIMic && !Mock::allocs);
#ifdef PROBE
 assert(sheng_ioa2_path[1][1]==5 && sheng_ioa2_path[1][2]==5 && sheng_ioa2_path[1][3]==8);
#endif
 for(unsigned item=1;item<=4;++item) {
    gConfig=Board{};
    if(item==1)gConfig.endpoint_mask=7;
    if(item==2)gConfig.speaker_channels=2;
    if(item==3)gConfig.mic_channels=1;
    if(item==4)gConfig.mic_channels=2;
    for(unsigned fail=0;fail<=5;++fail){
        Mock::reset(fail);
        auto *list=makeMicControlsArray(kSelectorSMic);
        if(!fail){
            assert(list&&list->what=='m'&&list->count==1&&Mock::selCount==2&&!Mock::readonlyFlag);
            assert(Mock::source==kSelectorIMic&&Mock::current==kSelectorSMic);
            list->release();assert(Mock::allocs==5&&Mock::releases==5);
        } else assert(!list && Mock::allocs==5&&Mock::releases==4);
    }
 }
 std::puts("single imic: fixed source, stale and idempotent writes, allocation rollback, phone + multichannel guards PASS");
}
