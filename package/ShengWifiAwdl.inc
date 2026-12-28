// SPDX-License-Identifier: BSD-2-Clause-Patent
// Based on Kerfand/UniXNU-fuxi 5449614749f2, package/WifiNet.cpp.
// Included by WifiNet.cpp only for the iPadOS 27 BSD network adapter.
// Registration and allocation run once on the Wi-Fi startup thread. Never
// replace en0's callbacks or inherit any process-specific access exceptions.

namespace {
ifnet_t gAwdlIf;
bool gAwdlLink;
bool gAwdlIfUp;
uint32_t gAwdlOpens, gAwdlDenied, gAwdlPipeStarts, gAwdlLinkStarts;
int (*gAwdlOutput)(mbuf_t);
int (*gAwdlRequest)(unsigned long, void *);
int (*gAwdlKernelRequest)(unsigned long, void *, void *, uint32_t);
IOLock *gAwdlEventPipeLock;

IOLock *awdlEventPipeLock() {
  IOLock *lock = __atomic_load_n(&gAwdlEventPipeLock, __ATOMIC_ACQUIRE);
  if (lock) return lock;
  IOLock *candidate = IOLockAlloc();
  if (!candidate) return nullptr;
  if (!__atomic_compare_exchange_n(&gAwdlEventPipeLock, &lock, candidate, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
    IOLockFree(candidate);
    return lock;
  }
  return candidate;
}

IO80211Controller *gAwdlProvider;  // borrowed only during the synchronous startup call
}  // namespace

class IO80211APIUserClient;
namespace {
IO80211APIUserClient *gAwdlEventPipeClients;
}  // namespace

// Native Apple80211 IOUserClient for awdl0 (IOServiceOpen type 0): delivers
// IOConnectCallStructMethod requests (selector 0), shared-memory event pipe
// ring setup/teardown (selectors 2, 3, 4 + clientMemoryForType 1 & 2), and
// capability probes (selectors 1, 5, 7) to wifip2pd / sharingd / wifid.
class IO80211APIUserClient : public IOUserClient {
  OSDeclareDefaultStructors(IO80211APIUserClient);
  enum { kInputSize = 0x3c30, kRequestAt = 0x3c08, kDataAt = 8, kDataMax = 0x3c00 };
  bool administrator = false;
  IOBufferMemoryDescriptor *eventRingBuffer = nullptr;
  IOBufferMemoryDescriptor *eventRingState = nullptr;
  OSAsyncReference64 eventAsyncRef = {};
  bool eventHaveAsyncRef = false;
  bool eventPipeRegistered = false;
  uint16_t eventSeq = 0;
  IO80211APIUserClient *eventPipeNext = nullptr;

 public:
  bool initWithTask(task_t owningTask, void *securityID, UInt32 type) APPLE_KEXT_OVERRIDE {
    if (!IOUserClient::initWithTask(owningTask, securityID, type)) return false;
    administrator = securityID && clientHasPrivilege(securityID, kIOClientPrivilegeAdministrator) == kIOReturnSuccess;
    return administrator;
  }
  void haltEventPipe() {
    OSAsyncReference64 oldRef = {};
    bool releaseOld = false;
    IOLock *lock = __atomic_load_n(&gAwdlEventPipeLock, __ATOMIC_ACQUIRE);
    if (lock) {
      IOLockLock(lock);
      if (eventPipeRegistered) {
        for (IO80211APIUserClient **cur = &gAwdlEventPipeClients; *cur; cur = &(*cur)->eventPipeNext) {
          if (*cur == this) {
            *cur = eventPipeNext;
            break;
          }
        }
        eventPipeNext = nullptr;
        eventPipeRegistered = false;
      }
      if (eventHaveAsyncRef) {
        memcpy(oldRef, eventAsyncRef, sizeof(oldRef));
        memset(eventAsyncRef, 0, sizeof(eventAsyncRef));
        eventHaveAsyncRef = false;
        releaseOld = true;
      }
      IOLockUnlock(lock);
    }
    if (releaseOld) releaseAsyncReference64(oldRef);
  }
  IOReturn initEventPipe() {
    IOLock *lock = awdlEventPipeLock();
    if (!lock) return kIOReturnNoMemory;
    IOBufferMemoryDescriptor *ring = nullptr;
    IOBufferMemoryDescriptor *state = nullptr;
    IOLockLock(lock);
    const bool needAlloc = !eventRingBuffer || !eventRingState;
    IOLockUnlock(lock);
    if (needAlloc) {
      const IOOptionBits memOpts = static_cast<IOOptionBits>(kIODirectionInOut) |
                                   static_cast<IOOptionBits>(kIOMemoryKernelUserShared);
      ring = IOBufferMemoryDescriptor::inTaskWithOptions(
          kernel_task, memOpts, SHENG_AWDL_IOUC_RING_BYTES, page_size);
      state = IOBufferMemoryDescriptor::inTaskWithOptions(
          kernel_task, memOpts, SHENG_AWDL_IOUC_STATE_BYTES, page_size);
      if (!ring || !state) {
        OSSafeReleaseNULL(ring);
        OSSafeReleaseNULL(state);
        return kIOReturnNoMemory;
      }
    }
    IOLockLock(lock);
    if (!eventRingBuffer && ring) {
      eventRingBuffer = ring;
      ring = nullptr;
    }
    if (!eventRingState && state) {
      eventRingState = state;
      state = nullptr;
    }
    if (eventRingBuffer) memset(eventRingBuffer->getBytesNoCopy(), 0, eventRingBuffer->getLength());
    if (eventRingState) memset(eventRingState->getBytesNoCopy(), 0, eventRingState->getLength());
    eventSeq = 0;
    if (!eventPipeRegistered) {
      eventPipeNext = gAwdlEventPipeClients;
      gAwdlEventPipeClients = this;
      eventPipeRegistered = true;
      __atomic_fetch_add(&gAwdlPipeStarts, 1u, __ATOMIC_RELAXED);
    }
    IOLockUnlock(lock);
    OSSafeReleaseNULL(ring);
    OSSafeReleaseNULL(state);
    return kIOReturnSuccess;
  }
  IOReturn registerEventAsync(IOExternalMethodArguments *args) {
    if (!args || !args->asyncReference || !args->asyncReferenceCount ||
        args->asyncReferenceCount > kOSAsyncRef64Count || args->asyncWakePort == MACH_PORT_NULL)
      return kIOReturnBadArgument;
    IOLock *lock = awdlEventPipeLock();
    if (!lock) return kIOReturnNoMemory;
    OSAsyncReference64 nextRef = {};
    const uint32_t count = args->asyncReferenceCount;
    memcpy(nextRef, args->asyncReference, count * sizeof(io_user_reference_t));
    OSAsyncReference64 oldRef = {};
    bool releaseOld = false;
    IOLockLock(lock);
    if (eventHaveAsyncRef) {
      memcpy(oldRef, eventAsyncRef, sizeof(oldRef));
      releaseOld = true;
    }
    memcpy(eventAsyncRef, nextRef, sizeof(eventAsyncRef));
    eventHaveAsyncRef = true;
    if (!eventPipeRegistered && eventRingBuffer && eventRingState) {
      eventPipeNext = gAwdlEventPipeClients;
      gAwdlEventPipeClients = this;
      eventPipeRegistered = true;
      __atomic_fetch_add(&gAwdlPipeStarts, 1u, __ATOMIC_RELAXED);
    }
    IOLockUnlock(lock);
    if (releaseOld) releaseAsyncReference64(oldRef);
    return kIOReturnSuccess;
  }
  void pushAwdlEventLocked(uint32_t code, const void *payload, size_t length, uint64_t sec, uint64_t usec) {
    if (!eventRingBuffer || !eventRingState) return;
    uint8_t *ring = static_cast<uint8_t *>(eventRingBuffer->getBytesNoCopy());
    auto *state = static_cast<volatile sheng_awdl_iouc_ring_state *>(eventRingState->getBytesNoCopy());
    if (!ring || !state) return;
    if (sheng_awdl_iouc_ring_write(ring, static_cast<uint32_t>(eventRingBuffer->getLength()),
                                   state, &eventSeq, code, "awdl0", payload, length, sec, usec) &&
        eventHaveAsyncRef) {
      sendAsyncResult64WithOptions(eventAsyncRef, kIOReturnSuccess, nullptr, 0, kIOUserNotifyOptionCanDrop);
    }
  }
  IO80211APIUserClient *nextEventPipeClient() const { return eventPipeNext; }
  IOReturn clientMemoryForType(UInt32 type, IOOptionBits *options, IOMemoryDescriptor **memory) APPLE_KEXT_OVERRIDE {
    if (!administrator) return kIOReturnNotPrivileged;
    if (!options || !memory) return kIOReturnUnsupported;
    IOLock *lock = __atomic_load_n(&gAwdlEventPipeLock, __ATOMIC_ACQUIRE);
    if (!lock) return kIOReturnNotReady;
    IOReturn rc = kIOReturnBadArgument;
    IOLockLock(lock);
    if (type == 1 && eventRingBuffer) {
      *options = kIOMapReadOnly;
      eventRingBuffer->retain();
      *memory = eventRingBuffer;
      rc = kIOReturnSuccess;
    } else if (type == 2 && eventRingState) {
      *options = 0;
      eventRingState->retain();
      *memory = eventRingState;
      rc = kIOReturnSuccess;
    }
    IOLockUnlock(lock);
    return rc;
  }
  IOReturn clientClose() APPLE_KEXT_OVERRIDE {
    haltEventPipe();
    terminate();
    return kIOReturnSuccess;
  }
  void free() APPLE_KEXT_OVERRIDE {
    haltEventPipe();
    OSSafeReleaseNULL(eventRingBuffer);
    OSSafeReleaseNULL(eventRingState);
    IOUserClient::free();
  }
  static IOReturn answerByte(IOExternalMethodArguments *args, uint8_t value) {
    if (!args->structureOutput || args->structureOutputSize < 1) return kIOReturnBadArgument;
    *static_cast<uint8_t *>(args->structureOutput) = value;
    args->structureOutputSize = 1;
    return kIOReturnSuccess;
  }
  IOReturn request(IOExternalMethodArguments *args) {
    int (*handler)(unsigned long, void *, void *, uint32_t) = gAwdlKernelRequest;
    if (!handler || !tabletAwdlReady()) return kIOReturnNotReady;
    uint8_t *input = static_cast<uint8_t *>(IOMallocData(kInputSize));
    if (!input) return kIOReturnNoMemory;
    IOReturn result = kIOReturnBadArgument;
    bool have = false;
    if (IOMemoryDescriptor *in = args->structureInputDescriptor) {
      if (in->getLength() == kInputSize && in->prepare() == kIOReturnSuccess) {
        have = in->readBytes(0, input, kInputSize) == kInputSize;
        in->complete();
      }
    } else if (args->structureInput && args->structureInputSize == kInputSize) {
      memcpy(input, args->structureInput, kInputSize);
      have = true;
    }
    if (have) {
      uint32_t code = 0, sent = 0, length = 0;
      memcpy(&code, input, 4);
      memcpy(&sent, input + 4, 4);
      memcpy(&length, input + kRequestAt + 24, 4);
      const bool set = code == SIOCSA80211;
      const uint32_t room = args->structureOutputDescriptor ? args->structureOutputDescriptorSize : args->structureOutputSize;
      if (!length) {
        if (set) length = sent;
        else if (sent) length = sent < room ? sent : room;
        else if (room > 4) length = room < kDataMax ? room : static_cast<uint32_t>(kDataMax);
        memcpy(input + kRequestAt + 24, &length, 4);
      }
      if ((set || code == SIOCGA80211) && length <= kDataMax && sent <= kDataMax && (!set || sent >= length)) {
        if (set && !administrator) {
          static unsigned privLog;
          if (privLog++ < 8) log(4, "wifi-awdl: uc set rejected (not admin)");
          result = kIOReturnNotPrivileged;
        } else {
          if (sent < length) memset(input + kDataAt + sent, 0, length - sent);
          result = static_cast<IOReturn>(handler(code, input + kRequestAt, input + kDataAt, length));
          if (!result && !set) {
            uint32_t value = 0;
            memcpy(&value, input + kRequestAt + 20, 4);
            memcpy(&length, input + kRequestAt + 24, 4);
            if (length > kDataMax) { IOFreeData(input, kInputSize); return kIOReturnBadArgument; }
            const void *from = length ? static_cast<const void *>(input + kDataAt) : &value;
            const uint32_t bytes = length ? length : 4;
            if (IOMemoryDescriptor *out = args->structureOutputDescriptor) {
              const uint32_t n = bytes < args->structureOutputDescriptorSize ? bytes : args->structureOutputDescriptorSize;
              if (out->prepare() != kIOReturnSuccess) result = kIOReturnVMError;
              else {
                if (out->writeBytes(0, from, n) != n) result = kIOReturnVMError;
                else args->structureOutputDescriptorSize = n;
                out->complete();
              }
            } else if (args->structureOutput) {
              const uint32_t n = bytes < args->structureOutputSize ? bytes : args->structureOutputSize;
              memcpy(args->structureOutput, from, n);
              args->structureOutputSize = n;
            }
          }
        }
      }
    }
    IOFreeData(input, kInputSize);
    return result;
  }
  IOReturn externalMethod(uint32_t selector, IOExternalMethodArguments *args,
                          IOExternalMethodDispatch *, OSObject *, void *) APPLE_KEXT_OVERRIDE {
    if (!administrator) return kIOReturnNotPrivileged;
    if (!args) return kIOReturnBadArgument;
    switch (selector) {
    case 0: return request(args);
    case 1: return answerByte(args, 1);
    case 2: return registerEventAsync(args);
    case 3: return initEventPipe();
    case 4:
      haltEventPipe();
      return kIOReturnSuccess;
    case 5: return answerByte(args, 1);
    case 7: return answerByte(args, 0);
    default: return kIOReturnUnsupported;
    }
  }
};
OSDefineMetaClassAndStructors(IO80211APIUserClient, IOUserClient);

class IO80211P2PInterface : public IO80211Interface {
  OSDeclareDefaultStructors(IO80211P2PInterface);
 public:
  IOReturn newUserClient(task_t owningTask, void *securityID, UInt32 type, OSDictionary *, IOUserClient **handler) APPLE_KEXT_OVERRIDE {
    if (type != 0 || !handler) return kIOReturnUnsupported;
    *handler = nullptr;
    if (!tabletAwdlReady() || !gAwdlKernelRequest) return kIOReturnNotReady;
    if (!securityID || IOUserClient::clientHasPrivilege(securityID, kIOClientPrivilegeAdministrator) != kIOReturnSuccess) {
      __atomic_fetch_add(&gAwdlDenied, 1u, __ATOMIC_RELAXED);
      return kIOReturnNotPrivileged;
    }
    IO80211APIUserClient *client = OSTypeAlloc(IO80211APIUserClient);
    if (!client || !client->initWithTask(owningTask, securityID, type)) {
      OSSafeReleaseNULL(client);
      return kIOReturnNoMemory;
    }
    if (!client->attach(this)) { client->release(); return kIOReturnError; }
    if (!client->start(this)) { client->detach(this); client->release(); return kIOReturnError; }
    __atomic_fetch_add(&gAwdlOpens, 1u, __ATOMIC_RELAXED);
    *handler = client;
    return kIOReturnSuccess;
  }
};
OSDefineMetaClassAndStructors(IO80211P2PInterface, IO80211Interface);

namespace {
IO80211P2PInterface *gAwdlPending;
IO80211P2PInterface *gAwdlPublished; // owns the boot-lifetime reference after registration

// Single writer: the existing one-second trafficLog tick. No new timer, radio
// command, packet capture or publication from interrupt / locked callbacks.
// Never copy the complete status: it includes the device and peer addresses.
void tabletAwdlReport(const nw_wifi_status &station) {
  auto *publisher = __atomic_load_n(&gAwdlPublished, __ATOMIC_ACQUIRE);
  if (!publisher) return;
  static uint32_t previous[22];
  nw_wifi_awdl_status s{};
  const bool linked = __atomic_load_n(&gAwdlLink, __ATOMIC_ACQUIRE);
  if (linked) nw_wifi_awdl_status_get(&s);
  uint32_t row[] = {
    1u, station.state, station.freq_mhz, __atomic_load_n(&gAwdlIfUp, __ATOMIC_ACQUIRE), linked,
    __atomic_load_n(&gAwdlOpens, __ATOMIC_RELAXED), __atomic_load_n(&gAwdlDenied, __ATOMIC_RELAXED),
    __atomic_load_n(&gAwdlPipeStarts, __ATOMIC_RELAXED), __atomic_load_n(&gAwdlLinkStarts, __ATOMIC_RELAXED),
    s.enabled, s.sync_enabled, s.is_master, s.peer_count, s.escalated, s.current_freq_mhz,
    s.tx_psf, s.rx_psf, s.tx_mif, s.rx_mif, s.tx_data, s.rx_data, s.rx_dropped
  };
  static_assert(sizeof(row) == sizeof(previous), "ShengAWDL v1 layout");
  if (memcmp(row, previous, sizeof row) && publisher->setProperty("ShengAWDL", row, sizeof row))
    memcpy(previous, row, sizeof row);
}

errno_t awdl_if_output(ifnet_t ifp, mbuf_t m) {
  int (*output)(mbuf_t) = tabletAwdlReady() && ifp == gAwdlIf &&
      __atomic_load_n(&gAwdlLink, __ATOMIC_ACQUIRE) ? gAwdlOutput : nullptr;
  if (output) return static_cast<errno_t>(output(m));
  if (m) mbuf_freem(m);
  return ENOBUFS;
}

errno_t awdl_if_ioctl(ifnet_t ifp, unsigned long cmd, void *data) {
  if (!ifp || (tabletAwdlReady() && ifp != gAwdlIf)) return ENXIO;
  switch (cmd) {
  case SIOCGA80211: case SIOCSA80211: {
    if (!tabletAwdlReady()) return ENXIO;
    if (!kauth_cred_issuser(kauth_cred_get())) return EPERM;
    int (*request)(unsigned long, void *) = gAwdlRequest;
    if (!request || !data) return ENXIO;
    return static_cast<errno_t>(request(cmd, data));
  }
  case SIOCGIFMEDIA: {
    if (!data) return EINVAL;
    struct ifmediareq *m = static_cast<struct ifmediareq *>(data);
    m->ifm_current = IFM_IEEE80211 | IFM_AUTO;
    m->ifm_mask = 0;
    m->ifm_status = IFM_AVALID | (__atomic_load_n(&gAwdlLink, __ATOMIC_ACQUIRE) ? IFM_ACTIVE : 0);
    m->ifm_active = IFM_IEEE80211 | IFM_AUTO;
    m->ifm_count = 1;
    return 0;
  }
  case SIOCSIFFLAGS: {
    const bool up = ifp && ((ifnet_flags(ifp) & IFF_UP) != 0);
    if (tabletAwdlReady() && ifp == gAwdlIf && __atomic_exchange_n(&gAwdlIfUp, up, __ATOMIC_ACQ_REL) != up)
      sheng_wifi_awdl_interface_power(up ? 1 : 0);
    return 0;
  }
  case SIOCSIFMTU: {
    if (!tabletAwdlReady()) return ENXIO;
    if (!data) return EINVAL;
    const int requested = static_cast<struct ifreq *>(data)->ifr_mtu;
    if (requested < 1280 || requested > 1500) return EINVAL;
    return ifnet_set_mtu(ifp, static_cast<uint32_t>(requested));
  }
  case SIOCADDMULTI: case SIOCDELMULTI: case SIOCSIFADDR: case SIOCDIFADDR: case SIOCSIFMEDIA: return 0;
  default: return EOPNOTSUPP;
  }
}

void post_awdl_link(bool up) {
  if (!tabletAwdlReady()) return;
  if (__atomic_exchange_n(&gAwdlLink, up, __ATOMIC_ACQ_REL) == up) return;
  if (up) __atomic_fetch_add(&gAwdlLinkStarts, 1u, __ATOMIC_RELAXED);
  ifnet_set_flags(gAwdlIf, up ? IFF_RUNNING : 0, IFF_RUNNING);
  struct { struct net_event_data data; } payload; memset(&payload, 0, sizeof payload);
  payload.data.if_family = IFNET_FAMILY_ETHERNET; payload.data.if_unit = 0;
  snprintf(payload.data.if_name, sizeof payload.data.if_name, "awdl");
  struct kev_msg msg; memset(&msg, 0, sizeof msg);
  msg.vendor_code = KEV_VENDOR_APPLE; msg.kev_class = KEV_NETWORK_CLASS;
  msg.kev_subclass = KEV_DL_SUBCLASS; msg.event_code = up ? KEV_DL_LINK_ON : KEV_DL_LINK_OFF;
  msg.dv[0].data_length = sizeof payload; msg.dv[0].data_ptr = &payload;
  sheng_kev_post(&msg);
}

int tabletVirtualRequest(apple80211req &rq) {
  if (!tabletAwdlReady() || !gAwdlRequest) return EOPNOTSUPP;
  if (!kauth_cred_issuser(kauth_cred_get())) return EPERM;
  // The virtual interface is pre-attached for the controller's lifetime.
  // Dispatch through the existing sheng parser, including VIF role validation.
  if (rq.req_type == SHENG_A80211_VIRTUAL_IF_CREATE && rq.req_len && rq.req_len < 16u) return EINVAL;
  return gAwdlRequest(SIOCSA80211, &rq);
}

void tabletAwdlStart(IO80211Controller *controller) {
  // The single boot-argument gate is in sheng_wifi_awdl_start. The normal
  // station has already been attached, powered up and registered.
  uint8_t any = 0;
  for (unsigned i = 0; i < 6; ++i) any |= gMac[i];
  if (!gIf || !controller || !any || (gMac[0] & 1u) || tabletAwdlReady()) return;
  gAwdlProvider = controller;
  sheng_wifi_awdl_start(gMac);
  gAwdlProvider = nullptr;
  if (!gAwdlPending) return;
  if (!gAwdlIfUp) sheng_wifi_awdl_interface_power(0);
  __atomic_store_n(&gAwdlReady, true, __ATOMIC_RELEASE);
  gAwdlPending->registerService();
  __atomic_store_n(&gAwdlPublished, gAwdlPending, __ATOMIC_RELEASE);
  gAwdlPending = nullptr;
}

}  // namespace

extern "C" bool sheng_ethernet_awdl_attach(int (*output)(mbuf_t), int (*request)(unsigned long, void *),
                                           int (*kernelRequest)(unsigned long, void *, void *, uint32_t)) {
  if (gAwdlIf || !gAwdlProvider || !output || !request || !kernelRequest) return false;
  uint8_t mac[6];
  sheng_awdl_derive_mac(gMac, mac);
  IO80211P2PInterface *p2p = OSTypeAlloc(IO80211P2PInterface);
  if (!p2p || !p2p->init()) { OSSafeReleaseNULL(p2p); return false; }
  p2p->setName("ShengAWDL");
  const bool configured = p2p->setProperty("IOInterfaceName", "awdl0") &&
      p2p->setProperty("BSD Name", "awdl0") && p2p->setProperty("IOInterfaceNamePrefix", "awdl") &&
      p2p->setProperty("IOInterfaceType", static_cast<unsigned long long>(IFT_ETHER), 32) &&
      p2p->setProperty("IOInterfaceUnit", 0ULL, 32) && p2p->setProperty("IOMACAddress", mac, 6) &&
      p2p->setProperty("IOBuiltin", true) && p2p->setProperty("IO80211VirtualInterfaceRole", "AirLink");
  if (!configured || !p2p->attach(gAwdlProvider)) { p2p->release(); return false; }
  if (!p2p->start(gAwdlProvider)) { p2p->detach(gAwdlProvider); p2p->release(); return false; }

  struct ifnet_init_eparams p; memset(&p, 0, sizeof p);
  p.ver = IFNET_INIT_CURRENT_VERSION; p.len = sizeof p;
  p.flags = IFNET_INIT_LEGACY | IFNET_INIT_NX_NOAUTO;
  p.name = "awdl"; p.unit = 0;
  p.family = IFNET_FAMILY_ETHERNET; p.subfamily = IFNET_SUBFAMILY_WIFI; p.type = IFT_ETHER;
  p.output = awdl_if_output; p.demux = ether_demux; p.add_proto = ether_add_proto;
  p.del_proto = ether_del_proto; p.check_multi = ether_check_multi; p.framer = ether_frameout;
  p.ioctl = awdl_if_ioctl; p.event = if_event_stub;
  static const uint8_t bcast[6] = { 0xff, 0xff, 0xff, 0xff, 0xff, 0xff };
  p.broadcast_addr = bcast; p.broadcast_len = 6;
  ifnet_t ifp = nullptr;
  errno_t e = ifnet_allocate_extended(&p, &ifp);
  if (!e && !ifp) e = ENOMEM;
  if (!e) e = ifnet_set_mtu(ifp, 1500);
  if (!e) e = ifnet_set_flags(ifp, IFF_BROADCAST | IFF_SIMPLEX | IFF_MULTICAST, 0xffff);
  if (!e) e = ifnet_set_hdrlen(ifp, 14);
  if (!e) e = ifnet_set_addrlen(ifp, 6);
  // kpi_interface.c requires local-only, alternative IPv6 ND and restricted RX together.
  constexpr uint32_t flags = IFEF_LOCALNET_PRIVATE | IFEF_IPV6_ND6ALT | IFEF_RESTRICTED_RECV | IFEF_AWDL | IFEF_NOACKPRI;
  static_assert(flags == 0x003e0000u, "unexpected AWDL interface layout");
  if (!e) e = ifnet_set_eflags(ifp, flags, flags);
  struct sockaddr_dl addr{};
  addr.sdl_len = sizeof addr;
  addr.sdl_family = AF_LINK;
  addr.sdl_type = IFT_ETHER;
  addr.sdl_alen = 6;
  memcpy(LLADDR(&addr), mac, sizeof mac);
  if (!e) e = ifnet_attach(ifp, &addr);
  if (e) {
    if (ifp) ifnet_release(ifp);
    p2p->stop(gAwdlProvider);
    p2p->detach(gAwdlProvider);
    p2p->release();
    log(3, "wifi-awdl: optional ifnet registration failed: %d", e);
    return false;
  }
  e = bpf_attach(ifp, DLT_EN10MB, 14, nullptr, nullptr);
  if (e) log(4, "wifi-awdl: packet filter attach failed: %d", e);
  gAwdlIf = ifp;
  ifnet_set_flags(ifp, IFF_UP, IFF_UP);
  gAwdlIfUp = (ifnet_flags(ifp) & IFF_UP) != 0;
  gAwdlOutput = output;
  gAwdlRequest = request;
  gAwdlKernelRequest = kernelRequest;
  gAwdlPending = p2p;
  return true;
}
extern "C" void sheng_ethernet_awdl_link(bool up) { post_awdl_link(up); }
extern "C" ifnet_t sheng_ethernet_awdl_ifnet(void) { return tabletAwdlReady() ? gAwdlIf : nullptr; }
extern "C" void sheng_ethernet_awdl_post_event(uint32_t code, const void *payload, size_t length) {
  IOLock *lock = __atomic_load_n(&gAwdlEventPipeLock, __ATOMIC_ACQUIRE);
  if (!lock) return;
  clock_sec_t sec = 0;
  clock_usec_t usec = 0;
  clock_get_calendar_microtime(&sec, &usec);
  IOLockLock(lock);
  for (IO80211APIUserClient *c = gAwdlEventPipeClients; c; c = c->nextEventPipeClient()) {
    c->pushAwdlEventLocked(code, payload, length, static_cast<uint64_t>(sec), static_cast<uint64_t>(usec));
  }
  IOLockUnlock(lock);
}
