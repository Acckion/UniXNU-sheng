// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host-only fixtures. No system network interface, driver or address is accessed.
#include <cassert>
#include <cerrno>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#define XNU_TARGET_OS_IOS 1
#undef __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__
#define __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ 270000
#include "target.inc"
#include "WifiAwdlCore.h"
static_assert(SHENG_TABLET_AWDL_27 == 1);
#define SHENG_TABLET_WIFI_27 1
#define SIOCSA80211 0x802869c8UL
#define SIOCGA80211 0xc02869c9UL
#define SHENG_AWDL_SIOCSA80211 SIOCSA80211
#define SHENG_AWDL_SIOCGA80211 SIOCGA80211
using UInt32 = uint32_t;
#ifndef __APPLE__
using user_addr_t = uintptr_t;
#endif
using IOOptionBits = unsigned;
using io_user_reference_t = uint64_t;
using OSAsyncReference64 = io_user_reference_t[8];
using task_t = void *;
using IOReturn = int;
using errno_t = int;
using clock_sec_t = uint64_t;
using clock_usec_t = uint32_t;
enum { kIOReturnSuccess, kIOReturnNotPrivileged, kIOReturnBadArgument, kIOReturnVMError,
       kIOReturnNotReady, kIOReturnNoMemory, kIOReturnUnsupported, kIOReturnError,
       kIOClientPrivilegeAdministrator, kIOUserNotifyOptionCanDrop, kIODirectionInOut,
       kIOMemoryKernelUserShared, kIOMapReadOnly, kOSAsyncRef64Count=8, MACH_PORT_NULL=0,
       kernel_task=0, page_size=16384 };
enum { SIOCGIFMEDIA=1, SIOCSIFFLAGS, SIOCSIFMTU, SIOCADDMULTI, SIOCDELMULTI, SIOCSIFADDR,
       SIOCDIFADDR, SIOCSIFMEDIA, IFNET_INIT_CURRENT_VERSION, IFNET_INIT_LEGACY, IFNET_INIT_NX_NOAUTO,
       IFNET_FAMILY_ETHERNET, IFNET_SUBFAMILY_WIFI, IFT_ETHER, IFM_IEEE80211, IFM_AUTO,
       KEV_VENDOR_APPLE, KEV_NETWORK_CLASS, KEV_DL_SUBCLASS, KEV_DL_LINK_ON, KEV_DL_LINK_OFF,
       AF_LINK, DLT_EN10MB, MBUF_DONTWAIT, IFF_UP=1, IFF_RUNNING=2, IFF_BROADCAST=4, IFF_SIMPLEX=8,
       IFF_MULTICAST=16, IFM_AVALID=1, IFM_ACTIVE=2, IFEF_LOCALNET_PRIVATE=1<<17,
       IFEF_IPV6_ND6ALT=1<<18, IFEF_RESTRICTED_RECV=1<<19, IFEF_AWDL=1<<20, IFEF_NOACKPRI=1<<21 };
enum Failure { None, Lock, State, Init, Property, Attach, Start, Allocate, Mtu, Flags, Header, Address,
               Private, Publish, Descriptor };
static Failure fail;
static int option=-1, locks, dataBlocks, objects, refs, registrations, allocated, asyncReleased, sends;
static int inputPackets, outputPackets, tapsIn, tapsOut, coex, quiesces, configurations;
static bool admin, enabled;
static unsigned availability, lastAvailable, customSchedules;
static const char *region = "CN";
static const nw_wifi_awdl_events *callbacks;
static uint8_t gMac[6]={2,0,0,0,0,1}, secondary[6];
static bool PE_parse_boot_argn(const char *key, unsigned *v, size_t n) {
  assert(!strcmp(key, "awdl") && n==sizeof(*v)); if (option<0) return false; *v=option; return true;
}
static bool kauth_cred_get() { return admin; }
static bool kauth_cred_issuser(bool current) { return current; }
static void clock_get_calendar_microtime(clock_sec_t *s, clock_usec_t *us) { *s=1; *us=1234; }
static void native_wifi_logf(int, const char *, ...) {}
static void log(int, const char *, ...) {}
struct IOLock { bool held=false; };
static IOLock *IOLockAlloc() { if (fail==Lock) return nullptr; ++locks; return new IOLock; }
static void IOLockLock(IOLock *l) { assert(!l->held); l->held=true; }
static void IOLockUnlock(IOLock *l) { assert(l->held); l->held=false; }
static void IOLockFree(IOLock *l) { assert(!l->held); --locks; delete l; }
static void *IOMallocData(size_t n) { if (fail==State) return nullptr; ++dataBlocks; return malloc(n); }
static void IOFreeData(void *p, size_t) { assert(p); free(p); --dataBlocks; }
static int copyin(user_addr_t src,void *dst,size_t n) { memcpy(dst,reinterpret_cast<void *>(src),n); return 0; }
static int copyout(const void *src,user_addr_t dst,size_t n) { memcpy(reinterpret_cast<void *>(dst),src,n); return 0; }
static void sheng_wifi_wake() {}
static void (*sheng_bt_set_awdl_coex)(int)=[](int active){coex=active;};
void nw_wifi_awdl_set_events(const nw_wifi_awdl_events *ops) { assert(ops && !callbacks); callbacks=ops; }
int nw_wifi_awdl_configure(int active,uint32_t,const uint8_t *mac) {
  assert(!memcmp(secondary,mac,6)); enabled=active; ++configurations; return 0;
}
static nw_wifi_awdl_status simulated{};
static uint32_t publishedRow[22], attempts, snapshots;
void nw_wifi_awdl_status_get(nw_wifi_awdl_status *st) { ++snapshots; *st=simulated; st->enabled=enabled; }
void nw_wifi_awdl_sleep_quiesce() {
  enabled=false; ++quiesces;
  if (callbacks) callbacks->bt_coex_changed(0);
}
int nw_wifi_awdl_set_chanseq(const uint16_t *,size_t) { ++customSchedules; return 0; }
int nw_wifi_awdl_set_service_tlvs(const uint8_t *,size_t) { return 0; }
int nw_wifi_awdl_tx_action(const uint8_t *,uint32_t,const uint8_t *,size_t) { return 0; }
int nw_wifi_awdl_tx(const uint8_t *,size_t n) { assert(enabled && n>=14 && n<=1514); ++outputPackets; return 0; }
int nw_wifi_bss_count() { return 0; }
int nw_wifi_bss_get(int,nw_bss_info *) { return -1; }
void nw_wifi_country_get(char cc[3]) { memcpy(cc,region,3); }

#define OSDeclareDefaultStructors(T)
#define OSDefineMetaClassAndStructors(T,B)
#define APPLE_KEXT_OVERRIDE
#define OSTypeAlloc(T) new T
#define OSSafeReleaseNULL(v) do { if (v) (v)->release(); (v)=nullptr; } while(false)
struct OSObject {
  int count=1;
  OSObject() { ++objects; ++refs; }
  virtual ~OSObject() { refs-=count; --objects; }
  void retain(){ ++count; ++refs; }
  void release(){ --refs; if (!--count) { free(); delete this; } }
  virtual void free() {}
};
struct IOMemoryDescriptor : OSObject {
  std::vector<uint8_t> data;
  size_t getLength() const { return data.size(); }
  void *getBytesNoCopy(){ return data.data(); }
  int prepare(){return 0;}
  void complete(){}
  size_t readBytes(size_t o,void *p,size_t n){assert(o+n<=data.size());memcpy(p,data.data()+o,n);return n;}
  size_t writeBytes(size_t o,const void *p,size_t n){assert(o+n<=data.size());memcpy(data.data()+o,p,n);return n;}
};
struct IOBufferMemoryDescriptor : IOMemoryDescriptor {
  static IOBufferMemoryDescriptor *inTaskWithOptions(int,IOOptionBits,size_t n,int size) {
    assert(size==16384); if (fail==Descriptor) return nullptr;
    auto *b=new IOBufferMemoryDescriptor; b->data.resize(n); return b;
  }
};
struct OSDictionary {};
struct IOExternalMethodDispatch {};
struct IOExternalMethodArguments {
  io_user_reference_t *asyncReference;
  int asyncWakePort;
  uint32_t asyncReferenceCount;
  void *structureInput, *structureOutput;
  uint32_t structureInputSize, structureOutputSize, structureOutputDescriptorSize;
  IOMemoryDescriptor *structureInputDescriptor, *structureOutputDescriptor;
};
struct IOService;
static IOService *published;
struct IOService : OSObject {
  void setName(const char *) {}
  bool setProperty(const char *key,uint32_t *row,size_t n) {
    assert(this==published && !strcmp(key,"ShengAWDL") && n==sizeof publishedRow);
    ++attempts;
    if (fail==Property) return false;
    memcpy(publishedRow,row,n);
    return true;
  }
  template<typename... Args> bool setProperty(const char *,Args...) { return fail!=Property; }
  bool init(){ return fail!=Init; }
  bool attach(IOService *){ return fail!=Attach; }
  bool start(IOService *){ return fail!=Start; }
  void stop(IOService *){}
  void detach(IOService *){}
  void terminate(){}
  void registerService(){ assert(callbacks && !published); published=this; retain(); ++registrations; }
};
struct IO80211Interface : IOService {};
struct IO80211Controller : IOService {};
struct IOUserClient : IOService {
  bool initWithTask(task_t,void *,UInt32){ return true; }
  static int clientHasPrivilege(void *security,int privilege) {
    assert(privilege==kIOClientPrivilegeAdministrator);
    return security==&admin && admin ? kIOReturnSuccess : kIOReturnNotPrivileged;
  }
  void releaseAsyncReference64(OSAsyncReference64){ ++asyncReleased; }
  void sendAsyncResult64WithOptions(OSAsyncReference64,int,void *,int,int){ ++sends; }
};
struct ifmediareq { int ifm_current,ifm_mask,ifm_status,ifm_active,ifm_count; };
struct ifreq { int ifr_mtu; };
struct net_event_data { int if_family,if_unit; char if_name[16]; };
struct kev_msg { uint32_t vendor_code,kev_class,kev_subclass,event_code; struct {size_t data_length; void *data_ptr;} dv[2]; };
static int sheng_kev_post(kev_msg *m) { assert(m->kev_class==KEV_NETWORK_CLASS); return 0; }
static void checkAvailability(const void *data, size_t length, uint32_t active) {
  assert(data && length==248 && active<=1);
  uint32_t expected[62]={1u,active ? 0x20u : 0u,active};
  assert(!memcmp(data,expected,sizeof expected));
}
static int sheng_awdl_kev_post(kev_msg *m) {
  assert(m->kev_class==6);
  if (m->event_code==55u) {
    assert(m->dv[1].data_length==248 && m->dv[1].data_ptr);
    memcpy(&lastAvailable,static_cast<const uint8_t *>(m->dv[1].data_ptr)+8,4);
    checkAvailability(m->dv[1].data_ptr,m->dv[1].data_length,lastAvailable);
    ++availability;
  }
  return 0;
}
struct sockaddr_dl { uint8_t sdl_len,sdl_family,sdl_type,sdl_alen; uint16_t sdl_index; uint8_t addr[6]; };
#define LLADDR(p) ((p)->addr)
struct sockaddr;
struct Interface { unsigned mtu=1500, flags=0, priv=0; };
using ifnet_t=Interface *;
static Interface station;
static ifnet_t gIf=&station;
struct Frame { size_t length=0, begin=0; uint8_t data[1536]{}; };
using mbuf_t=Frame *;
static constexpr int ether_demux=1,ether_add_proto=2,ether_del_proto=3,ether_check_multi=4,ether_frameout=5,if_event_stub=6;
struct ifnet_init_eparams {
  int ver,len,flags,unit,family,subfamily,type,demux,add_proto,del_proto,check_multi,framer,event,broadcast_len;
  const char *name; const uint8_t *broadcast_addr;
  int (*output)(ifnet_t,mbuf_t);
  int (*ioctl)(ifnet_t,unsigned long,void *);
};
static ifnet_init_eparams params;
static int ifnet_allocate_extended(ifnet_init_eparams *p,ifnet_t *out) {
  assert(!strcmp(p->name,"awdl") && p->unit==0 && p->type==IFT_ETHER && p->subfamily==IFNET_SUBFAMILY_WIFI);
  if (fail==Allocate) return ENOMEM; params=*p; *out=new Interface; ++allocated; return 0;
}
static int ifnet_set_mtu(ifnet_t i,unsigned n) { assert(i!=gIf); i->mtu=n; return fail==Mtu ? EINVAL : 0; }
static int ifnet_set_flags(ifnet_t i,unsigned flags,unsigned mask) {
  assert(i!=gIf); i->flags=(i->flags&~mask)|flags; return fail==Flags ? EINVAL : 0;
}
static unsigned ifnet_flags(ifnet_t i) { return i->flags; }
static int ifnet_set_hdrlen(ifnet_t,unsigned n){assert(n==14); return fail==Header ? EINVAL : 0;}
static int ifnet_set_addrlen(ifnet_t,unsigned n){assert(n==6); return fail==Address ? EINVAL : 0;}
static int ifnet_set_eflags(ifnet_t i,unsigned flags,unsigned mask) {
  assert(flags==0x3e0000 && mask==flags); i->priv=flags; return fail==Private ? EINVAL : 0;
}
static int ifnet_attach(ifnet_t i,sockaddr_dl *a) {
  assert(i!=gIf && !memcmp(secondary,a->addr,6) && i->priv==0x3e0000);
  assert(!callbacks && !published); return fail==Publish ? EBUSY : 0;
}
static int ifnet_index(ifnet_t){ return 2; }
static void ifnet_release(ifnet_t i){ assert(i!=gIf); --allocated; delete i; }
static int ifnet_notice_node_presence(ifnet_t,sockaddr *,int,int,int,uint8_t *){ return 0; }
static int ifnet_notice_node_absence(ifnet_t,sockaddr *){ return 0; }
static void ifnet_stat_increment_out(ifnet_t,int,uint32_t,int){}
static void ifnet_stat_increment_in(ifnet_t,int,uint32_t,int){}
static int bpf_attach(ifnet_t,int,int,void *,void *) {return 0;}
static void bpf_tap_in(ifnet_t,int,mbuf_t,void *,int){ ++tapsIn; }
static void bpf_tap_out(ifnet_t,int,mbuf_t,void *,int){ ++tapsOut; }
static int mbuf_allocpacket(int,size_t n,unsigned *,mbuf_t *out){ assert(n<=1536);*out=new Frame;return 0; }
static void mbuf_freem(mbuf_t m){ delete m; }
static mbuf_t mbuf_next(mbuf_t){ return nullptr; }
static size_t mbuf_maxlen(mbuf_t m){return sizeof m->data;}
static size_t mbuf_leadingspace(mbuf_t m){return m->begin;}
static uint8_t *mbuf_datastart(mbuf_t m){return m->data;}
static uint8_t *mbuf_data(mbuf_t m){return m->data+m->begin;}
static void mbuf_setdata(mbuf_t m,uint8_t *p,size_t){m->begin=p-m->data;}
static void mbuf_setlen(mbuf_t m,size_t n){m->length=n;}
static void mbuf_pkthdr_setlen(mbuf_t m,size_t n){m->length=n;}
static void mbuf_pkthdr_setrcvif(mbuf_t,ifnet_t){}
static void mbuf_pkthdr_setheader(mbuf_t,void *){}
static size_t mbuf_pkthdr_len(mbuf_t m){return m->length;}
static int mbuf_copydata(mbuf_t m,int,size_t n,void *p){ assert(n<=m->length); memcpy(p,mbuf_data(m),n);return 0;}
static void mbuf_adj(mbuf_t m,size_t n){assert(n<=m->length);m->begin+=n;m->length-=n;}
static int ifnet_input(ifnet_t i,mbuf_t m,void *){assert(i!=gIf); ++inputPackets; mbuf_freem(m);return 0;}

struct apple80211req {char name[16]; int32_t req_type,req_val; uint32_t req_len,req_kernel; user_addr_t req_data;};
extern "C" void sheng_wifi_awdl_start(const uint8_t *);
extern "C" void sheng_wifi_awdl_interface_power(int);
#include "awdl-station.inc"
#include "ShengWifiAwdl.inc"
#include "awdl-glue.inc"

#include "awdl-answer.inc"
static int stationCaps(apple80211req &rq) {
  struct { uint8_t raw[32]; } out;
  memset(out.raw,0xcc,sizeof out.raw);
#include "awdl-caps.inc"
}

static int checkCaps() {
  static_assert(SHENG_WIFI_CAPS_BYTES==12 && SHENG_AWDL_CAPS_BYTES==23);
  uint8_t expected[23]{};
  sheng_wifi_caps_fill(expected);
  if (tabletAwdlReady()) expected[4]|=1;
  assert(!(expected[9]&1));
  for (unsigned kernel=0;kernel<=1;++kernel) {
    for (uint32_t room=0;room<=32;++room) {
      uint8_t guarded[34];
      memset(guarded,0xa5,sizeof guarded);
      apple80211req rq{};
      rq.req_kernel=kernel; rq.req_len=room;
      assert(stationCaps(rq)==EINVAL && rq.req_len==room);
      rq.req_data=reinterpret_cast<user_addr_t>(guarded+1);
      const uint32_t length=tabletAwdlReady() && room>=23 ? 23u : 12u;
      assert(!stationCaps(rq) && rq.req_len==length);
      const uint32_t copied=room<length ? room : length;
      assert(!memcmp(guarded+1,expected,copied) && guarded[0]==0xa5);
      for (unsigned i=copied+1;i<sizeof guarded;++i) assert(guarded[i]==0xa5);
    }
  }
  return 0;
}

static int syncRequest(int active) {
  uint32_t sync[]={1,0,static_cast<uint32_t>(active)};
  apple80211req_awdl rq{};
  rq.req_type=SHENG_A80211_AWDL_SYNC_ENABLED;
  rq.req_len=sizeof sync;
  rq.req_data=reinterpret_cast<user_addr_t>(sync);
  return params.ioctl(gAwdlIf,SIOCSA80211,&rq);
}

static void checkIdle() {
  assert(!tabletAwdlReady() && !gAwdlStarted && !gAwdlProvider && !gAwdlPending && !gAwdlIf);
  assert(!callbacks && !registrations && !configurations && !allocated);
  tabletAwdlReport({});
  assert(!attempts && !snapshots && !gAwdlPublished);
  assert(!locks && !dataBlocks && objects==1 && refs==1 && !checkCaps());
  assert(gIf==&station && station.mtu==1500 && !station.priv);
  apple80211req rq{};
  assert(tabletVirtualRequest(rq)==EOPNOTSUPP);
}

int main() {
  {
    IO80211Controller controller;
    sheng_awdl_derive_mac(gMac,secondary);
    assert(memcmp(gMac,secondary,6) && (secondary[0]&3)==2);
    for(int opt: {-1,0,2,3,99}) { option=opt; tabletAwdlStart(&controller); checkIdle(); }
    option=1;
    gIf=nullptr; tabletAwdlStart(&controller); gIf=&station; checkIdle();
    tabletAwdlStart(nullptr); checkIdle();
    gMac[0]=1; tabletAwdlStart(&controller); checkIdle(); gMac[0]=2;
    for(int failure=Lock;failure<=Publish;++failure) {
      fail=static_cast<Failure>(failure);
      tabletAwdlStart(&controller);
      checkIdle();
    }
    fail=None;
    sheng_wifi_awdl_radio_power(0);
    tabletAwdlStart(&controller);
    tabletAwdlStart(&controller);
    assert(registrations==1 && tabletAwdlReady() && gAwdlStarted && !gAwdlLink && !checkCaps());
    assert(gAwdlIf && gAwdlIf!=gIf && callbacks && !enabled && !configurations);
    assert(gAwdlIf->priv==0x3e0000 && !memcmp(secondary,gAwdlState->mac,6));
    assert(availability==1 && !lastAvailable);
    auto *p2p=static_cast<IO80211P2PInterface *>(published);
    IOUserClient *raw=nullptr;
    assert(p2p->newUserClient(nullptr,&admin,0,nullptr,&raw)==kIOReturnNotPrivileged && !raw);
    assert(syncRequest(1)==EPERM && !enabled);
    admin=true;
    assert(syncRequest(1)==ENETDOWN && !enabled);
    sheng_wifi_awdl_panel_power(0); sheng_wifi_awdl_panel_power(1);
    assert(syncRequest(1)==ENETDOWN && !enabled);
    sheng_wifi_awdl_radio_power(1);
    assert(!enabled && !configurations && availability==2 && lastAvailable);
    assert(p2p->newUserClient(nullptr,&admin,1,nullptr,&raw)==kIOReturnUnsupported && !raw);
    assert(!p2p->newUserClient(nullptr,&admin,0,nullptr,&raw) && raw);
    auto *uc=static_cast<IO80211APIUserClient *>(raw);
    IOExternalMethodArguments args{};
    auto method=[&](unsigned s){return uc->externalMethod(s,&args,nullptr,nullptr,nullptr);};
    assert(method(42)==kIOReturnUnsupported && method(0)==kIOReturnBadArgument);
    fail=Descriptor;
    assert(method(3)==kIOReturnNoMemory && !gAwdlEventPipeClients); fail=None;
    assert(!method(3) && gAwdlEventPipeClients==uc);
    OSAsyncReference64 async{1};
    args.asyncReference=async; args.asyncWakePort=1; args.asyncReferenceCount=9;
    assert(method(2)==kIOReturnBadArgument);
    args.asyncReferenceCount=1;
    assert(!method(2) && !method(2) && asyncReleased==1);
    IOOptionBits map=0;
    IOMemoryDescriptor *ring=nullptr,*state=nullptr;
    assert(!uc->clientMemoryForType(1,&map,&ring) && map==kIOMapReadOnly);
    assert(!uc->clientMemoryForType(2,&map,&state) && !map);
    assert(ring->getLength()==SHENG_AWDL_IOUC_RING_BYTES && state->getLength()==SHENG_AWDL_IOUC_STATE_BYTES);
    assert(!sends && !enabled);
    auto *cursor=static_cast<sheng_awdl_iouc_ring_state *>(state->getBytesNoCopy());
    cursor->read_offset=3;
    sheng_ethernet_awdl_post_event(19,nullptr,0);
    assert(!cursor->write_offset && !sends);
    cursor->read_offset=0;
    sheng_ethernet_awdl_post_event(19,nullptr,0);
    const auto *event=static_cast<sheng_awdl_iouc_event_meta *>(ring->getBytesNoCopy());
    assert(cursor->write_offset==sizeof(*event) && sends==1 && event->event_code==19 && !strcmp(event->ifname,"awdl0"));
    // A platform sleep with the station left powered must still suspend AWDL.
    auto checkTransition=[&](unsigned on) {
      uint32_t offset=cursor->write_offset;
      unsigned before=availability;
      sheng_wifi_awdl_platform_power(on);
      sheng_wifi_awdl_platform_power(on);
      assert(availability==before+1 && lastAvailable==on);
      auto *base=static_cast<const uint8_t *>(ring->getBytesNoCopy());
      unsigned seen=0;
      while (offset<cursor->write_offset) {
        sheng_awdl_iouc_event_meta meta;
        memcpy(&meta,base+offset,sizeof meta);
        offset+=sizeof meta;
        if (meta.event_code==55u) {
          assert(!strcmp(meta.ifname,"awdl0") && meta.padding==0);
          checkAvailability(base+offset,meta.payload_length,on);
          ++seen;
        }
        offset+=meta.payload_length+meta.padding;
      }
      assert(seen==1 && offset==cursor->write_offset);
    };
    checkTransition(0); checkTransition(1);
    std::vector<uint8_t> input(0x3c30);
    args.structureInput=input.data(); args.structureInputSize=input.size();
    auto set=[&](size_t pos,uint32_t val){memcpy(input.data()+pos,&val,4);};
    set(0,SIOCSA80211); set(0x3c08+16,SHENG_A80211_AWDL_SYNC_ENABLED); set(0x3c08+24,12);
    assert(method(0)==kIOReturnBadArgument && !enabled);
    set(4,12); set(16,1);
    assert(!method(0) && enabled && gAwdlLink && configurations==1 && sends>1);
    assert(!customSchedules && gAwdlState->chanseq[0]==6 && gAwdlState->chanseq[8]==6);
    nw_wifi_status sta{};
    sta.state=NW_STA_UP; sta.freq_mhz=5180;
    memset(sta.ssid,0xab,sizeof sta.ssid);
    memset(simulated.self_mac,0xcd,sizeof simulated.self_mac);
    memset(simulated.peers,0xef,sizeof simulated.peers);
    simulated.sync_enabled=1; simulated.peer_count=2; simulated.escalated=1;
    simulated.current_freq_mhz=2437;
    simulated.tx_psf=10; simulated.rx_psf=9; simulated.tx_mif=8; simulated.rx_mif=7;
    simulated.tx_data=6; simulated.rx_data=5; simulated.rx_dropped=4;
    fail=Property; tabletAwdlReport(sta); fail=None;
    assert(attempts==1 && !publishedRow[0] && enabled);
    tabletAwdlReport(sta); tabletAwdlReport(sta);
    const uint32_t expected[]={1,NW_STA_UP,5180,1,1,1,1,1,1,1,1,0,2,1,2437,10,9,8,7,6,5,4};
    assert(attempts==2 && !memcmp(publishedRow,expected,sizeof expected));
    simulated={};
    assert(gAwdlState->chanseq[2]==149 && gAwdlState->chanseq[10]==149);
    region="DE";
    sheng_awdl_refresh_country(gAwdlState,&kAwdlOps,nullptr);
    assert(!customSchedules && gAwdlState->chanseq[0]==44 && gAwdlState->chanseq[10]==44);
    uint32_t role=0; args.structureOutput=&role; args.structureOutputSize=4;
    set(0,SIOCGA80211); set(4,0); set(0x3c08+16,SHENG_A80211_VIRTUAL_IF_ROLE); set(0x3c08+24,0);
    assert(!method(0) && role==SHENG_AWDL_VIRT_ROLE_AWDL);
    assert(!method(4) && asyncReleased==2 && !gAwdlEventPipeClients);
    const int old=sends;
    sheng_ethernet_awdl_post_event(19,nullptr,0);
    assert(sends==old);
    ring->release(); state->release(); uc->clientClose(); uc->release();
    assert(asyncReleased==2);
    apple80211req req{};
    req.req_type=SHENG_A80211_VIRTUAL_IF_CREATE;
    assert(tabletVirtualRequest(req)==EOPNOTSUPP);
    req.req_val=SHENG_AWDL_VIRT_ROLE_AWDL;
    assert(!tabletVirtualRequest(req));
    ifreq mtu{1279};
    assert(params.ioctl(gAwdlIf,SIOCSIFMTU,&mtu)==EINVAL);
    mtu.ifr_mtu=1350;
    assert(params.ioctl(gIf,SIOCSIFMTU,&mtu)==ENXIO && !params.ioctl(gAwdlIf,SIOCSIFMTU,&mtu));
    assert(gAwdlIf->mtu==1350 && gIf->mtu==1500);
    Frame *packet=new Frame; packet->length=100;
    assert(!params.output(gAwdlIf,packet) && outputPackets==1 && tapsOut==1);
    assert(params.output(gIf,new Frame)==ENOBUFS && outputPackets==1);
    uint8_t frame[256]{};
    callbacks->rx(frame,13); callbacks->rx(frame,sizeof frame);
    assert(inputPackets==1 && tapsIn==1);
    callbacks->bt_coex_changed(1); assert(coex==1);
    callbacks->bt_coex_changed(0); assert(coex==0);
    callbacks->bt_coex_changed(1); assert(coex==1);
    sheng_wifi_awdl_platform_power(0);
    assert(!enabled && !coex && !gAwdlLink && !lastAvailable);
    const unsigned reads=snapshots;
    tabletAwdlReport(sta);
    assert(attempts==3 && snapshots==reads && publishedRow[8]==1 && !publishedRow[4]);
    for(unsigned i=9;i<22;++i) assert(!publishedRow[i]);
    sheng_wifi_awdl_platform_power(1);
    assert(!enabled && !coex && !gAwdlLink && lastAvailable);
    region="CN";
    for(unsigned i=0;i<16;++i) {
      sheng_wifi_awdl_platform_power(!(i&8));
      sheng_wifi_awdl_radio_power(!(i&1));
      sheng_wifi_awdl_panel_power(!(i&2));
      ifnet_set_flags(gAwdlIf,(i&4)?0:IFF_UP,IFF_UP);
      assert(!params.ioctl(gAwdlIf,SIOCSIFFLAGS,nullptr));
      assert(syncRequest(1)==(i?ENETDOWN:0));
      assert(enabled==!i && gAwdlLink==!i && lastAvailable==!i);
      if (!i) assert(!customSchedules && gAwdlState->chanseq[0]==6);
      assert(gIf==&station && station.mtu==1500 && !station.priv);
    }
    callbacks->rx(frame,sizeof frame); callbacks->bt_coex_changed(1);
    assert(!coex && inputPackets==1 && tapsIn==1);
    assert(quiesces>0 && params.output(gAwdlIf,new Frame)==ENOBUFS);
    sheng_wifi_awdl_platform_power(1);
    sheng_wifi_awdl_radio_power(1); sheng_wifi_awdl_panel_power(1);
    ifnet_set_flags(gAwdlIf,IFF_UP,IFF_UP);
    assert(!params.ioctl(gAwdlIf,SIOCSIFFLAGS,nullptr));
    assert(!enabled && !syncRequest(1) && enabled && !syncRequest(0) && !enabled);
    // Kernel-lifetime resources are released only by the host fixture.
    OSSafeReleaseNULL(gAwdlPublished);
    published->release(); ifnet_release(gAwdlIf);
    IOFreeData(gAwdlNodes,sizeof(*gAwdlNodes)); IOFreeData(gAwdlState,sizeof(*gAwdlState));
    IOLockFree(gAwdlEventPipeLock); IOLockFree(gAwdlNodeLock); IOLockFree(gAwdlLock);
  }
  assert(!objects && !refs && !locks && !dataBlocks && !allocated);
  puts("PASS tablet AWDL: opt-in, rollback, caller restrictions, 248-byte event 55 in KEV and IOUC, TX/RX, ShengAWDL v1 counters, coexistence, 16 power states, station isolation");
}
