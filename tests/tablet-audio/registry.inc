// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
using IOReturn=int;
constexpr IOReturn kIOReturnSuccess=0,kIOReturnBadArgument=-1,kIOReturnUnsupported=-2;
constexpr uint32_t NATIVE_IOA2_EP_SPEAKER=1, NATIVE_IOA2_EP_MIC=4;
constexpr uint32_t NATIVE_IOA2_RATE=48000u, NATIVE_IOA2_RING_FRAMES=8192;
constexpr bool kOSBooleanTrue=true,kOSBooleanFalse=false;
struct Board {uint32_t endpoint_mask=5, speaker_channels=8, mic_channels=4, in_latency_frames{}, in_safety_frames{},out_latency_frames{},out_safety_frames{};} gConfig;
struct {uint32_t latency_frames{},safety_frames{};} gActuatorCfg;
struct NativeIOA2SharedState {uint32_t control_sets{},speaker_volume{},receiver_volume{};} st_;
NativeIOA2SharedState *currentState() {return &st_;}
volatile uint32_t sheng_ioa2_path[2][5] = {};
void incServiceCounter(unsigned i){assert(i==3);}
struct OSData {
    uint32_t port{};
    void release(){}
    static OSData *withBytes(const void *v,uint32_t len){
        static OSData data;assert(len==4); std::memcpy(&data.port,v,4);return &data;
    }
};

struct Mock {
    static inline unsigned allocs=0,releases=0,fail=0,selCount=0,source=0,current=0;
    static inline bool readonlyFlag=false;
    static void reset(unsigned error=0){
        allocs=releases=selCount=source=current=0;readonlyFlag=false;fail=error;
    }
    void release(){++releases;}
};
#define OSSafeReleaseNULL(o) do { if(o) {o->release();o=nullptr;} } while(0)
struct OSArray;
struct OSDictionary : Mock {
    bool setObject(const char *k,bool v) {if(!std::strcmp(k,"read only")) readonlyFlag=v;return true;}
    bool setObject(const char *,OSArray*){return true;}
    static OSDictionary *withCapacity(int) {
        static OSDictionary pool[20];
        ++allocs;assert(allocs<20);
        return allocs==fail?nullptr:pool+allocs;
    }
    uint32_t value{};
};
struct OSArray : Mock {
    char what{};
    unsigned count{};
    OSArray(char tag='c'): what(tag){}
    bool setObject(OSDictionary* d){++count;
        if(what=='s'){++selCount; if(count==1)source=d->value;}
        if(what=='m'){assert(count==1);current=d->value;}
        return true;
    }
    static OSArray *withCapacity(int){
        static OSArray pool[20]; ++allocs;assert(allocs<20);
        if(allocs==fail)return nullptr;
        pool[allocs]=OSArray((allocs==3&&gConfig.speaker_channels==8&&gConfig.endpoint_mask==5&&gConfig.mic_channels==4)||
                        (allocs==4&&!(gConfig.speaker_channels==8&&gConfig.endpoint_mask==5&&gConfig.mic_channels==4))?'s':'m');
        return pool+allocs;
    }
};
bool setU32(OSDictionary* o,const char *k,uint32_t v){if(!std::strcmp(k,"value"))o->value=v;return true;}
bool setStr(OSDictionary*,const char*,const char*){return true;}
OSArray *makeVolumeControlsArray(uint32_t){static OSArray array{'v'};return &array;}
OSArray *makeStreamsArray(uint32_t,uint32_t){static OSArray array{'s'};return &array;}
struct FakeBase {virtual IOReturn setControlValue(uint32_t,uint32_t,uint32_t*)=0;};
