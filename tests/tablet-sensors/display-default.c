// SPDX-License-Identifier: MIT
// Model preference files in memory. On Darwin, separately replay the exact
// open flags on disposable regular files and symbolic links.
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
#include <errno.h>
#include <assert.h>
#include <sys/stat.h>
#include <fcntl.h>
#ifdef __APPLE__
#include <stdlib.h>
#include <unistd.h>
static void check_darwin_open(int createflags,int readflags) {
    char dir[]="rf-open.XXXXXX";
    int parent=open(".",O_RDONLY|O_DIRECTORY);
    assert(parent>=0&&mkdtemp(dir)&&!chdir(dir));
    assert(!mkdir("real",0700));
    assert(!symlink("real","alias"));
    assert(!symlink("real/file","last"));
    assert(open("alias/stage",createflags,0600)<0&&errno==ELOOP);
    assert(open("real/bad",createflags|O_NOFOLLOW,0600)<0&&errno==EINVAL);
    int fd=open("real/stage",createflags,0600);
    assert(fd>=0&&write(fd,"test",4)==4&&!fsync(fd)&&!close(fd));
    assert(!link("real/stage","real/file"));
    assert(link("real/stage","real/file")<0&&errno==EEXIST);
    assert(!unlink("real/stage"));
    assert(open("alias/file",readflags)<0&&errno==ELOOP);
    assert(open("last",readflags)<0&&errno==ELOOP);
    char s[4];fd=open("real/file",readflags);
    assert(fd>=0&&read(fd,s,4)==4&&!memcmp(s,"test",4)&&!close(fd));
    assert(!unlink("last")&&!unlink("alias")&&!unlink("real/file")&&!rmdir("real"));
    assert(!fchdir(parent)&&!close(parent)&&!rmdir(dir));
}
#endif
#ifndef O_NOFOLLOW_ANY
#define O_NOFOLLOW_ANY 0x20000000
#endif
#define stat64 stat
typedef void *proc_t, *DTEntry;
#ifndef __APPLE__
typedef long user_ssize_t;
#endif
typedef uintptr_t addr;
struct open_args {addr path;int flags,mode;};
struct read_args {int fd;addr cbuf;size_t nbyte;};
struct write_args {int fd;addr cbuf;size_t nbyte;};
struct fchown_args {int fd;uid_t uid,gid;};
struct fchmod_args {int fd,mode;};
struct fsync_args {int fd;};
struct fstat64_args {int fd;addr ub;};
struct close_args {int fd;};
struct link_args {addr path,link;};
struct unlink_args {addr path;};
#define kSuccess 1
#define kError (-1)
static const char *tag="dual-r26";
static const char *board="J820AP";
static int have=1, bytes=20, fault;
static uint32_t acoustic=2029;
static int PE_parse_boot_argn(const char *name,void *s,size_t n) {
    assert(!strcmp(name,"build-tag")&&n>strlen(tag)); strcpy(s,tag); return 1;
}
static int SecureDTLookupEntry(void *ignored,const char *path,DTEntry *e) {
    if(!strcmp(path,"/product/audio")){*e=&acoustic;return 1;}
    assert(!strcmp(path,"/product"));*e=&have;return 1;
}
static int SecureDTGetProperty(DTEntry e,const char *key,const void **v,unsigned *n) {
    if(e==&acoustic) {
        assert(!strcmp(key,"acoustic-id"));*v=&acoustic;*n=4;return 1;
    }
    assert(e==&have); *v=board; *n=7;
    if(!strcmp(key,"unique-model"))return 1;
    assert(!strcmp(key,"product-id")); *n=bytes;return have?kSuccess:kError;
}
static int copyin(addr a,void *b,size_t n) {memcpy(b,(void *)a,n);return 0;}
static int copyout(const void *a,addr b,size_t n) {memcpy((void *)b,a,n);return 0;}
static int policy_step(const char *key,int result) {assert(strstr(key,"RF01N"));return result;}
struct file {int exists;unsigned owner;int mode;size_t len;char data[512];};
static struct file files[6];
static int createflags,readflags;
static int path_idx(addr path) {
    const char *a=(const char*)path;
    int i=!strncmp(a,"/private/var/mobile/",20)?0:2;
    const char *d=i?"/private/var/root/Library/Preferences/":"/private/var/mobile/Library/Preferences/";
    assert(!strncmp(a,d,strlen(d))); a+=strlen(d);
    if(!i&&!strcmp(a,"com.apple.audio.virtualaudio.plist"))return 4;
    if(!i&&!strcmp(a,".sheng-audio-rf01n.tmp"))return 5;
    if(!strcmp(a,".sheng-display-coreanimation.tmp"))return i+1;
    assert(!strcmp(a,"com.apple.coreanimation.plist"));return i;
}
#define open rf_open
#define write rf_write
#define read rf_read
#define fchown rf_fchown
#define fchmod rf_fchmod
#define fsync rf_fsync
#define link(...) rf_link(__VA_ARGS__)
#define unlink rf_unlink
static int rf_open(proc_t p,struct open_args *a,int *res) {
    int f=path_idx(a->path); *res=f;
    int fl=a->flags;
    assert((fl&O_NOFOLLOW_ANY)&&!(fl&O_NOFOLLOW)&&!(fl&O_TRUNC));
    if(fl&O_CREAT) {
        createflags=fl;
        assert((f&1)&&(fl&O_EXCL)&&(fl&O_WRONLY)&&a->mode==0600);
        if(files[f].exists)return EEXIST;
        if(fault==1)return EACCES;
        files[f]=(struct file){.exists=1};return 0;
    }
    readflags=fl;
    assert(!(f&1)&&(fl&O_NONBLOCK)); return files[f].exists?0:ENOENT;
}
static int rf_write(proc_t p,struct write_args *a,user_ssize_t *n) {
    struct file *f=&files[a->fd]; assert(a->nbyte<sizeof f->data);
    *n=(long)a->nbyte-(fault==2);f->len=*n;memcpy(f->data,(void*)a->cbuf,*n);return 0;
}
static int rf_read(proc_t p,struct read_args *a,user_ssize_t *n) {
    struct file *f=&files[a->fd]; assert(a->nbyte==f->len);
    *n=(long)a->nbyte-(fault==7);memcpy((void*)a->cbuf,f->data,*n);return 0;
}
static int rf_fchown(proc_t p,struct fchown_args *a,int *r) {
    assert(a->uid==a->gid&&a->uid==(a->fd==3?0:501));files[a->fd].owner=a->uid;return fault==3?EPERM:0;
}
static int rf_fchmod(proc_t p,struct fchmod_args *a,int *r) {
    assert(a->mode==0600);files[a->fd].mode=a->mode;return 0;
}
static int rf_fsync(proc_t p,struct fsync_args *a,int *r) {return fault==4?EIO:0;}
static int sys_fstat64(proc_t p,struct fstat64_args *a,int *r) {
    struct file f=files[a->fd];
    struct stat s={.st_uid=f.owner,.st_gid=f.owner,.st_nlink=1+(fault==5),.st_mode=S_IFREG|f.mode,.st_size=f.len};
    return copyout(&s,a->ub,sizeof s);
}
static int sys_close(proc_t p,struct close_args *a,int *r) {return fault==6?EIO:0;}
static int rf_link(proc_t p,struct link_args *a,int *r) {
    int i=path_idx(a->link); assert(path_idx(a->path)==i+1&&files[i+1].exists);
    if(fault==8)files[i]=(struct file){.exists=1,.owner=501,.len=3,.data="old"};
    if(files[i].exists)return EEXIST;
    files[i]=files[i+1];return 0;
}
static int rf_unlink(proc_t p,struct unlink_args *a,int *r) {
    int i=path_idx(a->path);assert(((i&1)||i==4)&&files[i].exists);
    if(i==4&&fault==9)return EPERM;
    files[i]=(struct file){0};return 0;
}
#include "ShengMotionDisplay.h"
#include "ShengAudioPolicy.h"
static void route(unsigned mode,unsigned err,unsigned state) {
    unsigned char scratch[4096]; memset(scratch,0x63,sizeof scratch);
    uint32_t res[3]={0};struct file display[4];memcpy(display,files,sizeof display);
    rf_audio_policy(NULL,(addr)scratch,res);
    assert(res[0]==mode&&res[1]==err&&res[2]==state);
    assert(!memcmp(files,display,sizeof display));
    for(int i=0x400;i<0x800;i++)assert(scratch[i]==0x63);
}
static void test_route(void) {
    tag="rf01n-18";route(0,0,0);
    tag="dual-c26";route(0,0,0);
    tag="dual-r26";board="J000AP";route(0,0,0);board="J820AP";
    tag="rf01n-rmX";route(0,0,0);
    tag="dual-r26";acoustic=2028;route(0,0,0);acoustic=2029;
    bytes=19;route(0,0,0);bytes=20;have=0;route(0,0,0);have=1;
    assert(!files[4].exists&&!files[5].exists);
    int errors[]={0,EACCES,EIO,EPERM,EIO,EINVAL,EIO};
    for(fault=1;fault<=6;fault++) {
        route(1,errors[fault],RF_PREF_FAILED);
        assert(!files[4].exists&&!files[5].exists);
    }
    fault=8;route(1,EEXIST,RF_PREF_FAILED);
    assert(files[4].exists&&!strcmp(files[4].data,"old")&&!files[5].exists);
    fault=0;route(1,EEXIST,RF_PREF_CONFLICT);
    tag="rf01n-rm";route(2,EEXIST,RF_PREF_CONFLICT);
    assert(!strcmp(files[4].data,"old"));
    files[4]=(struct file){0};route(2,0,RF_PREF_ABSENT);
    tag="dual-r26";files[5].exists=1;route(1,EEXIST,RF_PREF_FAILED);
    assert(files[5].exists&&!files[4].exists);files[5]=(struct file){0};
    route(1,0,RF_PREF_CREATED);
    assert(!files[5].exists&&files[4].mode==0600&&files[4].owner==501);
    assert(!strcmp(files[4].data,rf_audio_plist));
    fault=1;route(1,0,RF_PREF_MATCH);
    tag="rf01n-rm";fault=0;files[4].mode=0644;route(2,EEXIST,RF_PREF_CONFLICT);
    files[4].mode=0600;files[4].owner=0;route(2,EEXIST,RF_PREF_CONFLICT);
    files[4].owner=501;files[4].data[0]='!';route(2,EEXIST,RF_PREF_CONFLICT);
    files[4].data[0]='<';fault=5;route(2,EEXIST,RF_PREF_CONFLICT);
    fault=6;route(2,EIO,RF_PREF_FAILED);fault=7;route(2,EIO,RF_PREF_FAILED);
    fault=9;route(2,EPERM,RF_PREF_FAILED);assert(files[4].exists);
    fault=0;route(2,0,RF_PREF_REMOVED);route(2,0,RF_PREF_ABSENT);
    assert(!files[4].exists&&!files[5].exists);
}
static void apply(int mode,int mobile,int root) {
    unsigned char scratch[4096];memset(scratch,0x63,sizeof scratch);
    uint32_t res[3]={0};
    rf_tablet_display(NULL,(addr)scratch,res);
    assert((int)res[0]==mode&&(int)res[1]==mobile&&(int)res[2]==root);
    for(int i=0x400;i<0x800;i++)assert(scratch[i]==0x63);
}
int main(int argc,char **argv) {
    if(argc==2&&!strcmp(argv[1],"--audio")) {
        test_route();puts(rf_audio_plist);return 0;
    }
    tag="rf01n-18";apply(0,0,0);
    tag="dual-c26";apply(0,0,0);
    tag="dual-r26";board="J000AP";apply(0,0,0);board="J820AP";
    tag="rf01n-rm";apply(0,0,0);
    tag="dual-r26x";apply(0,0,0);
    tag="dual-r26";bytes=19;apply(0,0,0);bytes=20;
    int errors[]={0,EACCES,EIO,EPERM,EIO,EINVAL,EIO};
    for(fault=1;fault<=6;fault++){
        apply(1,errors[fault],errors[fault]);
        for(int i=0;i<4;i++)assert(!files[i].exists);
    }
    fault=0;apply(1,0,0);
    assert(files[0].owner==501 && files[2].owner==0);
    assert(!strcmp(files[0].data,rf_tablet_plist)&&!strcmp(files[2].data,rf_tablet_plist));
    puts(files[0].data);
    // Reuse an exact match, including on a read-only preferences directory.
    fault=1;apply(1,0,0);fault=7;apply(1,EIO,EIO);fault=0;
    files[0].data[0]='!';files[2].owner=502;apply(1,EEXIST,EEXIST);
    have=0;apply(0,0,0);
    assert(files[0].data[0]=='!'&&files[2].owner==502);
    files[0].data[0]='<';files[2].owner=0;
    apply(0,0,0);assert(files[0].exists&&files[2].exists);
    files[0]=(struct file){0};files[1].exists=1;have=1;
    apply(1,EEXIST,0);assert(files[1].exists&&!files[0].exists);
#ifdef __APPLE__
    check_darwin_open(createflags,readflags);
#endif
    return 0;
}
