#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <assert.h>
#import <string.h>
#import <sys/sysctl.h>
static const char *mockBuild="24A446";
static int mockedSysctl(const char *name,void *buf,size_t *len,void *input,size_t bytes) {
    assert(!strcmp(name,"kern.osversion") && !input && !bytes);
    if (!mockBuild) return -1;
    *len=strlen(mockBuild)+1; memcpy(buf,mockBuild,*len); return 0;
}
#define sysctlbyname mockedSysctl
#include "BacklightMode.m"
#undef sysctlbyname
@interface BKDisplayBrightnessController : NSObject
@property (nonatomic,strong) id lastKey, lastValue;
@property (nonatomic) NSUInteger calls;
-(void)setProperty:(id)value forKey:(id)key;
@end
@implementation BKDisplayBrightnessController
-(void)setProperty:(id)value forKey:(id)key {
    self.lastKey=key; self.lastValue=value; self.calls++;
}
@end
static NSString *const P=@"DisplayBrightnessFadePeriod", *const F=@"DisplayBrightnessFactorWithFade", *const D=@"DisplayBrightnessFactor", *const A=@"DisplayBrightnessFactorPending";
static unsigned total, translated;
static void put(BKDisplayBrightnessController *c, id key, id v, BOOL change) {
    unsigned long before=c.calls;
    [c setProperty:v forKey:key];
    assert(c.calls==before+1 && c.lastValue==v);
    if(change) assert([key isEqual:F] && [c.lastKey isEqual:D] && [v floatValue]==1.f);
    else assert(c.lastKey==key);
    total++;if(change)translated++;
}
static void off(BKDisplayBrightnessController *c){put(c,P,@(.185f),NO); put(c,F,@(0.f),NO);}
static void on(BKDisplayBrightnessController *c,BOOL change){put(c,P,@(.185f),NO);put(c,F,@(1.f),change);}
// Exercise the mode selection directly. This test process is not backboardd.
static long long receivedMode;
static unsigned starts;
static BOOL recordInit(id receiver, SEL command, long long mode) {
    assert(receiver && command == sel_registerName("initBLControl:"));
    starts++;
    receivedMode = mode;
    return mode == 1;
}
static void checkModes(void) {
    assert(!originalInit && !originalDisplayProperty);
    originalInit = recordInit;
    NSObject *control = [NSObject new];
    const long long modes[] = {-1, 0, 1, 2, 3, 4, 0x100000003LL};
    for (unsigned i = 0; i < sizeof(modes) / sizeof(*modes); i++) {
        long long expected = modes[i] == 3 ? 1 : modes[i];
        BOOL result = initBLControl(control, sel_registerName("initBLControl:"), modes[i]);
        assert(starts == i + 1 && receivedMode == expected && result == (expected == 1));
    }
    originalInit = NULL;
    printf("PASS %u initialization cases, only virtual mode mapped to physical\n", starts);
}
int main(void){
 @autoreleasepool {
    checkModes();
    BKDisplayBrightnessController *c=[BKDisplayBrightnessController new], *d=[BKDisplayBrightnessController new];
    assert(!strcmp(method_getTypeEncoding(class_getInstanceMethod(c.class,@selector(setProperty:forKey:))),"v32@0:8@16@24"));
    mockBuild=NULL; prepareDisplayRestore(); off(c);on(c,NO);
    mockBuild="24A447"; prepareDisplayRestore(); off(c);on(c,NO);
    mockBuild="24A446"; prepareDisplayRestore();
    on(c,NO);off(c);on(c,YES);on(c,NO);
    off(c);on(d,NO);on(c,NO);
    off(c);put(c,F,@(1.f),NO);on(c,NO);
    off(c);put(c,P,@(.5f),NO);put(c,F,@(1.f),NO);on(c,NO);
    off(c);put(c,P,@(.185f),NO);put(c,@"DisplayBrightness",@(.7f),NO);put(c,F,@(1.f),NO);
    for(id k in @[D,A]) { off(c);put(c,k,@(.5f),NO);on(c,NO); }
    for(id v in @[@(0.5f),@(0.99999f),@(2.f),@(-1.f),@(NAN),@(INFINITY),@YES,@(1),@(1.0),@"1",NSNull.null]){
       off(c);put(c,P,@(.185f),NO);put(c,F,v,NO);on(c,NO);
    }
    for(NSString *k in @[@"DisplayBrightness", @"DisplayInitialBrightness", @"BrightnessMinPhysicalWithFade", @"FreezeBrightness", @"ThermalMitigationLimitingBrightness", @"DisplayAutoBrightnessStatus", @"CoreBrightnessFeaturesDisabled"]){
       put(c,k,@(1.f),NO);put(c,k,@(0.f),NO);
    }
    off(c);put(c,P,@(.185f),NO);
    dispatch_semaphore_t done=dispatch_semaphore_create(0);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{put(c,F,@(1.f),NO);dispatch_semaphore_signal(done);});
    assert(!dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,2*NSEC_PER_SEC)));
    off(c);on(c,YES);
    assert(translated==2);
    printf("PASS %u host requests, %u paired full restore overrides, %u unchanged, values and dispatch count preserved\n",total,translated,total-translated);
 }
}
