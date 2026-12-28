// SPDX-License-Identifier: BSD-2-Clause-Patent
struct Test : FakeBase {
    EndpointKind kind=EndpointKind::HPMic;
    uint32_t channels=1, selectorValue=kSelectorIMic, volumeValue=0, ptyp{};
    char controls{};
    uint32_t writes{};
    const char *uid=nullptr;
    bool input{}, output{}, autoRoute{}, streamInfo{};
    bool setProperty(const char *k,const char *v) {if(!std::strcmp(k,"device UID"))uid=v;return true;}
    bool setProperty(const char *k,OSArray *v) {
        if(!std::strcmp(k,"input streams"))input=v->what=='s';
        if(!std::strcmp(k,"output streams"))output=v->what=='s';
        if(!std::strcmp(k,"controls")){controls=v->what;++writes;}
        if(!std::strcmp(k,"custom property info"))streamInfo=v->what=='c';
        return true;
    }
    bool setProperty(const char *k,OSData *v) {if(!std::strcmp(k,"ptyp"))ptyp=v->port;return true;}
    bool setProperty(const char *k,bool v) {if(!std::strcmp(k,"allows auto route"))autoRoute=v;return true;}
    bool setProperty(const char *,uint64_t,uint32_t) {return true;}
