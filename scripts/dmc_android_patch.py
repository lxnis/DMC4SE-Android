#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Ports the DmC Devil May Cry: Definitive Edition (CUSA01022 v01.03) fixes onto zFitness/gow3_android
(fork dmc_android, branch dmc). Same work as dmc_windows_patch.py for bbport/SacredFire.

    python3 dmc_android_patch.py <dmc_android> <out/link.json> <nid_nama.txt>

Idempotent: every change carries the marker "dmc-android"; a file already carrying it is skipped.
What it does:
  src/runtime_dmc.c       NEW: the 108 imports DmC needs beyond GoW3 (event flags, POSIX sem_*,
                          LoadStartModule, NP signed out, Ngs2 silent, dialogs, PlayGo/Net/Http/Ssl)
  src/runtime.h/.c        runtime_dmc_resolve, asked after every other table
  src/runtime_thread.c    tid as FIRST field of the ScePthread handle (UE3: *(int *)handle after
                          scePthreadCreate), scePthreadGetthreadid, scePthreadGet/Setschedparam,
                          pthread_setschedparam, scePthreadCancel (logged, no cancellation)
  src/import_names.inc    the names of DmC's imports: runtime_lookup() resolves NIDs only through
                          this table (it held GoW3's 783 imports)
  liverpool.cpp           ZPASS_DONE counters written in recording order (RunInOrder) when predication
                          is off, so an earlier reset fill cannot wipe them (DmC's loading screen
                          waited forever)
  regs_shader.h           SearchBinaryInfo trusts the vcc_hi literal offset only inside the 0x4000
                          window (bogus offset: crash "Shader binary info not found")
  launcher (Android)      CUSA01022 accepted, NTJobCode linked, DmC run-bionic settings, app id
                          com.lxnis.dmc, texts God of War III -> DmC, hidden touch buttons;
                          every run: touch layout from dmc_layout.json and images from dmc_assets/
                          (next to this script) when present
  desktop build fixes     upstream builds only Android: vk_presenter.h/.cpp frame-generation members
                          guarded by __ANDROID__, flatten_extended_userdata_pass.cpp x86-64 namespace
"""
import json
import sys
from pathlib import Path

MARK = 'dmc-android'

RUNTIME_DMC_C = r'''/* SPDX-License-Identifier: GPL-2.0-or-later
 * dmc-android: imports DmC Devil May Cry: Definitive Edition (CUSA01022, Unreal Engine 3) needs
 * beyond what God of War III uses. Ported from the bbport/SacredFire DmC work (dmc_windows_patch.py).
 * Offline console: NP is signed out, networking unplugged, dialogs finish at once (cancelled),
 * Ngs2 renders silence (the game's sound goes through AudioOut + Ajm).
 * Event flags and POSIX semaphores are real implementations. Handles the guest keeps are small
 * integer ids, never host pointers (the guest may pack pointers into 40 bits). */
#define _GNU_SOURCE
#include "runtime.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <pthread.h>
#include <semaphore.h>
#include <stdatomic.h>
#include <time.h>
#ifdef _WIN32
#include "compat_win.h"
#endif

#define ERR(n) ((int32_t)(UINT32_C(0x80020000)|(n)))
#define NP_SIGNED_OUT ((int32_t)0x80550006)
#define HTTP_NETWORK ((int32_t)0x80431063)
#define NET_CTL_NOT_CONNECTED ((int32_t)0x80412108)
#define SSL_NO_CERT ((int32_t)0x8095F007) /* libSceSsl error facility; exact code not verified */
#define DMC_LOG(what) do { static atomic_int n_; if (atomic_fetch_add(&n_,1)<4) printf("Runtime: dmc %s\n",what); } while (0)

static int32_t fail_posix(int e) { *runtime_errno()=runtime_guest_errno(e); return -1; }
static atomic_int next_id=1;
static int32_t new_id(void) { return atomic_fetch_add(&next_id,1); }

/* Waits use this clock for deadlines; winpthreads condition variables accept only REALTIME. */
#ifdef _WIN32
#define WAIT_CLOCK CLOCK_REALTIME
#else
#define WAIT_CLOCK CLOCK_MONOTONIC
#endif
static uint64_t now_ns(void) {
    struct timespec t; clock_gettime(WAIT_CLOCK,&t);
    return (uint64_t)t.tv_sec*1000000000+(uint64_t)t.tv_nsec;
}

/* ---- kernel ---- */
/* Names a memory range for Sony's debugger only. */
static ABI int32_t set_virtual_range_name(const void *address,uint64_t size,const char *name) {
    static atomic_int reported;
    if (atomic_fetch_add(&reported,1)<8)
        printf("Runtime: sceKernelSetVirtualRangeName(%p, 0x%llx, \"%s\")\n",address,(unsigned long long)size,name ? name : "");
    return 0;
}
/* NTJobCode.prx is linked into the image by link_modules.py: nothing to load. A module handle is
 * positive; *result is module_start's return value. */
static ABI int32_t load_start_module(const char *path,uint64_t args,const void *argp,uint32_t flags,
                                     const void *opt,int32_t *result) {
    static atomic_int next_handle=0x100;
    (void)args; (void)argp; (void)opt;
    const int32_t handle=atomic_fetch_add(&next_handle,1);
    printf("Runtime: sceKernelLoadStartModule(\"%s\", flags=0x%x) -> 0x%x (already linked)\n",path ? path : "",flags,handle);
    if (result) *result=0;
    return handle;
}
static ABI int32_t kernel_utimes(const char *path,const void *times) { (void)path; (void)times; return 0; }

/* ---- event flags (libkernel) ---- */
enum { EVF_FIFO=0x01, EVF_PRIO=0x02, EVF_SINGLE=0x10, EVF_MULTI=0x20 };
enum { EVF_AND=0x01, EVF_OR=0x02, EVF_CLEAR_ALL=0x10, EVF_CLEAR_PAT=0x20 };
#define EVF_MAX 1024
typedef struct {
    int used, multi, deleted, cancelled;
    unsigned waiters;
    uint64_t bits;
    uint32_t generation;
    char name[32];
    pthread_cond_t changed;
} EventFlag;
static EventFlag flags[EVF_MAX];
static pthread_mutex_t evf_lock=PTHREAD_MUTEX_INITIALIZER;
static EventFlag *evf_find(uint64_t handle) {
    return handle && handle<EVF_MAX && flags[handle].used && !flags[handle].deleted ? &flags[handle] : NULL;
}
static ABI int32_t evf_create(uint64_t *out,const char *name,uint32_t attr,uint64_t initial,const void *opt) {
    (void)opt;
    if (!out || !name || (attr & ~0x33u) || (attr&0x03)==0x03 || (attr&0x30)==0x30) return ERR(22);
    pthread_mutex_lock(&evf_lock);
    for (uint64_t i=1;i<EVF_MAX;++i) {
        EventFlag *f=&flags[i];
        if (f->used) continue;
        pthread_condattr_t ca;
        pthread_condattr_init(&ca);
#ifndef _WIN32
        pthread_condattr_setclock(&ca,WAIT_CLOCK);
#endif
        memset(f,0,sizeof(*f));
        pthread_cond_init(&f->changed,&ca);
        pthread_condattr_destroy(&ca);
        f->used=1; f->multi=(attr&EVF_MULTI)!=0; f->bits=initial;
        snprintf(f->name,sizeof(f->name),"%s",name);
        *out=i;
        pthread_mutex_unlock(&evf_lock);
        printf("Runtime: event flag %llu '%s' attr=0x%x initial=0x%llx\n",(unsigned long long)i,name,attr,(unsigned long long)initial);
        return 0;
    }
    pthread_mutex_unlock(&evf_lock);
    return ERR(12);
}
static void evf_release_if_unused(EventFlag *f) {
    if (f->deleted && !f->waiters) { pthread_cond_destroy(&f->changed); f->used=0; f->deleted=0; }
}
static ABI int32_t evf_delete(uint64_t handle) {
    pthread_mutex_lock(&evf_lock);
    EventFlag *f=evf_find(handle);
    if (!f) { pthread_mutex_unlock(&evf_lock); return ERR(3); }
    f->deleted=1; ++f->generation;
    pthread_cond_broadcast(&f->changed);
    evf_release_if_unused(f);
    pthread_mutex_unlock(&evf_lock);
    return 0;
}
static ABI int32_t evf_set(uint64_t handle,uint64_t pattern) {
    pthread_mutex_lock(&evf_lock);
    EventFlag *f=evf_find(handle);
    if (!f) { pthread_mutex_unlock(&evf_lock); return ERR(3); }
    f->bits|=pattern;
    pthread_cond_broadcast(&f->changed);
    pthread_mutex_unlock(&evf_lock);
    return 0;
}
static ABI int32_t evf_clear(uint64_t handle,uint64_t pattern) {
    pthread_mutex_lock(&evf_lock);
    EventFlag *f=evf_find(handle);
    if (!f) { pthread_mutex_unlock(&evf_lock); return ERR(3); }
    f->bits&=pattern;
    pthread_mutex_unlock(&evf_lock);
    return 0;
}
static int evf_match(const EventFlag *f,uint64_t pattern,uint32_t mode) {
    return (mode&EVF_AND) ? (f->bits&pattern)==pattern : (f->bits&pattern)!=0;
}
static void evf_consume(EventFlag *f,uint64_t pattern,uint32_t mode) {
    if (mode&EVF_CLEAR_ALL) f->bits=0;
    else if (mode&EVF_CLEAR_PAT) f->bits&=~pattern;
}
static int evf_mode_ok(uint64_t pattern,uint32_t mode) {
    const uint32_t how=mode&0x03, clear=mode&0x30;
    return pattern && (how==EVF_AND || how==EVF_OR) && clear!=0x30 && !(mode&~0x33u);
}
static ABI int32_t evf_wait(uint64_t handle,uint64_t pattern,uint32_t mode,uint64_t *result,uint32_t *timeout) {
    if (!evf_mode_ok(pattern,mode)) return ERR(22);
    pthread_mutex_lock(&evf_lock);
    EventFlag *f=evf_find(handle);
    if (!f) { pthread_mutex_unlock(&evf_lock); return ERR(3); }
    if (!f->multi && f->waiters) { pthread_mutex_unlock(&evf_lock); return ERR(1); } /* EPERM */
    const uint64_t deadline=timeout ? now_ns()+(uint64_t)*timeout*1000 : 0;
    const struct timespec end={.tv_sec=(time_t)(deadline/1000000000),.tv_nsec=(long)(deadline%1000000000)};
    const uint32_t generation=f->generation;
    int32_t status=0;
    ++f->waiters;
    for (;;) {
        /* Deleted or cancelled while waiting: EACCES / ECANCELED, even if the bits now match. */
        if (f->generation!=generation) { status=f->deleted ? ERR(13) : ERR(85); break; }
        if (evf_match(f,pattern,mode)) break;
        if (timeout && !*timeout) { status=ERR(60); break; }
        const int e=timeout ? pthread_cond_timedwait(&f->changed,&evf_lock,&end) : pthread_cond_wait(&f->changed,&evf_lock);
        if (e==ETIMEDOUT && f->generation==generation && !evf_match(f,pattern,mode)) { status=ERR(60); break; }
    }
    if (result) *result=f->bits;
    if (!status) evf_consume(f,pattern,mode);
    if (timeout) {
        const uint64_t now=now_ns();
        *timeout=status==ERR(60) || now>=deadline ? 0 : (uint32_t)((deadline-now)/1000);
    }
    --f->waiters;
    evf_release_if_unused(f);
    pthread_mutex_unlock(&evf_lock);
    return status;
}
static ABI int32_t evf_poll(uint64_t handle,uint64_t pattern,uint32_t mode,uint64_t *result) {
    if (!evf_mode_ok(pattern,mode)) return ERR(22);
    pthread_mutex_lock(&evf_lock);
    EventFlag *f=evf_find(handle);
    int32_t status=0;
    if (!f) status=ERR(3);
    else if (!f->multi && f->waiters) status=ERR(1);
    else {
        if (result) *result=f->bits;
        if (evf_match(f,pattern,mode)) evf_consume(f,pattern,mode);
        else status=ERR(16); /* EBUSY */
    }
    pthread_mutex_unlock(&evf_lock);
    return status;
}
static ABI int32_t evf_cancel(uint64_t handle,uint64_t pattern,int32_t *waiting) {
    pthread_mutex_lock(&evf_lock);
    EventFlag *f=evf_find(handle);
    if (!f) { pthread_mutex_unlock(&evf_lock); return ERR(3); }
    if (waiting) *waiting=(int32_t)f->waiters;
    f->bits=pattern; ++f->generation;
    pthread_cond_broadcast(&f->changed);
    pthread_mutex_unlock(&evf_lock);
    return 0;
}

/* ---- POSIX semaphores (libScePosix) ----
 * The guest's sem_t (8 bytes) holds an id into this table. */
#define PSEM_MAX 4096
static sem_t *psems[PSEM_MAX];
static pthread_mutex_t psem_lock=PTHREAD_MUTEX_INITIALIZER;
typedef struct { int64_t sec, nsec; } GuestTimespec; /* FreeBSD x86-64 */
static sem_t *psem(const uint64_t *sem) {
    if (!sem || !*sem || *sem>=PSEM_MAX) return NULL;
    pthread_mutex_lock(&psem_lock);
    sem_t *s=psems[*sem];
    pthread_mutex_unlock(&psem_lock);
    return s;
}
static ABI int32_t posix_sem_init(uint64_t *sem,int32_t pshared,uint32_t value) {
    (void)pshared;
    if (!sem) return fail_posix(EINVAL);
    sem_t *s=malloc(sizeof(*s));
    if (!s) return fail_posix(ENOMEM);
    if (sem_init(s,0,value)) { const int e=errno; free(s); return fail_posix(e); }
    pthread_mutex_lock(&psem_lock);
    for (uint64_t i=1;i<PSEM_MAX;++i) if (!psems[i]) {
        psems[i]=s; *sem=i;
        pthread_mutex_unlock(&psem_lock);
        return 0;
    }
    pthread_mutex_unlock(&psem_lock);
    sem_destroy(s); free(s);
    return fail_posix(ENOSPC);
}
static ABI int32_t posix_sem_destroy(uint64_t *sem) {
    sem_t *s=psem(sem);
    if (!s) return fail_posix(EINVAL);
    pthread_mutex_lock(&psem_lock); psems[*sem]=NULL; pthread_mutex_unlock(&psem_lock);
    sem_destroy(s); free(s); *sem=0;
    return 0;
}
static ABI int32_t posix_sem_wait(uint64_t *sem) {
    sem_t *s=psem(sem);
    if (!s) return fail_posix(EINVAL);
    while (sem_wait(s)) if (errno!=EINTR) return fail_posix(errno);
    return 0;
}
static ABI int32_t posix_sem_trywait(uint64_t *sem) {
    sem_t *s=psem(sem);
    if (!s) return fail_posix(EINVAL);
    return sem_trywait(s) ? fail_posix(errno) : 0;
}
/* Absolute CLOCK_REALTIME deadline. Windows: winpthreads rounds every timeout up to the timer
 * tick, and DmC's Bink sound thread paces video with polls (Bink cutscenes at 8 FPS); poll the
 * last 20 ms there instead (bbport-dmc-winsem). */
static int timed_wait(sem_t *s,const struct timespec *ts) {
#ifdef _WIN32
    for (unsigned round=0;;++round) {
        if (!sem_trywait(s)) return 0;
        if (errno!=EAGAIN && errno!=EBUSY && errno!=EINTR) return -1;
        struct timespec now; clock_gettime(CLOCK_REALTIME,&now);
        const int64_t left=(int64_t)(ts->tv_sec-now.tv_sec)*1000000000+(int64_t)(ts->tv_nsec-now.tv_nsec);
        if (left<=0) { errno=ETIMEDOUT; return -1; }
        if (left>20000000) {
            const int64_t until=(int64_t)now.tv_sec*1000000000+now.tv_nsec+left-20000000;
            struct timespec early={(time_t)(until/1000000000),(long)(until%1000000000)};
            if (!sem_timedwait(s,&early)) return 0;
            if (errno!=ETIMEDOUT && errno!=EINTR) return -1;
            continue;
        }
        compat_sleep_ns(round<16 ? 50000 : (uint64_t)(left<500000 ? left : 500000));
    }
#else
    int r;
    while ((r=sem_timedwait(s,ts)) && errno==EINTR) {}
    return r;
#endif
}
static ABI int32_t posix_sem_timedwait(uint64_t *sem,const GuestTimespec *deadline) {
    sem_t *s=psem(sem);
    if (!s || !deadline || deadline->nsec<0 || deadline->nsec>=1000000000) return fail_posix(EINVAL);
    const struct timespec ts={.tv_sec=(time_t)deadline->sec,.tv_nsec=(long)deadline->nsec};
    return timed_wait(s,&ts) ? fail_posix(errno) : 0;
}
static ABI int32_t posix_sem_post(uint64_t *sem) {
    sem_t *s=psem(sem);
    if (!s) return fail_posix(EINVAL);
    return sem_post(s) ? fail_posix(errno) : 0;
}
static ABI int32_t posix_sem_getvalue(uint64_t *sem,int32_t *value) {
    sem_t *s=psem(sem);
    if (!s || !value) return fail_posix(EINVAL);
    int v=0;
    if (sem_getvalue(s,&v)) return fail_posix(errno);
    *value=v; return 0;
}
/* No sockets exist (sceNet* are unreachable). */
static ABI int32_t no_socket(void) { DMC_LOG("accept/recv -> EBADF"); return fail_posix(EBADF); }

/* ---- NP: an offline console, signed out ---- */
static ABI int32_t np_signed_out(void) { DMC_LOG("NP call -> SIGNED_OUT"); return NP_SIGNED_OUT; }
static ABI int32_t ok(void) { return 0; }
static ABI int32_t np_new_id(void) { return new_id(); }
static ABI int32_t np_account_id(int32_t user,uint64_t *account) {
    (void)user;
    DMC_LOG("sceNpGetAccountId -> SIGNED_OUT");
    if (account) *account=0;
    return NP_SIGNED_OUT;
}
/* WaitAsync/PollAsync(request, *result): finished, with SIGNED_OUT as the request's result. */
static ABI int32_t np_finished_signed_out(int32_t request,int32_t *result) {
    (void)request;
    if (result) *result=NP_SIGNED_OUT;
    return 0;
}

/* ---- libSceNgs2: fake handles, silence ---- */
typedef struct { void *buffer; uint64_t size; uint32_t waveform_type, channels; } Ngs2RenderBuffer;
static ABI int32_t ngs2_system_create(const void *option,const void *allocator,uint64_t *handle) {
    (void)option; (void)allocator;
    DMC_LOG("sceNgs2SystemCreateWithAllocator (silent)");
    if (handle) *handle=0x4e475332; /* "NGS2" */
    return 0;
}
static ABI int32_t ngs2_rack_create(uint64_t system,uint32_t rack_id,const void *option,const void *allocator,uint64_t *handle) {
    static atomic_uint_fast64_t next=0x52000000;
    (void)system; (void)option; (void)allocator;
    if (handle) *handle=atomic_fetch_add(&next,1)+((uint64_t)rack_id<<8);
    return 0;
}
static ABI int32_t ngs2_rack_voice(uint64_t rack,uint32_t index,uint64_t *handle) {
    if (handle) *handle=(rack<<16)|(index+1);
    return 0;
}
static ABI int32_t ngs2_voice_flags(uint64_t voice,uint32_t *state) {
    (void)voice;
    if (state) *state=0; /* not playing */
    return 0;
}
static ABI int32_t ngs2_render(uint64_t system,Ngs2RenderBuffer *buffers,uint32_t count) {
    (void)system;
    for (uint32_t i=0;buffers && i<count;++i)
        if (buffers[i].buffer && buffers[i].size) memset(buffers[i].buffer,0,(size_t)buffers[i].size);
    return 0;
}
static ABI int32_t ngs2_parse_waveform(const void *data,uint64_t size,void *info) {
    (void)data; (void)size; (void)info;
    DMC_LOG("sceNgs2ParseWaveformData -> error (no decoder)");
    return (int32_t)0x804A0000; /* libSceNgs2 error facility; exact code not verified */
}

/* ---- common dialogs nobody needs offline: open, finished at once, cancelled ---- */
static ABI int32_t dialog_finished(void) { return 3; /* SCE_COMMON_DIALOG_STATUS_FINISHED */ }
static ABI int32_t dialog_result(int32_t *result) {
    if (result) *result=1; /* SCE_COMMON_DIALOG_RESULT_USER_CANCELED */
    return 0;
}

/* ---- system service, app content, voice, PlayGo ---- */
static ABI int32_t temp_mount2(uint32_t option,char *mount_point) {
    (void)option;
    DMC_LOG("sceAppContentTemporaryDataMount2 -> /temp0");
    if (mount_point) memcpy(mount_point,"/temp0",7); /* SceAppContentMountPoint: char[16]; /temp0 maps to the user directory */
    return 0;
}
static ABI int32_t playgo_eta(int32_t handle,const uint16_t *ids,uint32_t count,uint64_t *eta) {
    (void)handle; (void)ids; (void)count;
    if (eta) *eta=0; /* everything is installed */
    return 0;
}
static ABI int32_t playgo_todo_list(int32_t handle,void *list,uint32_t count,uint32_t *out) {
    (void)handle; (void)list; (void)count;
    if (out) *out=0;
    return 0;
}
static ABI int32_t playgo_prefetch(int32_t handle,const uint16_t *ids,uint32_t count,int32_t ignorable) {
    (void)handle; (void)ids; (void)count; (void)ignorable;
    return 0;
}

/* ---- network: unplugged ---- */
static ABI int32_t net_mac_address(uint8_t *mac,int32_t flags) {
    (void)flags;
    if (!mac) return (int32_t)0x80410116; /* NET EINVAL */
    static const uint8_t local[6]={0x02,0,0,0,0,0x01}; /* locally administered */
    memcpy(mac,local,6); return 0;
}
static ABI int32_t net_ether_ntostr(const uint8_t *mac,char *text,uint64_t size) {
    if (!mac || !text || size<18) return (int32_t)0x80410116;
    snprintf(text,(size_t)size,"%02x:%02x:%02x:%02x:%02x:%02x",mac[0],mac[1],mac[2],mac[3],mac[4],mac[5]);
    return 0;
}
static ABI int32_t net_sock_info(int32_t socket,void *info,int32_t count,int32_t flags) {
    (void)socket; (void)info; (void)count; (void)flags;
    return 0; /* no sockets: zero entries */
}
static ABI int32_t netctl_result(int32_t event,int32_t *error) {
    (void)event;
    if (error) *error=NET_CTL_NOT_CONNECTED;
    return 0;
}
static ABI int32_t http_network(void) { return HTTP_NETWORK; }
typedef struct { void *certs; int32_t count; } SslCaList;
static ABI int32_t https_ca_list(int32_t context,SslCaList *list) {
    (void)context;
    if (list) { list->certs=NULL; list->count=0; }
    return 0;
}
static ABI int32_t ssl_no_cert(void) { return SSL_NO_CERT; }

static const RuntimeExport exports[]={
    {"sceKernelSetVirtualRangeName",set_virtual_range_name},
    {"sceKernelLoadStartModule",load_start_module},
    {"sceKernelUtimes",kernel_utimes},
    {"sceKernelCreateEventFlag",evf_create}, {"sceKernelDeleteEventFlag",evf_delete},
    {"sceKernelSetEventFlag",evf_set}, {"sceKernelClearEventFlag",evf_clear},
    {"sceKernelWaitEventFlag",evf_wait}, {"sceKernelPollEventFlag",evf_poll},
    {"sceKernelCancelEventFlag",evf_cancel},
    {"sem_init",posix_sem_init}, {"sem_destroy",posix_sem_destroy}, {"sem_wait",posix_sem_wait},
    {"sem_trywait",posix_sem_trywait}, {"sem_timedwait",posix_sem_timedwait},
    {"sem_post",posix_sem_post}, {"sem_getvalue",posix_sem_getvalue},
    {"accept",no_socket}, {"recv",no_socket},
    /* libSceNpManager / NpAuth / NpUtility */
    {"sceNpGetAccountId",np_account_id}, {"sceNpGetAccountCountry",np_signed_out},
    {"sceNpCreateRequest",np_new_id},
    {"sceNpInGameMessageInitialize",np_new_id}, {"sceNpInGameMessageCreateHandle",np_new_id},
    {"sceNpInGameMessagePrepare",np_signed_out}, {"sceNpInGameMessageSendData",np_signed_out},
    {"sceNpInGameMessageDeleteHandle",ok}, {"sceNpInGameMessageTerminate",ok},
    {"sceNpAuthCreateRequest",np_new_id}, {"sceNpAuthWaitAsync",np_finished_signed_out},
    {"sceNpLookupCreateRequest",np_new_id}, {"sceNpLookupWaitAsync",np_signed_out},
    {"sceNpBandwidthTestInitStart",np_signed_out}, {"sceNpBandwidthTestGetStatus",np_signed_out},
    {"sceNpBandwidthTestAbort",ok}, {"sceNpBandwidthTestShutdown",np_signed_out},
    /* libSceNpTus */
    {"sceNpTusCreateNpTitleCtx",np_new_id}, {"sceNpTssCreateNpTitleCtx",np_new_id},
    {"sceNpTusCreateRequest",np_new_id}, {"sceNpTusDeleteNpTitleCtx",ok},
    {"sceNpTusDeleteRequest",ok}, {"sceNpTusAbortRequest",ok},
    {"sceNpTusPollAsync",np_signed_out}, {"sceNpTusGetDataAsync",np_signed_out},
    {"sceNpTusSetDataAsync",np_signed_out}, {"sceNpTssGetDataAsync",np_signed_out},
    {"sceNpTusGetMultiSlotVariableAsync",np_signed_out}, {"sceNpTusSetMultiSlotVariableAsync",np_signed_out},
    /* libSceNpScore (asynchronous variants; the rest is in runtime_services.c) */
    {"sceNpScoreGetGameDataAsync",np_signed_out}, {"sceNpScoreGetRankingByNpIdAsync",np_signed_out},
    {"sceNpScoreGetRankingByRangeAsync",np_signed_out}, {"sceNpScoreRecordGameDataAsync",np_signed_out},
    {"sceNpScoreRecordScoreAsync",np_signed_out}, {"sceNpScorePollAsync",np_finished_signed_out},
    /* libSceNpWebApi */
    {"sceNpWebApiCreateHandle",np_new_id}, {"sceNpWebApiDeleteHandle",ok},
    {"sceNpWebApiAddHttpRequestHeader",np_signed_out},
    {"sceNpWebApiCreateServicePushEventFilter",np_signed_out}, {"sceNpWebApiDeleteServicePushEventFilter",ok},
    {"sceNpWebApiRegisterServicePushEventCallback",np_signed_out},
    {"sceNpWebApiUnregisterServicePushEventCallback",ok},
    {"sceNpMatching2SignalingGetLocalNetInfo",np_signed_out},
    /* libSceNpCommerce */
    {"sceNpCommerceDialogClose",ok}, {"sceNpCommerceDialogGetResult",dialog_result},
    {"sceNpCommerceShowPsStoreIcon",ok}, {"sceNpCommerceHidePsStoreIcon",ok},
    /* libSceNgs2 */
    {"sceNgs2SystemCreateWithAllocator",ngs2_system_create}, {"sceNgs2RackCreateWithAllocator",ngs2_rack_create},
    {"sceNgs2RackGetVoiceHandle",ngs2_rack_voice}, {"sceNgs2VoiceGetStateFlags",ngs2_voice_flags},
    {"sceNgs2SystemRender",ngs2_render}, {"sceNgs2VoiceControl",ok},
    {"sceNgs2RackDestroy",ok}, {"sceNgs2SystemDestroy",ok},
    {"sceNgs2ParseWaveformData",ngs2_parse_waveform},
    /* dialogs */
    {"sceNpFriendListDialogInitialize",ok}, {"sceNpFriendListDialogOpen",ok},
    {"sceNpFriendListDialogUpdateStatus",dialog_finished}, {"sceNpFriendListDialogGetResult",dialog_result},
    {"sceNpFriendListDialogTerminate",ok},
    {"sceGameCustomDataDialogInitialize",ok}, {"sceGameCustomDataDialogOpen",ok},
    {"sceGameCustomDataDialogUpdateStatus",dialog_finished}, {"sceGameCustomDataDialogGetResult",dialog_result},
    {"sceGameCustomDataDialogTerminate",ok},
    /* system service, app content, voice, PlayGo */
    {"sceSystemServiceShowDisplaySafeAreaSettings",ok},
    {"sceAppContentTemporaryDataMount2",temp_mount2}, {"sceAppContentTemporaryDataFormat",ok},
    {"sceVoiceSetMuteFlag",ok}, {"sceVoiceSetVolume",ok},
    {"scePlayGoGetEta",playgo_eta}, {"scePlayGoGetToDoList",playgo_todo_list}, {"scePlayGoPrefetch",playgo_prefetch},
    /* network, HTTP, SSL */
    {"sceNetGetMacAddress",net_mac_address}, {"sceNetEtherNtostr",net_ether_ntostr},
    {"sceNetGetSockInfo",net_sock_info}, {"sceNetCtlGetResult",netctl_result},
    {"sceHttpGetAllResponseHeaders",http_network},
    {"sceHttpsGetCaList",https_ca_list}, {"sceHttpsFreeCaList",ok}, {"sceHttpsLoadCert",ok},
    {"sceSslGetSubjectName",ssl_no_cert}, {"sceSslGetIssuerName",ssl_no_cert},
    {"sceSslGetNameEntryCount",ssl_no_cert}, {"sceSslGetNameEntryInfo",ssl_no_cert},
    {"sceSslGetSerialNumber",ssl_no_cert}, {"sceSslFreeSslCertName",ok},
};
uintptr_t runtime_dmc_resolve(const char *name) { return RUNTIME_LOOKUP(exports,name); }
'''


def load(path):
    raw = path.read_bytes().decode('utf-8')
    return raw.replace('\r\n', '\n'), '\r\n' in raw


def save(path, text, crlf):
    path.write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))


def replace_once(text, old, new, what):
    n = text.count(old)
    if n != 1:
        sys.exit(f'ERROR: {what}: anchor found {n} times (expected 1). The tree differs from gow3_android '
                 '046791d; nothing was written for this file.')
    return text.replace(old, new)


# ---- runtime.h / runtime.c ------------------------------------------------------------------
def patch_header(text):
    return replace_once(text, 'void runtime_thread_attach_host(const char *name);\n#endif',
                        'void runtime_thread_attach_host(const char *name);\n'
                        '/* dmc-android: DmC imports beyond GoW3 (src/runtime_dmc.c). */\n'
                        'uintptr_t runtime_dmc_resolve(const char *name);\n#endif', 'runtime.h end')


def patch_runtime(text):
    return replace_once(text, '    return gow3gpu_resolve(name);\n}',
                        '    uintptr_t gpu = gow3gpu_resolve(name);\n    if (gpu) return gpu;\n'
                        '    return runtime_dmc_resolve(name); /* dmc-android */\n}', 'runtime_resolve tail')


# ---- runtime_thread.c -----------------------------------------------------------------------
THREAD_FUNCS = r'''/* ---- dmc-android: DmC (Unreal Engine 3) ---- */
/* The guest thread id, first field of the ScePthread handle, not the host's. */
static ABI int32_t thread_getthreadid(void) { return (int32_t)runtime_thread_current()->tid; }
typedef struct { int32_t priority; } GuestSchedParam;
/* Priorities and policies are recorded, not enforced (no PS4 scheduler); errors are errno. */
static int32_t getschedparam(GuestThread *t,int32_t *policy,GuestSchedParam *param) {
    if (!find_thread(t)) return 3;
    if (!policy || !param) return 22;
    *policy=t->attr.policy; param->priority=t->attr.prio; return 0;
}
static int32_t setschedparam(GuestThread *t,int32_t policy,const GuestSchedParam *param) {
    if (!find_thread(t)) return 3;
    if (!param || policy<1 || policy>3) return 22;
    t->attr.policy=policy; t->attr.prio=param->priority; return 0;
}
static ABI int32_t sce_getschedparam(GuestThread *t,int32_t *policy,GuestSchedParam *param) {
    const int32_t e=getschedparam(t,policy,param); return e ? ERR(e) : 0;
}
static ABI int32_t sce_setschedparam(GuestThread *t,int32_t policy,const GuestSchedParam *param) {
    const int32_t e=setschedparam(t,policy,param); return e ? ERR(e) : 0;
}
static ABI int32_t posix_getschedparam(GuestThread *t,int32_t *policy,GuestSchedParam *param) { return getschedparam(t,policy,param); }
static ABI int32_t posix_setschedparam(GuestThread *t,int32_t policy,const GuestSchedParam *param) { return setschedparam(t,policy,param); }
/* No asynchronous cancellation of host threads: logged, the thread keeps running. */
static ABI int32_t thread_cancel(GuestThread *t) {
    if (!find_thread(t)) return ERR(3);
    printf("Runtime: scePthreadCancel('%s') ignored (cancellation not supported)\n",t->name);
    return 0;
}
static const RuntimeExport dmc_exports[]={
    {"scePthreadGetthreadid",thread_getthreadid},
    {"scePthreadGetschedparam",sce_getschedparam}, {"scePthreadSetschedparam",sce_setschedparam},
    {"pthread_getschedparam",posix_getschedparam}, {"pthread_setschedparam",posix_setschedparam},
    {"scePthreadCancel",thread_cancel},
};

uintptr_t runtime_thread_resolve(const char *name) {'''


def patch_thread(text):
    text = replace_once(text, '''typedef struct GuestThread {
    /* Guest-visible TCB is allocated separately; this is the ScePthread handle. */
''', '''typedef struct GuestThread {
    /* dmc-android: first field = thread id, as FreeBSD's struct pthread. Guest code reads it
     * straight from the handle (UE3: ThreadID = *(int *)handle after scePthreadCreate), so it
     * equals scePthreadGetthreadid() and is set before the thread exists. */
    int64_t tid;
    /* Guest-visible TCB is allocated separately; this is the ScePthread handle. */
''', 'struct GuestThread')
    text = replace_once(text, '''static GuestThread *new_thread(void) {
    GuestThread *t=calloc(1,sizeof(*t));
    if (!t) return NULL;
''', '''static int64_t next_tid=100000; /* dmc-android: FreeBSD thread ids start at 100000 */
static GuestThread *new_thread(void) {
    GuestThread *t=calloc(1,sizeof(*t));
    if (!t) return NULL;
    t->tid=__atomic_fetch_add(&next_tid,1,__ATOMIC_RELAXED);
''', 'new_thread')
    text = replace_once(text, 'uintptr_t runtime_thread_resolve(const char *name) {', THREAD_FUNCS,
                        'runtime_thread_resolve')
    text = replace_once(text, '''        if (!strcmp(name,table[i].nid)) return (uintptr_t)table[i].fn;
    return 0;
}
void runtime_thread_report(void) {''', '''        if (!strcmp(name,table[i].nid)) return (uintptr_t)table[i].fn;
    return RUNTIME_LOOKUP(dmc_exports,name); /* dmc-android */
}
void runtime_thread_report(void) {''', 'runtime_thread_resolve tail')
    return text


# ---- import_names.inc -----------------------------------------------------------------------
def patch_import_names(text, link_json, nid_db):
    names = {}
    for line in nid_db.read_text(encoding='utf-8', errors='replace').splitlines():
        parts = line.split()
        if len(parts) == 2:
            names.setdefault(parts[0], parts[1])
    data = json.loads(link_json.read_text(encoding='utf-8'))
    imports = data.get('unresolved_imports') or []
    have = set()
    for line in text.splitlines():
        if line.startswith('{"'):
            have.add(line[2:line.index('"', 2)])
    added, unnamed = [], 0
    for full in imports:
        nid, _, lib = full.partition('#')
        # runtime.c looks NID#libScePosix up as NID#libkernel (same contracts).
        key = f'{nid}#libkernel' if lib == 'libScePosix' else full
        name = names.get(nid)
        if not name:
            unnamed += 1
            continue
        if key in have or '"' in name or '\\' in name:
            continue
        have.add(key)
        added.append(f'{{"{key}","{name}"}},')
    print(f'src/import_names.inc: {len(added)} DmC names added ({unnamed} imports without a known name)')
    block = '/* dmc-android: names of DmC (CUSA01022) imports, from link.json and the NID database. */\n'
    return text.rstrip('\n') + '\n' + block + '\n'.join(added) + '\n'


# ---- liverpool.cpp --------------------------------------------------------------------------
ZPASS_FN = '''// dmc-android: occlusion counters with predication off, written in recording order. A query reset
// (DMA fill of the results with zero) runs on the recording thread; written at decode time the
// counters could land first and be wiped by the fill (DmC's loading screen waited forever).
struct ZpassFixedEvent {
    VAddr address;
    u32 pairs;
    u64 value;
};
void RunZpassFixed(Vulkan::Rasterizer& rasterizer, const u8* data) {
    (void)rasterizer;
    ZpassFixedEvent event;
    std::memcpy(&event, data, sizeof(event));
    u64* results = reinterpret_cast<u64*>(event.address);
    for (u32 i = 0; i < event.pairs; ++i, results += 2) {
        *results = event.value;
    }
}

void RunDmaData(Vulkan::Rasterizer& rasterizer, const u8* data) {'''

ZPASS_OLD = '''                    // gow3: predication off: keep the previous counter simulation.
                    static constexpr u64 OcclusionCounterValidMask = 0x8000000000000000ULL;
                    static constexpr u64 OcclusionCounterStep = 0x2FFFFFFULL;
                    u64* results = event->Address<u64*>();
                    for (s32 i = 0; i < num_counter_pairs; ++i, results += 2) {
                        *results = pixel_counter | OcclusionCounterValidMask;
                    }
                    pixel_counter += OcclusionCounterStep;'''
ZPASS_NEW = '''                    // gow3: predication off: keep the previous counter simulation.
                    static constexpr u64 OcclusionCounterValidMask = 0x8000000000000000ULL;
                    static constexpr u64 OcclusionCounterStep = 0x2FFFFFFULL;
                    if (rasterizer) {
                        // dmc-android: in recording order, after an earlier reset fill.
                        const ZpassFixedEvent fixed{event->Address<VAddr>(), u32(num_counter_pairs),
                                                    pixel_counter | OcclusionCounterValidMask};
                        if (rasterizer->RunInOrder(&RunZpassFixed, &fixed, sizeof(fixed),
                                                   Gow3Toggle::PipelinedMemoryWrites)) {
                            rasterizer->NotePendingGpuWrite(fixed.address, u64(fixed.pairs) * 16);
                        }
                    } else {
                        u64* results = event->Address<u64*>();
                        for (s32 i = 0; i < num_counter_pairs; ++i, results += 2) {
                            *results = pixel_counter | OcclusionCounterValidMask;
                        }
                    }
                    pixel_counter += OcclusionCounterStep;'''


def patch_liverpool(text):
    if '#include <cstring>' not in text:
        text = replace_once(text, '#include <chrono>\n', '#include <chrono>\n#include <cstring>\n', 'includes')
    text = replace_once(text, 'void RunDmaData(Vulkan::Rasterizer& rasterizer, const u8* data) {', ZPASS_FN, 'RunDmaData')
    return replace_once(text, ZPASS_OLD, ZPASS_NEW, 'ZPASS_DONE loop')


def patch_regs_shader(text):
    return replace_once(text, '''    if (code[0] == token_mov_vcchi) {
        const auto* info = std::bit_cast<const BinaryInfo*>(code + (code[1] + 1) * 2);''', '''    // dmc-android: the literal offset is trusted only inside the search window; a bogus one sent
    // the read outside guest memory ("Shader binary info not found"), so it falls back to the search.
    if (code[0] == token_mov_vcchi && (u64(code[1]) + 1) * 2 < 0x4000) {
        const auto* info = std::bit_cast<const BinaryInfo*>(code + (code[1] + 1) * 2);''', 'SearchBinaryInfo')


# ---- desktop build fixes (gow3_android ships no desktop build; Android-only code leaks) ----------
def patch_presenter(text):
    return replace_once(text, '''    void PollLsfgState();
    void ApplyLsfgState(const Gow3LsfgState::State& next);
    void ApplyLsfgOutputMode();
    void ApplyFramesCap();
    bool PresentWithLsfg(Frame* frame);
''', '''#ifdef __ANDROID__ // dmc-android: defined only for Android (vk_presenter.cpp), desktop build
    void PollLsfgState();
    void ApplyLsfgState(const Gow3LsfgState::State& next);
    void ApplyLsfgOutputMode();
    void ApplyFramesCap();
    bool PresentWithLsfg(Frame* frame);
#endif
''', 'Presenter lsfg declarations')


def patch_presenter_cpp(text):
    return replace_once(text, '''      lsfg_requested{Gow3LsfgState::Initial()}, lsfg_watch{lsfg_requested},
      lsfg{Lsfg::Create(instance, lsfg_requested)},
      swapchain{instance, window, lsfg ? lsfg->Multiplier() : 0},
''', '''#ifdef __ANDROID__
      lsfg_requested{Gow3LsfgState::Initial()}, lsfg_watch{lsfg_requested},
      lsfg{Lsfg::Create(instance, lsfg_requested)},
      swapchain{instance, window, lsfg ? lsfg->Multiplier() : 0},
#else
      swapchain{instance, window}, // dmc-android: desktop swapchain, no frame generation
#endif
''', 'Presenter constructor')


def patch_srt_pass(text):
    return replace_once(text, '''    return true;
}

#else

namespace {
// Portable SRT bytecode''', '''    return true;
}

} // namespace (dmc-android: the x86-64 path left it open; only ARM64 was built upstream)

#else

namespace {
// Portable SRT bytecode''', 'SRT x86-64 namespace')


def patch_vk_instance(text):
    text = replace_once(text, '#include <boost/container/static_vector.hpp>\n',
                        '#include <cstdlib>\n#include <cstring>\n#include <boost/container/static_vector.hpp>\n', 'vk_instance includes')
    return replace_once(text, '''        case vk::Format::eD16UnormS8Uint:
            if (IsFormatSupported(vk::Format::eD24UnormS8Uint, flags)) {''', '''        case vk::Format::eD16UnormS8Uint:
            // dmc-android: GOW3_D16S8=d32 tries D32S8 first (DmC's shadows on NVIDIA/Adreno, which
            // have no D16S8: compare with the default D24S8).
            if (static const bool d32 = [] {
                    const char* env = std::getenv("GOW3_D16S8");
                    return env && std::strcmp(env, "d32") == 0;
                }();
                d32 && IsFormatSupported(vk::Format::eD32SfloatS8Uint, flags)) {
                return vk::Format::eD32SfloatS8Uint;
            }
            if (IsFormatSupported(vk::Format::eD24UnormS8Uint, flags)) {''', 'D16S8 fallback')


# ---- Android launcher: DmC instead of God of War III ------------------------------------------
DMC_PATCH_XML = """<?xml version='1.0' encoding='utf-8'?>
<Patch>
    <TitleID>
        <ID>CUSA01022</ID>
    </TitleID>
    <!-- dmc-android: DmC Devil May Cry: Definitive Edition. No eboot patches: the launcher's catalogue
         needs this file to accept the title. dmc-android-reso: the "Resolution Patch" entries carry no
         lines; they only offer 720p/540p in the launcher (run-bionic.sh -> ScreenPercentage). -->
    <Metadata Title="DmC Devil May Cry: Definitive Edition" Name="Resolution Patch - 720p" Note="Sets the engine&apos;s default render size (a static 1920x1080 record in the eboot&apos;s data) to 1280x720. Experimental; the whole frame, UI included, renders at 1280x720 and is scaled to the screen." Author="dmc-android-reso2" PatchVer="1.0" AppVer="01.00" AppElf="eboot.bin" isEnabled="false" Validation="dmc-data-resolution">
        <PatchList>
            <Line Type="bytes" Address="0x337d5e0" Value="00050000d0020000" Pattern="80 07 00 00 38 04 00 00 ff ff ff ff ff ff ff ff 01 00 00 00" At="0" />
        </PatchList>
    </Metadata>
    <Metadata Title="DmC Devil May Cry: Definitive Edition" Name="Resolution Patch - 540p" Note="Sets the engine&apos;s default render size (a static 1920x1080 record in the eboot&apos;s data) to 960x540. Experimental; the whole frame, UI included, renders at 960x540 and is scaled to the screen." Author="dmc-android-reso2" PatchVer="1.0" AppVer="01.00" AppElf="eboot.bin" isEnabled="false" Validation="dmc-data-resolution">
        <PatchList>
            <Line Type="bytes" Address="0x337d5e0" Value="c00300001c020000" Pattern="80 07 00 00 38 04 00 00 ff ff ff ff ff ff ff ff 01 00 00 00" At="0" />
        </PatchList>
    </Metadata>
    <Metadata Title="DmC Devil May Cry: Definitive Edition" Name="Resolution Patch - 720p" Note="Sets the engine&apos;s default render size (a static 1920x1080 record in the eboot&apos;s data) to 1280x720. Experimental; the whole frame, UI included, renders at 1280x720 and is scaled to the screen." Author="dmc-android-reso2" PatchVer="1.0" AppVer="01.03" AppElf="eboot.bin" isEnabled="false" Validation="dmc-data-resolution">
        <PatchList>
            <Line Type="bytes" Address="0x337d5e0" Value="00050000d0020000" Pattern="80 07 00 00 38 04 00 00 ff ff ff ff ff ff ff ff 01 00 00 00" At="0" />
        </PatchList>
    </Metadata>
    <Metadata Title="DmC Devil May Cry: Definitive Edition" Name="Resolution Patch - 540p" Note="Sets the engine&apos;s default render size (a static 1920x1080 record in the eboot&apos;s data) to 960x540. Experimental; the whole frame, UI included, renders at 960x540 and is scaled to the screen." Author="dmc-android-reso2" PatchVer="1.0" AppVer="01.03" AppElf="eboot.bin" isEnabled="false" Validation="dmc-data-resolution">
        <PatchList>
            <Line Type="bytes" Address="0x337d5e0" Value="c00300001c020000" Pattern="80 07 00 00 38 04 00 00 ff ff ff ff ff ff ff ff 01 00 00 00" At="0" />
        </PatchList>
    </Metadata>
</Patch>
"""

DMC_MODULES = 'listOf("libc.prx", "libSceFios2.prx", "../Binaries/ntjobcode/ORBIS/Submission/NTJobCode.prx")'


def patch_catalog(text):
    text = replace_once(text, '''            "CUSA01720" to setOf("01.02"), "CUSA01740" to setOf("01.00", "01.02"),
        )''', '''            "CUSA01720" to setOf("01.02"), "CUSA01740" to setOf("01.00", "01.02"),
            "CUSA01022" to setOf("01.00", "01.03"), // dmc-android: DmC Definitive Edition (no patches)
        )''', 'PatchCatalog versions')
    return replace_once(text, '''            require(patches.isNotEmpty() && patches.map { it.name }.distinct().size == patches.size)''',
                        '''            // dmc-android: DmC has no patches, so an empty list is valid.
            require(patches.map { it.name }.distinct().size == patches.size)''', 'PatchCatalog parse')


def patch_folder_manager(text):
    return replace_once(text, '''            "CUSA01363", "CUSA03179", "CUSA03014", "CUSA03023")''',
                        '''            "CUSA01363", "CUSA03179", "CUSA03014", "CUSA03023", "CUSA01022") // dmc-android''',
                        'GameFolderManager SERIALS')


def patch_game_activity(text):
    return replace_once(text, '''        "CUSA01363","CUSA03179","CUSA03014","CUSA03023"};''',
                        '''        "CUSA01363","CUSA03179","CUSA03014","CUSA03023","CUSA01022"}; // dmc-android''',
                        'GameActivity SERIALS')


def patch_prepare_kt(text):
    return replace_once(text, '''            ?.filter { it.isNotEmpty() }
            ?: DEFAULT_LINKED_MODULES)''', '''            ?.filter { it.isNotEmpty() }
            // dmc-android: DmC links Ninja Theory's job module too (path relative to sce_module/).
            ?: if (catalog.titleId == "CUSA01022") ''' + DMC_MODULES + ''' else DEFAULT_LINKED_MODULES)''',
                        'Gow3Prepare modules')


RUN_BIONIC_DMC = r'''fi
# ---- dmc-android: DmC (CUSA01022) ----
# Vulkan recording on the calling thread and no pipelined draw stage (desktop: crash in
# vkCmdEndRendering from DrawPipe), no GoW3 object motion, D32S8 for the game's D16S8 depth.
# Every GPU optimization off at first start (with them on DmC's textures were corrupt); the
# file is the live toggle mask (250 ms), kept once it exists.
if [ "${GOW3_GAME_TITLE:-}" = CUSA01022 ]; then
    export GOW3_VK_RECORD_THREAD=${GOW3_VK_RECORD_THREAD:-0} GOW3_DRAW_PIPE=${GOW3_DRAW_PIPE:-0}
    export GOW3_OBJECT_MOTION=${GOW3_OBJECT_MOTION:-0} GOW3_D16S8=${GOW3_D16S8:-d32}
    [ -s "$data_root/gow3.toggles" ] || echo 576460749083246591 > "$data_root/gow3.toggles"
    echo "DmC: record thread $GOW3_VK_RECORD_THREAD, draw pipe $GOW3_DRAW_PIPE, D16S8 $GOW3_D16S8, toggles $(cat "$data_root/gow3.toggles")"
fi
setting() { sed -n "s/^$1=//p" "$GOW3_CONFIG" 2>/dev/null | tail -n 1; }'''


def patch_run_bionic(text):
    return replace_once(text, '''fi
setting() { sed -n "s/^$1=//p" "$GOW3_CONFIG" 2>/dev/null | tail -n 1; }''', RUN_BIONIC_DMC, 'run-bionic DmC block')


DMC_APP_ID = 'com.lxnis.dmc'


def patch_gradle(text):
    return replace_once(text, '        applicationId = "com.gow3.android.bionic"',
                        f'        applicationId = "{DMC_APP_ID}" // dmc-android', 'applicationId')


def patch_manifest(text):
    # JSON: no comments; the marker sits in a profile value.
    text = replace_once(text, '"application_id": "com.gow3.android.bionic"', f'"application_id": "{DMC_APP_ID}"',
                        'manifest application_id')
    return replace_once(text, '"profile": "release-bionic"', '"profile": "release-bionic-dmc-android"', 'manifest profile')


def patch_app_name(name):
    def fn(text):
        return replace_once(text, f'<string name="app_name">{name}</string>',
                            f'<string name="app_name">{name.replace("God of War III", "DmC")}</string><!-- dmc-android -->',
                            'app_name')
    return fn


DMC_MASK = '575334852396589056'  # DrawPreparation (bit 13) + GoW3 scene/TAA features (bits 50-58) off
MASK_OLD = '    [ -s "$data_root/gow3.toggles" ] || echo 576460749083246591 > "$data_root/gow3.toggles"'
MASK_NEW = (
    '    # dmc-android-mask2: bisected on the desktop: DrawPreparation (bit 13) corrupts DmC\'s textures;\n'
    '    # bits 50-58 are GoW3 scene/TAA features. The earlier all-off mask is replaced; a mask the\n'
    '    # player set otherwise is kept.\n'
    '    case "$(cat "$data_root/gow3.toggles" 2>/dev/null)" in\n'
    "        ''|576460749083246591) echo " + DMC_MASK + ' > "$data_root/gow3.toggles" ;;\n'
    '    esac'
)


def patch_run_bionic_mask(text):
    return replace_once(text, MASK_OLD, MASK_NEW, 'run-bionic toggles mask')


# ---- touch controls: hidden buttons, default sizes, layout from dmc_layout.json -----------------
TOUCH_NAMES = ["l2", "l1", "touchpad", "options", "r1", "r2", "up", "left", "right", "down",
               "triangle", "circle", "cross", "square", "leftstick", "l3", "r3", "rightstick"]
TOUCH_DEFAULT = [[87, 105], [213, 105], [640, 105], [773, 105], [1067, 105], [1193, 105],
                 [160, 395], [90, 465], [230, 465], [160, 535], [1120, 405], [1190, 475], [1120, 545],
                 [1050, 475], [320, 612], [420, 614], [860, 614], [960, 612]]
DEFAULT_BLOCK_OLD = '''    private static final float[][] DEFAULT={
        {87,105},{213,105},{640,105},{773,105},{1067,105},{1193,105},
        {160,395},{90,465},{230,465},{160,535},
        {1120,405},{1190,475},{1120,545},{1050,475},
        {320,612},{420,614},{860,614},{960,612}
    };
'''
LAYOUT_BEGIN = '    // dmc-android-layout-begin'
LAYOUT_END = '    // dmc-android-layout-end\n'


def touch_layout_block(layout):
    """DEFAULT / DEFAULT_SIZE / HIDDEN for the overlay, from the editor's JSON (or upstream's)."""
    xy, size, hidden = [], [], []
    buttons = (layout or {}).get('buttons', {})
    for i, name in enumerate(TOUCH_NAMES):
        b = buttons.get(name, {})
        x = float(b.get('x', TOUCH_DEFAULT[i][0]))
        y = float(b.get('y', TOUCH_DEFAULT[i][1]))
        s = min(2.0, max(0.6, float(b.get('size', 1))))
        xy.append(f'{{{x:g}f,{y:g}f}}')
        size.append(f'{s:g}f')
        if b.get('hidden'):
            hidden.append(f'"{name}"')
    rows = ',\n        '.join(','.join(xy[i:i + 6]) for i in range(0, len(xy), 6))
    return (LAYOUT_BEGIN + ' (written by dmc_android_patch.py from dmc_layout.json; edit with the\n'
            '    // DmC Touch Layout page, not here)\n'
            '    private static final float[][] DEFAULT={\n        ' + rows + '\n    };\n'
            '    private static final float[] DEFAULT_SIZE={' + ','.join(size) + '};\n'
            '    private static final Set<String> HIDDEN=new java.util.HashSet<>(java.util.Arrays.asList('
            + ','.join(hidden) + '));\n' + LAYOUT_END)


def patch_touch(text):
    text = replace_once(text, DEFAULT_BLOCK_OLD, touch_layout_block(None), 'TouchControllerOverlay DEFAULT')
    text = replace_once(text, 'sizes.put(name,prefs.overlaySize(name,1f));',
                        'sizes.put(name,prefs.overlaySize(name,DEFAULT_SIZE[i]));', 'overlay default size')
    text = replace_once(text, '            sizes.put(NAMES[i],1f);', '            sizes.put(NAMES[i],DEFAULT_SIZE[i]);',
                        'overlay reset size')
    text = replace_once(text, '        if (!editing && distance(x,y,dpad)<112*k &&',
                        '        if (!editing && !HIDDEN.contains("up") && distance(x,y,dpad)<112*k &&', 'dpad hidden')
    text = replace_once(text, '''        for (String name:NAMES) {
            PointF p=center(name); float s=size(name);''', '''        for (String name:NAMES) {
            if (HIDDEN.contains(name)) continue; // dmc-android: hidden in dmc_layout.json
            PointF p=center(name); float s=size(name);''', 'hit hidden')
    for head, what in (('    private void circle(Canvas c,String name,float r,String label,int accent) {\n', 'circle'),
                       ('    private void rectangle(Canvas c,String name,float width,String label) {\n', 'rectangle'),
                       ('    private void drawStick(Canvas c,String name) {\n', 'stick')):
        text = replace_once(text, head, head + '        if (HIDDEN.contains(name)) return;\n', f'draw {what} hidden')
    return text


def sync_touch_layout(path, layout_json):
    """Rewrites the layout block every run: dmc_layout.json may change between builds."""
    text, crlf = load(path)
    if LAYOUT_BEGIN not in text:
        return
    layout = None
    if layout_json.is_file():
        layout = json.loads(layout_json.read_text(encoding='utf-8'))
        if layout.get('format') != 'dmc-touch-layout':
            sys.exit(f'ERROR: {layout_json} is not a layout from the DmC Touch Layout page.')
    start = text.index(LAYOUT_BEGIN)
    end = text.index(LAYOUT_END, start) + len(LAYOUT_END)
    new = text[:start] + touch_layout_block(layout) + text[end:]
    if new != text:
        save(path, new, crlf)
    hidden = [n for n, b in (layout or {}).get('buttons', {}).items() if b.get('hidden')]
    print(f'touch layout: {"from " + str(layout_json) if layout else "upstream defaults"}'
          f'{"; hidden: " + ", ".join(hidden) if hidden else ""}')


# ---- launcher text: DmC instead of God of War III ---------------------------------------------
TEXT_MARK = 'dmc-android-text'


def patch_strings_en(text):
    text = text.replace('<resources>\n', '<resources>\n    <!-- dmc-android-text: God of War III -> DmC -->\n', 1)
    text = text.replace('the God of War III Remastered experience', 'DmC Devil May Cry: Definitive Edition')
    text = text.replace('God of War III', 'DmC').replace('CUSA01740', 'CUSA01022')
    return text


def patch_strings_zh(text):
    text = text.replace('<resources>\n', '<resources>\n    <!-- dmc-android-text: 战神 III -> DmC -->\n', 1)
    text = text.replace('《战神 III 重制版》', '《DmC 鬼泣：决定版》').replace('《战神 III》', '《DmC》')
    text = text.replace('God of War III', 'DmC').replace('CUSA01740', 'CUSA01022')
    return text


def patch_game_activity_text(text):
    text = replace_once(text, '''            "Choose your God of War III game folder (e.g. CUSA01740, the folder with eboot.bin).");''',
                        '''            "Choose your DmC game folder (e.g. CUSA01022, the folder with eboot.bin)."); // dmc-android-text''',
                        'GameActivity folder prompt')
    text = replace_once(text, '''            .setMessage("Select the extracted game folder (e.g. CUSA01740 or CUSA00900, which contains eboot.bin) or the folder "''',
                        '''            .setMessage("Select the extracted game folder (e.g. CUSA01022, which contains eboot.bin) or the folder "''',
                        'GameActivity folder dialog')
    # Remaining literals: status lines, dialog titles, thread names.
    return text.replace('"God of War III', '"DmC').replace('God of War III game folder', 'DmC game folder') \
               .replace('Not a God of War III folder', 'Not a DmC folder') \
               .replace('God of War III needs storage', 'DmC needs storage') \
               .replace('Starting God of War III', 'Starting DmC').replace('Restarting God of War III', 'Restarting DmC')


def patch_literal(old, new):
    def fn(text):
        return replace_once(text, old, new + ' // dmc-android-text', f'literal {old[:40]}')
    return fn


def patch_audio_thread(text):
    return replace_once(text, 'Thread thread=new Thread(this::run,"God of War III-audio");',
                        'Thread thread=new Thread(this::run,"DmC-audio"); // dmc-android-text', 'audio thread name')


# ---- launcher images from dmc_assets/ (wallpaper, icon) -----------------------------------------
ASSET_MAP = [('bg_wallpaper.jpeg', ['res/drawable/bg_wallpaper.jpeg']),
             ('icon.webp', ['res/drawable/icon.webp'])] + [
    (f'ic_launcher-{d}.webp', [f'res/mipmap-{d}/ic_launcher.webp', f'res/mipmap-{d}/ic_launcher_round.webp'])
    for d in ('mdpi', 'hdpi', 'xhdpi', 'xxhdpi', 'xxxhdpi')]


def sync_assets(root, assets):
    """Copies the images in dmc_assets/ over the launcher's (same names and formats)."""
    if not assets.is_dir():
        return
    res = root / 'android-launcher/app/src/main'
    copied = []
    for name, targets in ASSET_MAP:
        src = assets / name
        if not src.is_file():
            continue
        data = src.read_bytes()
        for target in targets:
            path = res / target
            if not path.is_file() or path.read_bytes() != data:
                path.write_bytes(data)
                copied.append(target.split('/', 1)[1])
    print('images: ' + (', '.join(copied) + ' replaced' if copied else 'up to date') + f' (from {assets})')


# ---- launcher UI: DmC layout and theme ----------------------------------------------------------
UI_MARK = 'dmc-android-ui'


def patch_tabs(text):
    text = replace_once(text, 'private enum class LauncherTab { HOME, SETTINGS, MODS, ABOUT }',
                        'private enum class LauncherTab { HOME, SETTINGS, ABOUT } // dmc-android-ui: no Mods tab (GoW3 mods)',
                        'LauncherTab enum')
    text = replace_once(text, '        LauncherTab.MODS -> ModsScreen()\n', '', 'Mods screen branch')
    text = replace_once(text, '            NavItem(LauncherTab.MODS, selectedTab == LauncherTab.MODS, stringResource(R.string.nav_mods), "☰", onTabSelected)\n',
                        '', 'Mods nav item')
    return replace_once(text, '''        RailItem(LauncherTab.MODS, selectedTab == LauncherTab.MODS, stringResource(R.string.nav_mods), "☰", onTabSelected)
        Spacer(Modifier.height(10.dp))
''', '', 'Mods rail item')


def patch_home(text):
    if 'dmc-android-home3' in text:  # the simple Home replaced these lines
        return text
    # The wide layout's lines (16 spaces) first: the narrow layout's (12) are substrings of them.
    for indent in (' ' * 16, ' ' * 12):
        text = replace_once(text, indent + 'PresetSegmented(identity, iniValues, ::applyPreset)\n',
                            indent + '// dmc-android-ui: no GoW3 graphics presets\n', 'Home presets')
        text = replace_once(text, indent + 'SkipAnimationsCard(homeCatalog, iniValues, ::saveUpdates)\n',
                            indent + '// dmc-android-ui: no Skip Animations (GoW3 eboot patches)\n', 'Home skip animations')
    return text


def patch_about(text):
    return replace_once(text, '''        UpdateCheckCard(state = updateState, onCheck = ::checkForUpdates)
        Spacer(Modifier.height(8.dp))
        ContactCard()
''', '''        // dmc-android-ui: no update check (it read gow3_android's releases) and no QQ contact card.
''', 'About cards')


def patch_repo(text):
    text = replace_once(text, 'const val OWNER = "zFitness"', 'const val OWNER = "lxnis" // dmc-android-ui', 'repo owner')
    return replace_once(text, 'const val NAME = "gow3_android"', 'const val NAME = "DmC-PC"', 'repo name')


def patch_about_credit_en(text):
    return replace_once(text, 'to Android via emulation.</string>',
                        'to Android via emulation. Based on zFitness/gow3_android (GPL-2.0-or-later).</string>'
                        '<!-- dmc-android-ui -->', 'about credit')


def patch_about_credit_zh(text):
    return replace_once(text, '<string name="about_description">', '<!-- dmc-android-ui --><string name="about_description">'
                        '基于 zFitness/gow3_android（GPL-2.0-or-later）。', 'about credit zh')


LAUNCHER_COLORS_OLD = '''    val backgroundTop = Color(0xFF29120F)
    val backgroundBottom = Color(0xFF0D0A07)
    val surface = Color(0xFF12100D)
    val navSurface = Color(0xFF171411)
    val textPrimary = Color(0xFFE8DFC9)
    val textMuted = Color(0xFF8E9097)
    val gold = Color(0xFFC6AD76)
    val crimson = Color(0xFFB8172B)'''
LAUNCHER_COLORS_NEW = '''    // dmc-android-ui: red and black (was GoW3's gold and parchment). `gold` stays the accent's name.
    val backgroundTop = Color(0xFF1C0A0B)
    val backgroundBottom = Color(0xFF09080A)
    val surface = Color(0xFF121116)
    val navSurface = Color(0xFF17161B)
    val textPrimary = Color(0xFFF1EEEA)
    val textMuted = Color(0xFF8F8D96)
    val gold = Color(0xFFE0463C)
    val crimson = Color(0xFFA8141A)'''
# The same palette where screens and the in-game drawer spell colors out (alpha prefixes kept).
THEME_HEX = {'c6ad76': 'e0463c', 'e8dfc9': 'f1eeea', 'b8172b': 'a8141a', '8c0d1a': '7a0c10',
             '6e0e1a': '560a0d', '171411': '17161b'}


def patch_colors(text):
    return replace_once(text, LAUNCHER_COLORS_OLD, LAUNCHER_COLORS_NEW, 'LauncherColors')


def sync_theme(root):
    """Every run: the palette's literal colors and the title font in the launcher's sources (the
    touch controls keep their own look). Idempotent: replaced values do not match again."""
    import re
    src = root / 'android-launcher/app/src/main/java'
    changed = 0
    pattern = re.compile('|'.join(THEME_HEX), re.IGNORECASE)
    for path in list(src.rglob('*.kt')) + list(src.rglob('*.java')):
        if path.name == 'TouchControllerOverlay.java':
            continue
        text, crlf = load(path)
        new = pattern.sub(lambda m: THEME_HEX[m.group(0).lower()] if m.group(0).islower()
                          else THEME_HEX[m.group(0).lower()].upper(), text)
        if path.suffix == '.kt':
            new = new.replace('FontFamily.Serif', 'FontFamily.SansSerif')
        if new != text:
            save(path, new, crlf)
            changed += 1
    print(f'theme: {changed} launcher files updated' if changed else 'theme: up to date')


# ---- launcher UI, round 2: title card, player, frame generation ---------------------------------
UI2_MARK = 'dmc-android-ui2'


def patch_titles(zh):
    def fn(text):
        text = replace_once(text, '<string name="title_god_of_war_iii">GOD OF WAR III</string>',
                            '<string name="title_god_of_war_iii">DmC</string><!-- dmc-android-ui2 -->', 'title')
        text = replace_once(text, '<string name="title_remastered">REMASTERED</string>',
                            '<string name="title_remastered">' + ('DEVIL MAY CRY · 决定版' if zh else 'DEVIL MAY CRY · DEFINITIVE EDITION')
                            + '</string>', 'subtitle')
        text = replace_once(text, '<string name="user_zone_default_name">Hunter</string>',
                            '<string name="user_zone_default_name">Dante</string>', 'player name')
        if zh:
            return replace_once(text, '<string name="home_identity_patches_loaded_fmt">补丁已加载 · %1$d 项可用</string>',
                                '<string name="home_identity_patches_loaded_fmt">可以开始 · %1$d 个补丁</string>', 'patch line')
        return replace_once(text, '<string name="home_identity_patches_loaded_fmt">Patches loaded · %1$d available</string>',
                            '<string name="home_identity_patches_loaded_fmt">Ready to play · %1$d patches</string>', 'patch line')
    return fn


def patch_home2(text):
    if 'dmc-android-home3' in text:  # the simple Home replaced these lines
        return text
    text = replace_once(text, 'Text("H", color = LauncherColors.textPrimary, fontSize = 16.sp',
                        'Text("D", color = LauncherColors.textPrimary, fontSize = 16.sp', 'player avatar letter')
    # Wide layout's line (16 spaces) first: the narrow layout's (12) is a substring of it.
    for indent in (' ' * 16, ' ' * 12):
        text = replace_once(text, indent + 'FrameGenerationSection(losslessDlls, dllState, iniValues, context) { iniValues = loadIni(context) }\n',
                            indent + '// dmc-android-ui2: no frame generation card (needs Lossless.dll; not wired for DmC)\n',
                            'Home frame generation')
    return text


# ---- app name ----------------------------------------------------------------------------------
NAME_MARK = 'dmc-android-name'
APP_NAME = 'DMC DE'


def patch_app_name_value(text):
    """Sets app_name whatever an earlier step left in it (God of War III, DmC, ...)."""
    import re
    new, n = re.subn(r'<string name="app_name">[^<]*</string>(<!-- dmc-android -->)?',
                     f'<string name="app_name">{APP_NAME}</string><!-- {NAME_MARK} -->', text)
    if n != 1:
        sys.exit(f'ERROR: app_name found {n} times (expected 1).')
    return new


# ---- settings file: dmc.ini (was gow3.ini), migrated on first read ------------------------------
INI_MARK = 'dmc-android-ini'


def patch_gow3data(text):
    text = replace_once(text, '    public static final String CONFIG = "gow3.ini";',
                        '    public static final String CONFIG = "dmc.ini"; // dmc-android-ini: was gow3.ini (migrated)\n'
                        '    private static final String LEGACY_CONFIG = "gow3.ini";', 'CONFIG name')
    text = replace_once(text, '''    public static File config(Context context) { return new File(root(context), CONFIG); }
    public static File config(File files) { return new File(root(files), CONFIG); }''',
                        '''    public static File config(Context context) { return config(context.getFilesDir()); }
    public static File config(File files) { migrateLegacyConfig(root(files)); return new File(root(files), CONFIG); }
    /** dmc-android-ini: settings saved as gow3.ini by earlier builds are copied to dmc.ini once. */
    private static void migrateLegacyConfig(File data) {
        File legacy = new File(data, LEGACY_CONFIG), current = new File(data, CONFIG);
        if (current.exists() || !legacy.isFile()) return;
        try { copyFileAtomically(legacy, current); } catch (Exception ignored) { /* prepare() retries */ }
    }''', 'config accessors')
    text = replace_once(text, '        migrateFile(new File(old, CONFIG), new File(data, CONFIG));\n',
                        '        migrateFile(new File(old, CONFIG), new File(data, CONFIG));\n'
                        '        migrateFile(new File(data, LEGACY_CONFIG), new File(data, CONFIG));\n', 'prepare migration')
    return text.replace('"Cannot create GOW3 data directory"', '"Cannot create the DmC data directory"') \
               .replace('"Cannot create GOW3 configuration"', '"Cannot create the DmC settings (dmc.ini)"')


def patch_activity_ini(text):
    text = replace_once(text, 'env.put("GOW3_CONFIG",DATA+"/gow3.ini");',
                        'env.put("GOW3_CONFIG",DATA+"/dmc.ini"); // dmc-android-ini', 'GOW3_CONFIG')
    return replace_once(text, 'private File configIni() { return new File(DATA,"gow3.ini"); }',
                        'private File configIni() { return new File(DATA,"dmc.ini"); }', 'configIni')


def patch_logmanager_ini(text):
    text = replace_once(text, 'entries["gow3.ini"] = content.toByteArray(Charsets.UTF_8)',
                        'entries["dmc.ini"] = content.toByteArray(Charsets.UTF_8) // dmc-android-ini', 'log zip entry')
    text = replace_once(text, 'notes += "Settings: gow3.ini"', 'notes += "Settings: dmc.ini"', 'log note')
    return replace_once(text, 'notes += "Settings: no gow3.ini"', 'notes += "Settings: no dmc.ini"', 'log note missing')


def patch_strings_ini(text):
    text = text.replace('<resources>\n', '<resources>\n    <!-- dmc-android-ini: settings file dmc.ini -->\n', 1)
    if text.count('gow3.ini') != 2:
        sys.exit('ERROR: strings: expected 2 mentions of gow3.ini.')
    return text.replace('gow3.ini', 'dmc.ini')


DMC_MASK3 = '576456354256920576'  # bits 13 and 42-58 off


def patch_run_bionic_mask3(text):
    old = "        ''|576460749083246591) echo 575334852396589056 > \"$data_root/gow3.toggles\" ;;"
    new = ("        # dmc-android-mask3: on the tablet the 42-49 group (render-state/texture-set memos, pipelined\n"
           "        # memory writes) left stale UI layers (autosave notice over the title, HUD on loading\n"
           "        # screens); off as well. Earlier defaults are replaced; a mask set otherwise is kept.\n"
           "        ''|576460749083246591|575334852396589056) echo " + DMC_MASK3 + " > \"$data_root/gow3.toggles\" ;;")
    return replace_once(text, old, new, 'run-bionic mask3')


def patch_game_restart(text):
    old = "        worker.execute(() -> { stopGame(); startGame(); });"
    new = ("        // dmc-android-restart: stopGame() also stops Gow3Present (socket removed), so the next game\n"
           "        // found no present socket and rendered to nowhere (black screen). attach() listens again\n"
           "        // and starts the game once the frame path is back.\n"
           "        worker.execute(() -> { stopGame(); main.post(() -> attach(surface.getHolder(), true)); });")
    return replace_once(text, old, new, 'GameActivity restart')


def patch_run_bionic_nativeui(text):
    old = "export GOW3_RENDER_RES=$render_res\n"
    new = (old +
           "# dmc-android-nativeui: GOW3_RENDER_RES turns on GoW3's separate UI layer (UI draws at a\n"
           "# 1920x1080 viewport are redirected into their own image and composed over the scene). DmC's\n"
           "# UI never clears that image, so old layers stayed on screen (autosave notice over the title,\n"
           "# HUD over loading screens). Without it DmC presents like the desktop build: guest buffer as is.\n"
           "if [ \"${GOW3_GAME_TITLE:-}\" = CUSA01022 ]; then unset GOW3_RENDER_RES; fi\n")
    return replace_once(text, old, new, 'run-bionic native UI')


def patch_padbridge_sony(text):
    old = "        return PadMapping.resolveButton(mapping, e.getScanCode(), e.getKeyCode());\n"
    new = ("        // dmc-android-sony: the default table follows xpad, where 307 (BTN_NORTH) is the X/west\n"
           "        // button. Sony pads (hid-playstation: DualSense, DualShock 4) send 307 for triangle and\n"
           "        // 308 for square, so triangle came out as square. Swapped for Sony unless the player\n"
           "        // mapped the key in the controller mapping screen.\n"
           "        int scan=e.getScanCode();\n"
           "        android.view.InputDevice dev=e.getDevice();\n"
           "        if ((scan==307 || scan==308) && dev!=null && dev.getVendorId()==0x054c &&\n"
           "                PadMapping.lookup(mapping, PadMapping.scanSource(scan))==null)\n"
           "            return scan==307 ? \"triangle\" : \"square\";\n"
           + old)
    return replace_once(text, old, new, 'PadBridge Sony face buttons')


def patch_run_bionic_padlog(text):
    old = 'export GOW3_PAD_FILE="$base/android-pad.state" GOW3_PAD_QUIET=1\n'
    new = (old +
           "# dmc-android-padlog: DmC diagnosis (R1 lock-on released while held): log each change of the\n"
           "# controller state the game receives (\"Runtime: pad file: buttons ...\").\n"
           "if [ \"${GOW3_GAME_TITLE:-}\" = CUSA01022 ]; then export GOW3_PAD_QUIET=0; fi\n")
    return replace_once(text, old, new, 'run-bionic pad log')


def patch_run_bionic_envfile(text):
    old = '    export GOW3_VK_RECORD_THREAD=${GOW3_VK_RECORD_THREAD:-0} GOW3_DRAW_PIPE=${GOW3_DRAW_PIPE:-0}\n'
    new = ("    # dmc-android-envfile: gow3data/dmc.env (KEY=value lines, written over adb by dmc_adb.sh)\n"
           "    # overrides the defaults below without rebuilding the APK, e.g. GOW3_D16S8=d24 (the D24S8\n"
           "    # depth that Windows/NVIDIA gets for the game's D16S8) to compare DmC's shadows.\n"
           "    if [ -f \"$data_root/dmc.env\" ]; then\n"
           "        set -a; . \"$data_root/dmc.env\"; set +a\n"
           "        echo \"DmC: dmc.env: $(tr '\\n' ' ' < \"$data_root/dmc.env\")\"\n"
           "    fi\n"
           + old)
    return replace_once(text, old, new, 'run-bionic dmc.env')


FG_MARK = 'dmc-android-fg'


def patch_home_framegen(text):
    if 'dmc-android-home3' in text:  # the simple Home replaced these lines
        return text
    """Brings back the frame generation card dmc-android-ui2 took off the home screen (LSFG; the player
    imports their own Lossless.dll from Lossless Scaling)."""
    comment = '// dmc-android-ui2: no frame generation card (needs Lossless.dll; not wired for DmC)\n'
    # The ui2 marker stays on the line: without it that job would run again on the next patch run.
    call = ('// dmc-android-ui2 dmc-android-fg: frame generation card back (LSFG, own Lossless.dll; untested with DmC)\n'
            '{i}FrameGenerationSection(losslessDlls, dllState, iniValues, context) {{ iniValues = loadIni(context) }}\n')
    # Wide layout's line (16 spaces) first: the narrow layout's (12) is a substring of it.
    for indent in (' ' * 16, ' ' * 12):
        text = replace_once(text, indent + comment, indent + call.format(i=indent), 'Home frame generation back')
    return text


RESO_MARK = 'dmc-android-reso'


def patch_file_reso(text):
    """runtime_file.c: room for per-file mounts, and the ScreenPercentage override after app0 is set up."""
    text = replace_once(text, '#define MAX_MOUNTS 16\n',
                        '#define MAX_MOUNTS 64 /* dmc-android-reso: one mount per overridden Coalesced_*.bin */\n',
                        'MAX_MOUNTS')
    text = replace_once(text, 'void runtime_file_configure(const char *app0,const char *user) {\n',
                        '/* dmc-android-reso: src/runtime_dmc_files.c (UE3 ScreenPercentage for 720p/540p). */\n'
                        'void runtime_dmc_configure_files(const char *app0,const char *user);\n'
                        'void runtime_file_configure(const char *app0,const char *user) {\n',
                        'configure prototype')
    return replace_once(text, '''        runtime_file_mount(guest,path);
    }
}
''', '''        runtime_file_mount(guest,path);
    }
    runtime_dmc_configure_files(app0,user); /* dmc-android-reso */
}
''', 'configure call')


RUN_BIONIC_RESO = '''# dmc-android-reso: 720p/540p for DmC through UE3's own ScreenPercentage: the 3D scene renders at
# 66.67%/50% of 1080p and the engine upscales it; the UI stays 1080p, so the game still presents a
# 1080p frame (no GoW3 UI layer). The runtime overrides the value in the game's Coalesced_*.bin
# (src/runtime_dmc_files.c); a DMC_SCREEN_PERCENTAGE from dmc.env wins over native.
case "${GOW3_GAME_TITLE:-}" in CUSA01022)
    case $(setting render_resolution) in
        720p) export DMC_SCREEN_PERCENTAGE=66.666667 ;;
        540p) export DMC_SCREEN_PERCENTAGE=50 ;;
    esac
    export GOW3_WINDOW_SIZE=1920x1080 GOW3_OUTPUT_RES=1920x1080
    echo "DmC: render_resolution $(setting render_resolution), ScreenPercentage ${DMC_SCREEN_PERCENTAGE:-100}" ;;
esac
'''


def patch_run_bionic_reso(text):
    import re
    m = re.search(r'^if .*CUSA01022.*then unset GOW3_RENDER_RES; fi\n', text, re.M)
    if not m:
        sys.exit('ERROR: run-bionic.sh: dmc-android-nativeui line not found (run order).')
    return text[:m.end()] + RUN_BIONIC_RESO + text[m.end():]


RUNTIME_DMC_FILES_C = r'''/* SPDX-License-Identifier: GPL-2.0-or-later
 * dmc-android-reso / dmc-android-iniset: DmC's engine settings overridden through Unreal Engine 3's
 * own config. The game reads its settings from DevilGame/CookedOrbis/Coalesced_<LANG>.bin
 * (serialized .ini files; [SystemSettings] of Orbis-DevilEngine.ini holds DynamicShadows,
 * ScreenPercentage and the rest).
 *   DMC_INI_SET=Key=Value,Key=Value   every listed key gets that value (e.g.
 *                                     DMC_INI_SET=DynamicShadows=False turns dynamic shadows off)
 *   DMC_SCREEN_PERCENTAGE=<25..100>   same as ScreenPercentage=<value> (ignored by DmC PS4)
 * Every Coalesced_*.bin is copied to <user>/dmc_override with the new values and the copy is
 * mounted over the original. The game folder itself is never written. */
#define _GNU_SOURCE
#include "runtime.h"
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#define DMC_MAX_SETTINGS 16

struct dmc_setting { char key[64]; char value[64]; };

static unsigned char *read_all(const char *path,size_t *size) {
    FILE *f=fopen(path,"rb");
    if (!f) return NULL;
    unsigned char *data=NULL; size_t used=0,cap=0,n;
    do {
        if (used==cap) {
            unsigned char *grown=realloc(data,cap=cap ? cap*2 : 1<<20);
            if (!grown) { free(data); fclose(f); return NULL; }
            data=grown;
        }
        n=fread(data+used,1,cap-used,f); used+=n;
    } while (n);
    fclose(f);
    *size=used; return data;
}
/* An UE3 FString: int32 length with the terminator; negative = UTF-16LE characters. */
static size_t put_fstring(unsigned char *out,const char *s,int wide) {
    const int32_t n=(int32_t)strlen(s)+1;
    const int32_t len=wide ? -n : n;
    memcpy(out,&len,4);
    size_t o=4;
    for (int32_t i=0;i<n;++i) {
        out[o++]=(unsigned char)s[i];
        if (wide) out[o++]=0;
    }
    return o;
}
/* Copy of data with the value after every <key> key replaced; *count = replacements. */
static unsigned char *with_value(const unsigned char *d,size_t n,const char *key,const char *value,
                                 size_t *out_n,int *count) {
    unsigned char keys[2][160]; size_t key_len[2];
    key_len[0]=put_fstring(keys[0],key,0);
    key_len[1]=put_fstring(keys[1],key,1);
    unsigned char *out=malloc(n+64*(2*strlen(value)+8)+64);
    if (!out) return NULL;
    size_t o=0,last=0,i=0;
    *count=0;
    while (i+4<n) {
        int hit=-1;
        for (int w=0;w<2;++w) if (i+key_len[w]+4<=n && !memcmp(d+i,keys[w],key_len[w])) { hit=w; break; }
        if (hit<0) { ++i; continue; }
        const size_t v=i+key_len[hit];
        int32_t len; memcpy(&len,d+v,4);
        const size_t bytes=len<0 ? (size_t)(-(int64_t)len)*2 : (size_t)len;
        if (len==0 || bytes>256 || v+4+bytes>n || (len<0)!=(hit==1) || *count>=64) { ++i; continue; }
        memcpy(out+o,d+last,v-last); o+=v-last;
        o+=put_fstring(out+o,value,hit);
        i=last=v+4+bytes;
        ++*count;
    }
    memcpy(out+o,d+last,n-last); o+=n-last;
    *out_n=o;
    return out;
}

static int parse_settings(struct dmc_setting *list) {
    int count=0;
    const char *percent=getenv("DMC_SCREEN_PERCENTAGE");
    if (percent && *percent) {
        char *end=NULL;
        const double p=strtod(percent,&end);
        if (end==percent || p<25.0 || p>100.0) printf("Runtime: dmc ScreenPercentage '%s' ignored (25..100)\n",percent);
        else { snprintf(list[count].key,64,"ScreenPercentage"); snprintf(list[count].value,64,"%.6f",p); ++count; }
    }
    const char *set=getenv("DMC_INI_SET");
    if (!set || !*set) return count;
    char buf[1024]; snprintf(buf,sizeof(buf),"%s",set);
    for (char *save=NULL,*item=strtok_r(buf,",",&save);item && count<DMC_MAX_SETTINGS;item=strtok_r(NULL,",",&save)) {
        char *eq=strchr(item,'=');
        if (!eq || eq==item || !eq[1] || eq-item>=64 || strlen(eq+1)>=64) {
            printf("Runtime: DMC_INI_SET item '%s' ignored (Key=Value)\n",item); continue;
        }
        *eq=0;
        snprintf(list[count].key,64,"%s",item); snprintf(list[count].value,64,"%s",eq+1);
        ++count;
    }
    return count;
}

void runtime_dmc_configure_files(const char *app0,const char *user) {
    struct dmc_setting settings[DMC_MAX_SETTINGS+1];
    const int nsettings=parse_settings(settings);
    if (!nsettings) return;
    char dir_path[600],out_dir[600];
    snprintf(dir_path,sizeof(dir_path),"%s/DevilGame/CookedOrbis",app0);
    snprintf(out_dir,sizeof(out_dir),"%s/dmc_override",user);
    DIR *dir=opendir(dir_path);
    if (!dir) { printf("Runtime: dmc settings: %s not found\n",dir_path); return; }
    mkdir(user,0755); mkdir(out_dir,0755);
    int files=0, hits[DMC_MAX_SETTINGS+1]={0};
    struct dirent *e;
    while ((e=readdir(dir))) {
        const size_t len=strlen(e->d_name);
        if (strncmp(e->d_name,"Coalesced_",10) || len<14 || len>40 || strcmp(e->d_name+len-4,".bin")) continue;
        char source[1024],target[1024],temp[1040],guest[96];
        snprintf(source,sizeof(source),"%s/%s",dir_path,e->d_name);
        snprintf(target,sizeof(target),"%s/%s",out_dir,e->d_name);
        snprintf(temp,sizeof(temp),"%s.tmp",target);
        snprintf(guest,sizeof(guest),"/app0/DevilGame/CookedOrbis/%s",e->d_name);
        size_t size=0; int changed=0;
        unsigned char *data=read_all(source,&size);
        for (int s=0;data && s<nsettings;++s) {
            size_t out_size=0; int count=0;
            unsigned char *patched=with_value(data,size,settings[s].key,settings[s].value,&out_size,&count);
            if (!patched) { free(data); data=NULL; break; }
            free(data); data=patched; size=out_size;
            hits[s]+=count; changed+=count;
        }
        if (!data || !changed) {
            printf("Runtime: dmc %s: no listed key, left as it is\n",e->d_name);
            free(data); continue;
        }
        FILE *f=fopen(temp,"wb");
        const int written=f && fwrite(data,1,size,f)==size;
        if (f) fclose(f);
        free(data);
        if (!written || rename(temp,target)) {
            printf("Runtime: dmc %s: cannot write %s (errno %d)\n",e->d_name,target,errno);
            remove(temp); continue;
        }
        if (runtime_file_mount(guest,target)) { printf("Runtime: dmc %s: no free mount\n",e->d_name); continue; }
        ++files;
    }
    closedir(dir);
    for (int s=0;s<nsettings;++s)
        printf("Runtime: dmc setting %s=%s (%d keys in the Coalesced files)\n",settings[s].key,settings[s].value,hits[s]);
    printf("Runtime: dmc settings: %d Coalesced files overridden\n",files);
}
'''


GPUPROF_MARK = 'dmc-android-gpuprof'


def patch_gpu_profiler(text):
    """vk_gpu_profiler.cpp: read timestamps without eWait (Turnip spins on the CPU for a query that
    never executes: DmC's GPU thread hung 35 s after Press Start, black screen) and drop segments
    whose ends are not both written or that are implausible."""
    old = '''    std::vector<u64> stamps(count);
    // Four frames on this is complete unless the GPU lags that far: then wait for it.
    const auto result = device.getQueryPoolResults(
        *pool, which * SliceQueries, count, count * sizeof(u64), stamps.data(), sizeof(u64),
        vk::QueryResultFlagBits::e64 | vk::QueryResultFlagBits::eWait);
    if (result != vk::Result::eSuccess) {
        return;
    }
    for (u32 i = 0; i + 1 < count; ++i) {
        const double ms = double(stamps[i + 1] - stamps[i]) * period_ns / 1e6;
'''
    new = '''    // dmc-android-gpuprof: value + availability per query, no eWait. Turnip waits for a query by
    // spinning on the CPU, and a timestamp that never executes hung DmC's GPU thread for 35 s
    // (black screen after Press Start). Unwritten or implausible segments are skipped.
    std::vector<u64> stamps(size_t(count) * 2);
    const auto result = device.getQueryPoolResults(
        *pool, which * SliceQueries, count, stamps.size() * sizeof(u64), stamps.data(),
        2 * sizeof(u64), vk::QueryResultFlagBits::e64 | vk::QueryResultFlagBits::eWithAvailability);
    if (result != vk::Result::eSuccess && result != vk::Result::eNotReady) {
        return;
    }
    for (u32 i = 0; i + 1 < count; ++i) {
        if (!stamps[2 * i + 1] || !stamps[2 * i + 3] || stamps[2 * i + 2] < stamps[2 * i]) {
            continue;
        }
        const double ms = double(stamps[2 * i + 2] - stamps[2 * i]) * period_ns / 1e6;
        if (ms > 1000.0) {
            continue;
        }
'''
    return replace_once(text, old, new, 'GpuProfiler::Collect')


RENDERAREA_MARK = 'dmc-android-renderarea'


def patch_scheduler_h_area(text):
    text = replace_once(text, '''    /// Ends current rendering scope.
    void EndRendering();
''', '''    /// Ends current rendering scope.
    void EndRendering();

    /// dmc-android-renderarea: BeginRendering for a draw. With GOW3_RENDER_AREA=1 the render area
    /// is the draw's scissor bounds (the dynamic state UpdateDynamicState just set) instead of the
    /// whole target, so a tiler (Adreno) loads and stores only that part. A later draw reaching
    /// outside reopens the pass with LOAD over the union; a pass that clears keeps the whole target.
    void BeginRenderingForDraw(const RenderState& new_state);
''', 'scheduler.h BeginRenderingForDraw')
    return replace_once(text, '''    bool resume_rendering = false;
''', '''    bool resume_rendering = false;
    vk::Rect2D render_area{};      ///< dmc-android-renderarea: area of the open render pass
    vk::Rect2D next_render_area{}; ///< area the next BeginRendering uses when has_next_render_area
    bool has_next_render_area = false;
''', 'scheduler.h render_area members')


def patch_scheduler_cpp_area(text):
    text = replace_once(text, '''    const vk::RenderingInfo rendering_info = {
        .renderArea =
            {
                .offset = {0, 0},
                .extent = {render_state.width, render_state.height},
            },
''', '''    // dmc-android-renderarea: the whole target unless BeginRenderingForDraw chose an area.
    render_area = has_next_render_area
                      ? next_render_area
                      : vk::Rect2D{.offset = {0, 0}, .extent = {render_state.width, render_state.height}};
    has_next_render_area = false;
    const vk::RenderingInfo rendering_info = {
        .renderArea = render_area,
''', 'scheduler.cpp renderArea')
    return replace_once(text, '''void Scheduler::TraceDirectRecording(void* caller) {
''', '''void Scheduler::BeginRenderingForDraw(const RenderState& new_state) {
    static const bool enabled = [] {
        const char* env = std::getenv("GOW3_RENDER_AREA");
        const bool on = env && env[0] == '1';
        if (on) {
            std::printf("GPU: render area follows the draws' scissors (GOW3_RENDER_AREA=1)\\n");
        }
        return on;
    }();
    if (!enabled) {
        BeginRendering(new_state);
        return;
    }
    // Bounds of what the draw can write: each scissor cut by its viewport (UE3's ScreenPercentage
    // shrinks the viewport and keeps a full-screen scissor), all inside the target.
    s64 x0 = new_state.width, y0 = new_state.height, x1 = 0, y1 = 0;
    const size_t rects = std::min(dynamic_state.scissors.size(), dynamic_state.viewports.size());
    for (size_t i = 0; i < rects; ++i) {
        const vk::Rect2D& s = dynamic_state.scissors[i];
        const vk::Viewport& v = dynamic_state.viewports[i];
        const double vx0 = std::min(v.x, v.x + v.width), vx1 = std::max(v.x, v.x + v.width);
        const double vy0 = std::min(v.y, v.y + v.height), vy1 = std::max(v.y, v.y + v.height);
        const s64 rx0 = std::max<s64>(s.offset.x, s64(std::floor(vx0)));
        const s64 ry0 = std::max<s64>(s.offset.y, s64(std::floor(vy0)));
        const s64 rx1 = std::min<s64>(s64(s.offset.x) + s.extent.width, s64(std::ceil(vx1)));
        const s64 ry1 = std::min<s64>(s64(s.offset.y) + s.extent.height, s64(std::ceil(vy1)));
        if (rx1 <= rx0 || ry1 <= ry0) {
            continue;
        }
        x0 = std::min(x0, rx0);
        y0 = std::min(y0, ry0);
        x1 = std::max(x1, rx1);
        y1 = std::max(y1, ry1);
    }
    x0 = std::clamp<s64>(x0, 0, new_state.width);
    y0 = std::clamp<s64>(y0, 0, new_state.height);
    x1 = std::clamp<s64>(x1, 0, new_state.width);
    y1 = std::clamp<s64>(y1, 0, new_state.height);
    if (x1 <= x0 || y1 <= y0) {
        BeginRendering(new_state); // nothing drawn or no scissor: as before
        return;
    }
    const vk::Rect2D need{.offset = {s32(x0), s32(y0)}, .extent = {u32(x1 - x0), u32(y1 - y0)}};
    const auto contains = [](const vk::Rect2D& a, const vk::Rect2D& b) {
        return b.offset.x >= a.offset.x && b.offset.y >= a.offset.y &&
               s64(b.offset.x) + b.extent.width <= s64(a.offset.x) + a.extent.width &&
               s64(b.offset.y) + b.extent.height <= s64(a.offset.y) + a.extent.height;
    };
    if (is_rendering && render_state == new_state) {
        if (contains(render_area, need)) {
            return;
        }
        // Grow: same attachments over the union, LOAD keeps what the pass drew so far.
        const s64 ux0 = std::min<s64>(render_area.offset.x, need.offset.x);
        const s64 uy0 = std::min<s64>(render_area.offset.y, need.offset.y);
        const s64 ux1 = std::max<s64>(s64(render_area.offset.x) + render_area.extent.width, x1);
        const s64 uy1 = std::max<s64>(s64(render_area.offset.y) + render_area.extent.height, y1);
        EndRendering();
        resume_rendering = true;
        next_render_area = {.offset = {s32(ux0), s32(uy0)}, .extent = {u32(ux1 - ux0), u32(uy1 - uy0)}};
        has_next_render_area = true;
        BeginRendering(new_state);
        return;
    }
    // A clear covers the render area only: a clearing pass keeps the whole target.
    bool clears = new_state.depth_stencil_attachment.depth_clear ||
                  new_state.depth_stencil_attachment.stencil_clear;
    for (u32 i = 0; i < new_state.num_color_attachments; ++i) {
        clears |= new_state.color_attachments[i].is_clear != 0;
    }
    if (!clears) {
        next_render_area = need;
        has_next_render_area = true;
    }
    // How many passes got a smaller area (GOW3_RENDER_AREA check), every 2000 passes.
    static u64 passes = 0, reduced = 0, cleared = 0;
    ++passes;
    reduced += !clears && (need.extent.width < new_state.width || need.extent.height < new_state.height);
    cleared += clears;
    if (passes % 2000 == 0) {
        std::printf("GPU: render area: %llu of %llu passes below the full target, %llu clear the "
                    "whole target (last %ux%u of %ux%u)\\n",
                    (unsigned long long)reduced, (unsigned long long)passes,
                    (unsigned long long)cleared, need.extent.width, need.extent.height,
                    new_state.width, new_state.height);
    }
    BeginRendering(new_state);
}

void Scheduler::TraceDirectRecording(void* caller) {
''', 'scheduler.cpp BeginRenderingForDraw')


def patch_rasterizer_area(text):
    old = '    scheduler.BeginRendering(state);\n'
    n = text.count(old)
    if n != 2:
        sys.exit(f'ERROR: vk_rasterizer.cpp: draw BeginRendering found {n} times (expected 2).')
    return text.replace(old, '    scheduler.BeginRenderingForDraw(state); // dmc-android-renderarea\n')



RENDERAREA2_MARK = 'dmc-android-renderarea2'
_RA_OLD1 = """    // Bounds of the draw's scissors, inside the target.
    s64 x0 = new_state.width, y0 = new_state.height, x1 = 0, y1 = 0;
    for (const vk::Rect2D& s : dynamic_state.scissors) {
        x0 = std::min<s64>(x0, s.offset.x);
        y0 = std::min<s64>(y0, s.offset.y);
        x1 = std::max<s64>(x1, s64(s.offset.x) + s.extent.width);
        y1 = std::max<s64>(y1, s64(s.offset.y) + s.extent.height);
    }
"""
_RA_OLD2 = """    if (!clears) {
        next_render_area = need;
        has_next_render_area = true;
    }
    BeginRendering(new_state);
}
"""


def patch_scheduler_cpp_area2(text):
    """Upgrades the first dmc-android-renderarea version (scissor only) to scissor cut by viewport,
    plus the pass counters; a tree patched fresh already has them."""
    if _RA_OLD1 in text:
        text = text.replace(_RA_OLD1, _RA_NEW1)
    if _RA_OLD2 in text:
        text = text.replace(_RA_OLD2, _RA_NEW2)
    if _RA_NEW1 not in text or _RA_NEW2 not in text:
        sys.exit('ERROR: vk_scheduler.cpp: BeginRenderingForDraw not in the expected form.')
    return replace_once(text, 'void Scheduler::BeginRenderingForDraw(const RenderState& new_state) {\n',
                        '// dmc-android-renderarea2: scissor cut by viewport, pass counters.\n'
                        'void Scheduler::BeginRenderingForDraw(const RenderState& new_state) {\n',
                        'renderarea2 marker')


_RA_NEW1 = """    // Bounds of what the draw can write: each scissor cut by its viewport (UE3's ScreenPercentage
    // shrinks the viewport and keeps a full-screen scissor), all inside the target.
    s64 x0 = new_state.width, y0 = new_state.height, x1 = 0, y1 = 0;
    const size_t rects = std::min(dynamic_state.scissors.size(), dynamic_state.viewports.size());
    for (size_t i = 0; i < rects; ++i) {
        const vk::Rect2D& s = dynamic_state.scissors[i];
        const vk::Viewport& v = dynamic_state.viewports[i];
        const double vx0 = std::min(v.x, v.x + v.width), vx1 = std::max(v.x, v.x + v.width);
        const double vy0 = std::min(v.y, v.y + v.height), vy1 = std::max(v.y, v.y + v.height);
        const s64 rx0 = std::max<s64>(s.offset.x, s64(std::floor(vx0)));
        const s64 ry0 = std::max<s64>(s.offset.y, s64(std::floor(vy0)));
        const s64 rx1 = std::min<s64>(s64(s.offset.x) + s.extent.width, s64(std::ceil(vx1)));
        const s64 ry1 = std::min<s64>(s64(s.offset.y) + s.extent.height, s64(std::ceil(vy1)));
        if (rx1 <= rx0 || ry1 <= ry0) {
            continue;
        }
        x0 = std::min(x0, rx0);
        y0 = std::min(y0, ry0);
        x1 = std::max(x1, rx1);
        y1 = std::max(y1, ry1);
    }
"""
_RA_NEW2 = """    if (!clears) {
        next_render_area = need;
        has_next_render_area = true;
    }
    // How many passes got a smaller area (GOW3_RENDER_AREA check), every 2000 passes.
    static u64 passes = 0, reduced = 0, cleared = 0;
    ++passes;
    reduced += !clears && (need.extent.width < new_state.width || need.extent.height < new_state.height);
    cleared += clears;
    if (passes % 2000 == 0) {
        std::printf("GPU: render area: %llu of %llu passes below the full target, %llu clear the "
                    "whole target (last %ux%u of %ux%u)\\n",
                    (unsigned long long)reduced, (unsigned long long)passes,
                    (unsigned long long)cleared, need.extent.width, need.extent.height,
                    new_state.width, new_state.height);
    }
    BeginRendering(new_state);
}
"""


RESO3_MARK = 'dmc-android-reso3'
_RESO_BLOCK_OLD = '''    case $(setting render_resolution) in
        720p) export DMC_SCREEN_PERCENTAGE=66.666667 ;;
        540p) export DMC_SCREEN_PERCENTAGE=50 ;;
    esac
    export GOW3_WINDOW_SIZE=1920x1080 GOW3_OUTPUT_RES=1920x1080
    echo "DmC: render_resolution $(setting render_resolution), ScreenPercentage ${DMC_SCREEN_PERCENTAGE:-100}" ;;
'''
_RESO_BLOCK_NEW = '''    # dmc-android-reso3: UE3's ScreenPercentage turned out to be ignored by DmC on PS4 (the
    # Coalesced override is read, the targets stay 1920x1080). 720p/540p come from the launcher's
    # "Resolution Patch" now: the engine's render size in the eboot's data, so the whole frame
    # renders smaller and the surface follows render_resolution as with GoW3's resolution patches.
    echo "DmC: render_resolution $(setting render_resolution) (eboot resolution patch), surface $GOW3_WINDOW_SIZE" ;;
'''


def patch_run_bionic_reso3(text):
    return replace_once(text, _RESO_BLOCK_OLD, _RESO_BLOCK_NEW, 'run-bionic reso3')


WAITSTATS_MARK = 'dmc-android-waitstats'


def patch_toggles_waitstats(text):
    """gow3_toggles.h: counters for the two places the GPU command thread waits for the guest or
    the presenter without that counting as idle (GOW3_FRAME_STATS)."""
    old = '/// Wall time the GPU command thread waited for guest submissions (ns).\n'
    new = ('/// dmc-android-waitstats: wall time the GPU command thread slept in a display-buffer label\n'
           '/// wait (the buffer still shown: released when the next flip is done) and spun in other\n'
           '/// WAIT_REG_MEM packets (a value the guest CPU writes), ns; and in PrepareFrame of a flip\n'
           '/// (copies the display buffer into a presenter frame; waits for a free one).\n'
           'inline std::atomic<std::uint64_t> vo_label_wait_ns{0}, reg_mem_wait_ns{0}, vo_label_waits{0},\n'
           '    reg_mem_waits{0}, prepare_ns{0}, prepares{0};\n'
           + old)
    return replace_once(text, old, new, 'gow3_toggles waitstats')


def patch_liverpool_waitstats(text):
    old = ('                    vo_port->WaitVoLabel([&] { return wait_reg_mem->Test(regs.reg_array); });\n'
           '                    break;\n')
    new = ('                    // dmc-android-waitstats: time asleep here (GOW3_FRAME_STATS).\n'
           '                    const auto vo_start = std::chrono::steady_clock::now();\n'
           '                    vo_port->WaitVoLabel([&] { return wait_reg_mem->Test(regs.reg_array); });\n'
           '                    Gow3Stats::vo_label_wait_ns.fetch_add(\n'
           '                        std::chrono::duration_cast<std::chrono::nanoseconds>(\n'
           '                            std::chrono::steady_clock::now() - vo_start).count(),\n'
           '                        std::memory_order_relaxed);\n'
           '                    Gow3Stats::vo_label_waits.fetch_add(1, std::memory_order_relaxed);\n'
           '                    break;\n')
    text = replace_once(text, old, new, 'liverpool VO label wait')
    old = ('                // Else the value may come from a fence that thread has yet to write: let it\n'
           '                // catch up before yielding to other queues.\n'
           '                while (!wait_reg_mem->Test(regs.reg_array)) {\n'
           '                    if (rasterizer && !rasterizer->DrawPipeIdle()) {\n'
           '                        rasterizer->DrainDrawPipe(static_cast<u32>(opcode));\n'
           '                        continue;\n'
           '                    }\n'
           '                    YIELD_GFX();\n'
           '                }\n'
           '                break;\n')
    new = ('                // Else the value may come from a fence that thread has yet to write: let it\n'
           '                // catch up before yielding to other queues.\n'
           '                // dmc-android-waitstats: time until the value is there (GOW3_FRAME_STATS).\n'
           '                if (!wait_reg_mem->Test(regs.reg_array)) {\n'
           '                    const auto mem_start = std::chrono::steady_clock::now();\n'
           '                    while (!wait_reg_mem->Test(regs.reg_array)) {\n'
           '                        if (rasterizer && !rasterizer->DrawPipeIdle()) {\n'
           '                            rasterizer->DrainDrawPipe(static_cast<u32>(opcode));\n'
           '                            continue;\n'
           '                        }\n'
           '                        YIELD_GFX();\n'
           '                    }\n'
           '                    Gow3Stats::reg_mem_wait_ns.fetch_add(\n'
           '                        std::chrono::duration_cast<std::chrono::nanoseconds>(\n'
           '                            std::chrono::steady_clock::now() - mem_start).count(),\n'
           '                        std::memory_order_relaxed);\n'
           '                    Gow3Stats::reg_mem_waits.fetch_add(1, std::memory_order_relaxed);\n'
           '                }\n'
           '                break;\n')
    return replace_once(text, old, new, 'liverpool WAIT_REG_MEM')


def patch_driver_waitstats(text):
    old = ('            presenter->GetRasterizer().GetPipelineCache().ReportCompilerStats();\n'
           '            Vulkan::WaitDiagnostics::Report();\n')
    new = ('            // dmc-android-waitstats: where the GPU command thread waited (per frame).\n'
           '            {\n'
           '                const double per = frames ? 1e6 * frames : 1e6;\n'
           '                const u64 prepares_now = Gow3Stats::prepares.exchange(0);\n'
           '                std::printf("Wait sites: display label %.1f ms/frame (%.1f/frame), "\n'
           '                            "WAIT_REG_MEM %.1f ms/frame (%.1f/frame); flip PrepareFrame %.1f ms each\\n",\n'
           '                            Gow3Stats::vo_label_wait_ns.exchange(0) / per,\n'
           '                            frames ? double(Gow3Stats::vo_label_waits.exchange(0)) / frames : 0.0,\n'
           '                            Gow3Stats::reg_mem_wait_ns.exchange(0) / per,\n'
           '                            frames ? double(Gow3Stats::reg_mem_waits.exchange(0)) / frames : 0.0,\n'
           '                            prepares_now ? Gow3Stats::prepare_ns.exchange(0) / (1e6 * prepares_now) : 0.0);\n'
           '            }\n'
           + old)
    text = replace_once(text, old, new, 'driver wait sites')
    old = ('        const auto& group = port->groups[buffer.group_index];\n'
           '        frame = presenter->PrepareFrame(group, buffer.address_left);\n')
    new = ('        const auto& group = port->groups[buffer.group_index];\n'
           '        // dmc-android-waitstats: time in PrepareFrame (GOW3_FRAME_STATS).\n'
           '        const auto prepare_start = std::chrono::steady_clock::now();\n'
           '        frame = presenter->PrepareFrame(group, buffer.address_left);\n'
           '        Gow3Stats::prepare_ns.fetch_add(\n'
           '            std::chrono::duration_cast<std::chrono::nanoseconds>(\n'
           '                std::chrono::steady_clock::now() - prepare_start).count(),\n'
           '            std::memory_order_relaxed);\n'
           '        Gow3Stats::prepares.fetch_add(1, std::memory_order_relaxed);\n')
    return replace_once(text, old, new, 'driver PrepareFrame')

WAITSTATS2_MARK = 'dmc-android-waitstats2'


def patch_toggles_waitstats2(text):
    old = '/// Wall time the GPU command thread waited for guest submissions (ns).\n'
    new = ('/// dmc-android-waitstats2: the parts of PrepareFrame (ns): a free presenter frame, the\n'
           '/// display image refresh, the submission flush, the GOW3_FRAMES_AHEAD wait; and the count.\n'
           'inline std::atomic<std::uint64_t> pf_free_ns{0}, pf_update_ns{0}, pf_flush_ns{0},\n'
           '    pf_ahead_ns{0}, pf_count{0};\n'
           + old)
    return replace_once(text, old, new, 'gow3_toggles waitstats2')


def _timed(indent, call, counter):
    return (f'{indent}{{ // dmc-android-waitstats2\n'
            f'{indent}    const auto part_start = std::chrono::steady_clock::now();\n'
            f'{indent}    {call}\n'
            f'{indent}    Gow3Stats::{counter}.fetch_add(\n'
            f'{indent}        std::chrono::duration_cast<std::chrono::nanoseconds>(\n'
            f'{indent}            std::chrono::steady_clock::now() - part_start).count(),\n'
            f'{indent}        std::memory_order_relaxed);\n'
            f'{indent}}}\n')


def patch_presenter_waitstats2(text):
    text = replace_once(text, '#include "gow3_graphics.h"\n',
                        '#include "gow3_graphics.h"\n#include "gow3_toggles.h" // dmc-android-waitstats2\n',
                        'presenter include')
    old = ('    }\n\n    Frame* frame = GetRenderFrame();\n\n    const auto frame_subresources')
    new = ('    }\n\n    Frame* frame = nullptr;\n'
           + _timed('    ', 'frame = GetRenderFrame();', 'pf_free_ns')
           + '    Gow3Stats::pf_count.fetch_add(1, std::memory_order_relaxed);\n'
           '\n    const auto frame_subresources')
    text = replace_once(text, old, new, 'PrepareFrame GetRenderFrame')
    old = '        texture_cache.UpdateImage(image_id);\n'
    text = replace_once(text, old, _timed('        ', 'texture_cache.UpdateImage(image_id);', 'pf_update_ns'),
                        'PrepareFrame UpdateImage')
    old = '    SubmitInfo info{};\n    draw_scheduler.Flush(info);\n'
    text = replace_once(text, old, '    SubmitInfo info{};\n' + _timed('    ', 'draw_scheduler.Flush(info);', 'pf_flush_ns'),
                        'PrepareFrame Flush')
    old = '                draw_scheduler.Wait(tick);\n'
    return replace_once(text, old, _timed('                ', 'draw_scheduler.Wait(tick);', 'pf_ahead_ns'),
                        'PrepareFrame frames-ahead wait')


def patch_driver_waitstats2(text):
    old = '            presenter->GetRasterizer().GetPipelineCache().ReportCompilerStats();\n'
    new = ('            { // dmc-android-waitstats2: PrepareFrame in parts (ms per flip)\n'
           '                const u64 n = Gow3Stats::pf_count.exchange(0);\n'
           '                const double per = n ? 1e6 * n : 1e6;\n'
           '                std::printf("PrepareFrame parts: free frame %.1f, display image %.1f, "\n'
           '                            "flush %.1f, frames-ahead wait %.1f ms (%llu flips)\\n",\n'
           '                            Gow3Stats::pf_free_ns.exchange(0) / per,\n'
           '                            Gow3Stats::pf_update_ns.exchange(0) / per,\n'
           '                            Gow3Stats::pf_flush_ns.exchange(0) / per,\n'
           '                            Gow3Stats::pf_ahead_ns.exchange(0) / per,\n'
           '                            static_cast<unsigned long long>(n));\n'
           '            }\n'
           + old)
    return replace_once(text, old, new, 'driver PrepareFrame parts')

WAITSTATS3_MARK = 'dmc-android-waitstats3'


def patch_toggles_waitstats3(text):
    old = '/// Wall time the GPU command thread waited for guest submissions (ns).\n'
    new = ('/// dmc-android-waitstats3: Scheduler::SubmitExecution on the GPU command thread in parts\n'
           '/// (ns): submit callback (barriers + sparse arena binds), recorder sync, host copies,\n'
           '/// end, vkQueueSubmit, pending operations; submissions counted. gpu_pthread marks the thread.\n'
           'inline std::atomic<std::uint64_t> se_callback_ns{0}, se_sync_ns{0}, se_copies_ns{0},\n'
           '    se_end_ns{0}, se_submit_ns{0}, se_pending_ns{0}, se_count{0};\n'
           'inline std::atomic<unsigned long> gpu_pthread{0};\n'
           + old)
    return replace_once(text, old, new, 'gow3_toggles waitstats3')


def patch_liverpool_waitstats3(text):
    old = '    gpu_tid = gettid();\n'
    new = old + '    Gow3Stats::gpu_pthread.store((unsigned long)pthread_self()); // dmc-android-waitstats3\n'
    return replace_once(text, old, new, 'liverpool gpu_pthread')


def patch_scheduler_waitstats3(text):
    def timed(line, counter):
        body = line.strip()
        return (f'    {{ // dmc-android-waitstats3\n'
                f'        const bool se_gpu = Gow3Stats::enabled &&\n'
                f'            (unsigned long)pthread_self() == Gow3Stats::gpu_pthread.load(std::memory_order_relaxed);\n'
                f'        const auto se_start = std::chrono::steady_clock::now();\n'
                f'        {body}\n'
                f'        if (se_gpu) Gow3Stats::{counter}.fetch_add(std::chrono::duration_cast<std::chrono::nanoseconds>(\n'
                f'            std::chrono::steady_clock::now() - se_start).count(), std::memory_order_relaxed);\n'
                f'    }}\n')
    old = '    if (on_submit) {\n        on_submit(info);\n    }\n'
    new = ('    { // dmc-android-waitstats3\n'
           '        const bool se_gpu = Gow3Stats::enabled &&\n'
           '            (unsigned long)pthread_self() == Gow3Stats::gpu_pthread.load(std::memory_order_relaxed);\n'
           '        if (se_gpu) Gow3Stats::se_count.fetch_add(1, std::memory_order_relaxed);\n'
           '        const auto se_start = std::chrono::steady_clock::now();\n'
           '        if (on_submit) {\n            on_submit(info);\n        }\n'
           '        if (se_gpu) Gow3Stats::se_callback_ns.fetch_add(std::chrono::duration_cast<std::chrono::nanoseconds>(\n'
           '            std::chrono::steady_clock::now() - se_start).count(), std::memory_order_relaxed);\n'
           '    }\n')
    text = replace_once(text, old, new, 'SubmitExecution callback')
    for before, target, after, counter, what in [
            ('', '    SyncRecording();', '\n    // 提交前收口保证', 'se_sync_ns', 'SubmitExecution SyncRecording'),
            ('    // Guest memory copies into staging read by this submission (copy threads).\n',
             '    WaitHostCopies();', '\n', 'se_copies_ns', 'SubmitExecution WaitHostCopies'),
            ('', '    Check(current_cmdbuf.end());', '\n', 'se_end_ns', 'SubmitExecution end'),
            ('', '    auto submit_result = instance.GetGraphicsQueue().submit(submit_info, info.fence);', '\n',
             'se_submit_ns', 'SubmitExecution vkQueueSubmit'),
            ('', '    PopPendingOperations();', '\n}\n\nvoid Scheduler::PriorityPendingOpsThread', 'se_pending_ns',
             'SubmitExecution PopPendingOperations')]:
        if target.strip().startswith('auto submit_result'):
            # the result is used after the block: declared outside it
            new = ('    vk::Result submit_result{};\n'
                   + timed('    submit_result = instance.GetGraphicsQueue().submit(submit_info, info.fence);', counter))
        else:
            new = timed(target, counter)
        text = replace_once(text, before + target + after, before + new + after.lstrip('\n'), what)
    return text


def patch_driver_waitstats3(text):
    old = '            presenter->GetRasterizer().GetPipelineCache().ReportCompilerStats();\n'
    new = ('            { // dmc-android-waitstats3: GPU thread submissions in parts (ms per frame)\n'
           '                const double per = frames ? 1e6 * frames : 1e6;\n'
           '                std::printf("Submit parts (GPU thread): callback %.1f, recorder sync %.1f, host copies %.1f, "\n'
           '                            "end %.1f, vkQueueSubmit %.1f, pending ops %.1f ms/frame (%.1f submits/frame)\\n",\n'
           '                            Gow3Stats::se_callback_ns.exchange(0) / per, Gow3Stats::se_sync_ns.exchange(0) / per,\n'
           '                            Gow3Stats::se_copies_ns.exchange(0) / per, Gow3Stats::se_end_ns.exchange(0) / per,\n'
           '                            Gow3Stats::se_submit_ns.exchange(0) / per, Gow3Stats::se_pending_ns.exchange(0) / per,\n'
           '                            frames ? double(Gow3Stats::se_count.exchange(0)) / frames : 0.0);\n'
           '            }\n'
           + old)
    return replace_once(text, old, new, 'driver submit parts')

WAITSTATS4_MARK = 'dmc-android-waitstats4'
SE_SEGMENTS = ['lock', 'producer+tick', 'callback', 'EndRendering', 'sync+guard', 'host copies',
               'ObserveSubmit', 'end', 'imgui', 'vkQueueSubmit', 'Refresh', 'new cmdbuf', 'pending ops']


def patch_toggles_waitstats4(text):
    old = '/// Wall time the GPU command thread waited for guest submissions (ns).\n'
    new = ('/// dmc-android-waitstats4: Scheduler::SubmitExecution on the GPU command thread, split by\n'
           '/// checkpoints into consecutive segments (ns; names in driver.cpp).\n'
           f'inline std::atomic<std::uint64_t> se_seg_ns[{len(SE_SEGMENTS)}]{{}};\n'
           + old)
    return replace_once(text, old, new, 'gow3_toggles waitstats4')


def patch_scheduler_waitstats4(text):
    def cp(i):
        return f'    se_cp({i}); // dmc-android-waitstats4\n'
    old = 'void Scheduler::SubmitExecution(SubmitInfo& info) {\n    std::scoped_lock lk{submit_mutex};\n'
    new = ('void Scheduler::SubmitExecution(SubmitInfo& info) {\n'
           '    // dmc-android-waitstats4: segment timer (GOW3_FRAME_STATS, GPU command thread only).\n'
           '    const bool se_on = Gow3Stats::enabled &&\n'
           '        (unsigned long)pthread_self() == Gow3Stats::gpu_pthread.load(std::memory_order_relaxed);\n'
           '    auto se_t = std::chrono::steady_clock::now();\n'
           '    const auto se_cp = [&](int i) {\n'
           '        const auto now = std::chrono::steady_clock::now();\n'
           '        if (se_on) Gow3Stats::se_seg_ns[i].fetch_add(\n'
           '            std::chrono::duration_cast<std::chrono::nanoseconds>(now - se_t).count(),\n'
           '            std::memory_order_relaxed);\n'
           '        se_t = now;\n'
           '    };\n'
           '    std::scoped_lock lk{submit_mutex};\n' + cp(0))
    text = replace_once(text, old, new, 'SubmitExecution start')
    pairs = [
        ('    const u64 signal_value = work_semaphore.NextTick();\n', 1, 'after'),
        ('    EndRendering();\n    if (auto* profiler = GpuProfiler::Get(); profiler && profiler->Records(this)) {\n', 2, 'before'),
        ('        profiler->Mark(0x5B317ull, [] { return std::string{"(between submissions: GPU idle)"}; });\n    }\n', 3, 'after'),
        ('    // Guest memory copies into staging read by this submission (copy threads).\n', 4, 'before'),
        ('    ObserveSubmit(current_cmdbuf);\n', 5, 'before'),
        ('    ObserveSubmit(current_cmdbuf);\n', 6, 'after'),
        ('\n    const vk::Semaphore timeline = work_semaphore.Handle();\n', 7, 'before'),
        ('    ImGui::Core::TextureManager::Submit();\n', 8, 'after'),
        ('    work_semaphore.Refresh();\n    AllocateWorkerCommandBuffers();\n', 9, 'refresh'),
        ('    AllocateWorkerCommandBuffers();\n\n    // Apply pending operations\n', 11, 'between'),
    ]
    for anchor, i, where in pairs:
        if where == 'after':
            text = replace_once(text, anchor, anchor + cp(i), f'SubmitExecution cp{i}')
        elif where == 'before':
            if anchor.startswith('\n'):
                text = replace_once(text, anchor, '\n' + cp(i) + anchor[1:], f'SubmitExecution cp{i}')
            else:
                text = replace_once(text, anchor, cp(i) + anchor, f'SubmitExecution cp{i}')
        elif where == 'refresh':
            text = replace_once(text, anchor, cp(9) + '    work_semaphore.Refresh();\n' + cp(10)
                                + '    AllocateWorkerCommandBuffers();\n', 'SubmitExecution cp9/cp10')
        else:
            first = '    AllocateWorkerCommandBuffers();\n'
            text = replace_once(text, anchor, first + cp(i) + anchor[len(first):], f'SubmitExecution cp{i}')
    old = '}\n\nvoid Scheduler::PriorityPendingOpsThread'
    return replace_once(text, old, cp(12) + old, 'SubmitExecution cp12')


def patch_driver_waitstats4(text):
    old = '            presenter->GetRasterizer().GetPipelineCache().ReportCompilerStats();\n'
    names = ', '.join(f'{n} %.2f' for n in SE_SEGMENTS)
    args = ',\n'.join(f'                            Gow3Stats::se_seg_ns[{i}].exchange(0) / per'
                      for i in range(len(SE_SEGMENTS)))
    new = ('            { // dmc-android-waitstats4: SubmitExecution segments (ms per frame, GPU thread)\n'
           '                const double per = frames ? 1e6 * frames : 1e6;\n'
           f'                std::printf("Submit segments: {names} ms/frame\\n",\n'
           f'{args});\n'
           '            }\n'
           + old)
    return replace_once(text, old, new, 'driver submit segments')

DEPTHCOPY_MARK = 'dmc-android-depthcopy'


def patch_runtime_depthcopy(text):
    """vk_runtime.cpp CopyColorAndDepth: a depth <-> color copy goes through a buffer when the
    device lacks VK_KHR_maintenance8 (Turnip on the tablet; NVIDIA has it and copies directly).
    GOW3_DEPTH_COPY_BUFFER=1 forces that buffer path everywhere (to reproduce the tablet on the
    PC); every new format pair is logged once (up to 24)."""
    text = replace_once(text, '#include <boost/container/small_vector.hpp>\n',
                        '#include <boost/container/small_vector.hpp>\n#include <cstdio>\n#include <cstdlib>\n'
                        '#include <mutex>\n#include <set>\n#include <tuple> // dmc-android-depthcopy\n',
                        'vk_runtime includes')
    old = ('void Runtime::CopyColorAndDepth(VideoCore::Image* src, VideoCore::Image* dst) {\n'
           '    if (src->info.num_samples == 1 && dst->info.num_samples == 1) {\n'
           '        if (instance.IsMaintenance8Supported() ||\n'
           '            src->info.props.is_depth == dst->info.props.is_depth) {\n')
    new = ('void Runtime::CopyColorAndDepth(VideoCore::Image* src, VideoCore::Image* dst) {\n'
           '    // dmc-android-depthcopy: GOW3_DEPTH_COPY_BUFFER=1 takes the buffer path (as without\n'
           '    // VK_KHR_maintenance8); each format pair is logged once.\n'
           '    static const bool force_buffer = [] {\n'
           '        const char* v = std::getenv("GOW3_DEPTH_COPY_BUFFER");\n'
           '        return v && v[0] == \'1\';\n'
           '    }();\n'
           '    {\n'
           '        static std::mutex logged_mutex;\n'
           '        static std::set<std::tuple<int, int, int>> logged;\n'
           '        const bool cross = src->info.props.is_depth != dst->info.props.is_depth;\n'
           '        const bool direct = !cross || (instance.IsMaintenance8Supported() && !force_buffer);\n'
           '        std::scoped_lock lock{logged_mutex};\n'
           '        if (logged.size() < 24 &&\n'
           '            logged.emplace(int(src->info.pixel_format), int(dst->info.pixel_format), int(direct)).second) {\n'
           '            std::printf("Depth copy: %s -> %s, %ux%u -> %ux%u, %u samples, %s\\n",\n'
           '                        vk::to_string(src->info.pixel_format).c_str(),\n'
           '                        vk::to_string(dst->info.pixel_format).c_str(), src->info.size.width,\n'
           '                        src->info.size.height, dst->info.size.width, dst->info.size.height,\n'
           '                        unsigned(dst->info.num_samples),\n'
           '                        direct ? "vkCmdCopyImage" : "through a buffer");\n'
           '        }\n'
           '    }\n'
           '    if (src->info.num_samples == 1 && dst->info.num_samples == 1) {\n'
           '        if ((instance.IsMaintenance8Supported() && !force_buffer) ||\n'
           '            src->info.props.is_depth == dst->info.props.is_depth) {\n')
    return replace_once(text, old, new, 'CopyColorAndDepth')

DEPTHRANGE_MARK = 'dmc-android-depthrange'


def patch_rasterizer_depthrange(text):
    """vk_rasterizer.cpp viewports: without VK_EXT_depth_range_unrestricted (Turnip; NVIDIA has
    it) a guest depth range outside [0,1] is clamped, which changes where every depth lands.
    GOW3_DEPTH_RANGE_CLAMP=1 clamps on the PC as well (to reproduce the tablet); each distinct
    clamped range is logged once (up to 16)."""
    old = ('        if (!instance.IsDepthRangeUnrestrictedSupported()) {\n'
           '            // Unrestricted depth range not supported by device. Restrict to valid range.\n'
           '            viewport.minDepth = std::max(viewport.minDepth, 0.f);\n'
           '            viewport.maxDepth = std::min(viewport.maxDepth, 1.f);\n'
           '        }\n')
    new = ('        // dmc-android-depthrange: GOW3_DEPTH_RANGE_CLAMP=1 clamps as without the extension;\n'
           '        // each clamped range is logged once.\n'
           '        static const bool force_depth_clamp = [] {\n'
           '            const char* v = std::getenv("GOW3_DEPTH_RANGE_CLAMP");\n'
           '            return v && v[0] == \'1\';\n'
           '        }();\n'
           '        if (!instance.IsDepthRangeUnrestrictedSupported() || force_depth_clamp) {\n'
           '            if (viewport.minDepth < 0.f || viewport.maxDepth > 1.f || viewport.minDepth > 1.f ||\n'
           '                viewport.maxDepth < 0.f) {\n'
           '                static std::mutex clamp_mutex;\n'
           '                static std::vector<std::pair<float, float>> clamp_seen;\n'
           '                std::scoped_lock clamp_lock{clamp_mutex};\n'
           '                const std::pair<float, float> range{viewport.minDepth, viewport.maxDepth};\n'
           '                if (clamp_seen.size() < 16 &&\n'
           '                    std::find(clamp_seen.begin(), clamp_seen.end(), range) == clamp_seen.end()) {\n'
           '                    clamp_seen.push_back(range);\n'
           '                    std::printf("Depth range clamped: [%g, %g] (zscale %g, zoffset %g, clip %s, "\n'
           '                                "viewport %gx%g)\\n",\n'
           '                                range.first, range.second, zscale, zoffset,\n'
           '                                regs.clipper_control.clip_space == AmdGpu::ClipSpace::MinusWToW\n'
           '                                    ? "-1..1" : "0..1",\n'
           '                                double(vp.xscale) * 2.0, double(vp.yscale) * 2.0);\n'
           '                }\n'
           '            }\n'
           '            // Unrestricted depth range not supported by device. Restrict to valid range.\n'
           '            viewport.minDepth = std::max(viewport.minDepth, 0.f);\n'
           '            viewport.maxDepth = std::min(viewport.maxDepth, 1.f);\n'
           '        }\n')
    text = replace_once(text, old, new, 'viewport depth range')
    return replace_once(text, '#include <xxhash.h>\n',
                        '#include <xxhash.h>\n#include <algorithm>\n#include <cstdio>\n#include <cstdlib>\n'
                        '#include <mutex>\n#include <utility>\n#include <vector> // dmc-android-depthrange\n',
                        'rasterizer includes')

SHADOWS_MARK = 'dmc-android-shadows'
NAME2_MARK = 'dmc-android-name2'


def patch_launch_params_shadows(text):
    """LaunchParams.kt: a Graphics row "Shadows" (dmc.ini dmc_shadows, default on)."""
    old = ('            descriptionRes = R.string.param_desc_display_stretch,\n'
           '        ),\n')
    new = old + ('        LaunchParam(\n'
                 '            // dmc-android-shadows: DmC\'s dynamic shadows; off sets DynamicShadows=False and\n'
                 '            // LightEnvironmentShadows=False in the game\'s own config (run-bionic.sh, DMC_INI_SET).\n'
                 '            key = "dmc_shadows", labelRes = R.string.param_dmc_shadows, category = LaunchCategory.GRAPHICS,\n'
                 '            options = listOf(\n'
                 '                LaunchOption("1", R.string.param_option_on),\n'
                 '                LaunchOption("0", R.string.param_option_off),\n'
                 '            ),\n'
                 '            defaultValue = "1",\n'
                 '            descriptionRes = R.string.param_desc_dmc_shadows,\n'
                 '        ),\n')
    return replace_once(text, old, new, 'LaunchParams shadows row')


def patch_strings_shadows_en(text):
    old = '    <string name="param_vsync">VSync</string>\n'
    new = old + ('    <string name="param_dmc_shadows">Shadows</string><!-- dmc-android-shadows -->\n'
                 '    <string name="param_desc_dmc_shadows">DmC\\\'s dynamic shadows (characters, enemies, '
                 'moving lights). OFF removes them through the game\\\'s own settings: a cleaner picture on '
                 'drivers that draw them wrong, and a little more speed. Takes effect on the next launch.</string>\n')
    return replace_once(text, old, new, 'strings shadows en')


def patch_strings_shadows_zh(text):
    old = '    <string name="param_vsync">垂直同步</string>\n'
    new = old + ('    <string name="param_dmc_shadows">阴影</string><!-- dmc-android-shadows -->\n'
                 '    <string name="param_desc_dmc_shadows">DmC 的动态阴影（角色、敌人、移动光源）。关闭后通过游戏自身设置去掉阴影：'
                 '在阴影绘制错误的驱动上画面更干净，速度也略快。下次启动生效。</string>\n')
    return replace_once(text, old, new, 'strings shadows zh')


def patch_run_bionic_shadows(text):
    old = ('        echo "DmC: dmc.env: $(tr \'\\n\' \' \' < "$data_root/dmc.env")"\n'
           '    fi\n')
    new = old + ('    # dmc-android-shadows: dmc.ini dmc_shadows=0 (launcher: Graphics > Shadows) turns DmC\'s\n'
                 '    # dynamic shadows off in its own config (src/runtime_dmc_files.c). A DMC_INI_SET from\n'
                 '    # dmc.env wins.\n'
                 '    dmc_shadows=$(sed -n \'s/^dmc_shadows=//p\' "$GOW3_CONFIG" 2>/dev/null | tail -n 1)\n'
                 '    if [ "$dmc_shadows" = 0 ] && [ -z "${DMC_INI_SET:-}" ]; then\n'
                 '        export DMC_INI_SET=DynamicShadows=False,LightEnvironmentShadows=False\n'
                 '    fi\n'
                 '    echo "DmC: shadows ${dmc_shadows:-1} (0 = off), DMC_INI_SET=${DMC_INI_SET:-none}"\n')
    return replace_once(text, old, new, 'run-bionic shadows')


def patch_app_name2(text):
    return replace_once(text, '<string name="app_name">DMC DE</string><!-- dmc-android-name -->',
                        '<string name="app_name">DmC Definitive Edition</string><!-- dmc-android-name dmc-android-name2 -->',
                        'app_name DmC Definitive Edition')


SHADOWS2_MARK = 'dmc-android-shadows2'
SHADOWS_DESC_EN = ('    <string name="param_desc_dmc_shadows">DmC\\\'s dynamic shadows (characters, enemies, '
                   'moving lights). OFF removes them through the game\\\'s own settings: a cleaner picture on '
                   'drivers that draw them wrong, and a little more speed. Takes effect on the next launch.'
                   '</string><!-- dmc-android-shadows2 -->\n')


def patch_strings_shadows2_en(text):
    """strings.xml: the Shadows description with its apostrophes escaped (aapt: "Invalid unicode
    escape sequence" for a bare ' in the first version)."""
    import re
    new, n = re.subn(r'    <string name="param_desc_dmc_shadows">.*?</string>\n', lambda m: SHADOWS_DESC_EN, text)
    if n != 1:
        sys.exit(f'ERROR: strings shadows2: param_desc_dmc_shadows found {n} times (expected 1).')
    return new

SHADOWS3_MARK = 'dmc-android-shadows3'


def patch_rasterizer_noshadows(text):
    """vk_rasterizer.cpp DrawRecord: GOW3_DMC_NO_SHADOWS=1 leaves out the shadow-depth draws.
    DmC renders its shadow maps as depth-only draws (no color target, no pixel shader) into square
    depth images without stencil (1024x1024 D32Sfloat in the first level); the scene depth is
    D32SfloatS8Uint at the render size. Such a draw still begins its render pass (the map's clear
    happens) but draws nothing, so the map stays at its clear value: nothing is in shadow. The
    game's own DynamicShadows=False crashes DmC PS4 (guest fault at 0xa735ba); this does not touch
    the game."""
    old = ('    const auto state = BeginRendering(pipeline);\n'
           '\n'
           '    if (!inputs_resolved) {\n')
    new = ('    const auto state = BeginRendering(pipeline);\n'
           '\n'
           '    // dmc-android-shadows3: shadows off (launcher Graphics > Shadows, GOW3_DMC_NO_SHADOWS=1).\n'
           '    static const bool no_shadows = [] {\n'
           '        const char* v = std::getenv("GOW3_DMC_NO_SHADOWS");\n'
           '        return v && v[0] == \'1\';\n'
           '    }();\n'
           '    if (no_shadows && db_desc.first &&\n'
           '        !pipeline->GetStages()[u32(Shader::SwStage::Fragment)]) {\n'
           '        bool any_color = false;\n'
           '        for (u32 cb = 0; cb < state.num_color_attachments; ++cb) {\n'
           '            any_color |= bool(state.color_attachments[cb].image_view);\n'
           '        }\n'
           '        const auto& depth_image = texture_cache.GetImage(db_desc.first);\n'
           '        const u32 w = depth_image.info.size.width, h = depth_image.info.size.height;\n'
           '        if (!any_color && !depth_image.info.props.has_stencil && w == h && w >= 256) {\n'
           '            static std::mutex shadow_log_mutex;\n'
           '            static std::vector<u64> shadow_logged;\n'
           '            {\n'
           '                std::scoped_lock lock{shadow_log_mutex};\n'
           '                const u64 id = (u64(w) << 40) | (u64(h) << 16) | u64(depth_image.info.pixel_format);\n'
           '                if (shadow_logged.size() < 8 &&\n'
           '                    std::find(shadow_logged.begin(), shadow_logged.end(), id) == shadow_logged.end()) {\n'
           '                    shadow_logged.push_back(id);\n'
           '                    std::printf("Shadows off: depth-only draws into %ux%u %s are left out\\n", w, h,\n'
           '                                vk::to_string(depth_image.info.pixel_format).c_str());\n'
           '                }\n'
           '            }\n'
           '            if (needs_barrier) {\n'
           '                runtime.FlushBarriers();\n'
           '            }\n'
           '            scheduler.BeginRenderingForDraw(state); // the clear of the map still happens\n'
           '            DebugState.IncDrawCall();\n'
           '            ResetBindings(false);\n'
           '            scheduler.KickRecording();\n'
           '            return;\n'
           '        }\n'
           '    }\n'
           '\n'
           '    if (!inputs_resolved) {\n')
    return replace_once(text, old, new, 'DrawRecord shadows off')


def patch_run_bionic_shadows3(text):
    old = ('    if [ "$dmc_shadows" = 0 ] && [ -z "${DMC_INI_SET:-}" ]; then\n'
           '        export DMC_INI_SET=DynamicShadows=False,LightEnvironmentShadows=False\n'
           '    fi\n'
           '    echo "DmC: shadows ${dmc_shadows:-1} (0 = off), DMC_INI_SET=${DMC_INI_SET:-none}"\n')
    new = ('    # dmc-android-shadows3: not through the game\'s config (DynamicShadows=False crashes DmC\n'
           '    # PS4): the shadow-depth draws are left out on the GPU side (vk_rasterizer.cpp).\n'
           '    if [ "$dmc_shadows" = 0 ]; then\n'
           '        export GOW3_DMC_NO_SHADOWS=${GOW3_DMC_NO_SHADOWS:-1}\n'
           '    fi\n'
           '    echo "DmC: shadows ${dmc_shadows:-1} (0 = off), GOW3_DMC_NO_SHADOWS=${GOW3_DMC_NO_SHADOWS:-0}, DMC_INI_SET=${DMC_INI_SET:-none}"\n')
    return replace_once(text, old, new, 'run-bionic shadows3')


SHADOWS3_DESC_EN = ('    <string name="param_desc_dmc_shadows">DmC\\\'s dynamic shadows (characters, enemies, '
                    'moving lights). OFF leaves out the shadow-map drawing on the GPU: a cleaner picture on '
                    'drivers that draw them wrong, and a little more speed. Takes effect on the next launch.'
                    '</string><!-- dmc-android-shadows2 dmc-android-shadows3 -->\n')
SHADOWS3_DESC_ZH = ('    <string name="param_desc_dmc_shadows">DmC 的动态阴影（角色、敌人、移动光源）。关闭后在 GPU 端跳过阴影贴图的绘制：'
                    '在阴影绘制错误的驱动上画面更干净，速度也略快。下次启动生效。</string><!-- dmc-android-shadows3 -->\n')


def _replace_desc(text, line, what):
    import re
    new, n = re.subn(r'    <string name="param_desc_dmc_shadows">.*?</string>[^\n]*\n', lambda m: line, text)
    if n != 1:
        sys.exit(f'ERROR: {what}: param_desc_dmc_shadows found {n} times (expected 1).')
    return new


def patch_strings_shadows3_en(text):
    return _replace_desc(text, SHADOWS3_DESC_EN, 'strings shadows3 en')


def patch_strings_shadows3_zh(text):
    return _replace_desc(text, SHADOWS3_DESC_ZH, 'strings shadows3 zh')

SKIPSHADERS_MARK = 'dmc-android-skipshaders'


def patch_rasterizer_skipshaders(text):
    """vk_rasterizer.cpp DrawRecord: GOW3_SKIP_SHADERS=<list> leaves out draws by shader hash, to
    find a pass by trying (the hashes the GPU profiler prints as "vs ... ps ..."). Entries are
    comma separated: "H" matches a draw whose vertex or pixel shader hash is H; "V/P" matches
    vertex shader V together with pixel shader P (0 = no pixel shader). The render pass still
    begins (its clears happen), only the draw is left out. Each entry is logged when it first
    matches."""
    old = ('            scheduler.BeginRenderingForDraw(state); // the clear of the map still happens\n'
           '            DebugState.IncDrawCall();\n'
           '            ResetBindings(false);\n'
           '            scheduler.KickRecording();\n'
           '            return;\n'
           '        }\n'
           '    }\n'
           '\n'
           '    if (!inputs_resolved) {\n')
    new = ('            scheduler.BeginRenderingForDraw(state); // the clear of the map still happens\n'
           '            DebugState.IncDrawCall();\n'
           '            ResetBindings(false);\n'
           '            scheduler.KickRecording();\n'
           '            return;\n'
           '        }\n'
           '    }\n'
           '    // dmc-android-skipshaders: GOW3_SKIP_SHADERS=H,V/P,... leaves out draws by shader hash.\n'
           '    struct SkipEntry {\n'
           '        u64 vs, ps;\n'
           '        bool pair;\n'
           '        bool logged;\n'
           '    };\n'
           '    static std::vector<SkipEntry> skip_entries = [] {\n'
           '        std::vector<SkipEntry> list;\n'
           '        const char* v = std::getenv("GOW3_SKIP_SHADERS");\n'
           '        for (std::string rest = v ? v : ""; !rest.empty();) {\n'
           '            const size_t comma = rest.find(\',\');\n'
           '            const std::string item = rest.substr(0, comma);\n'
           '            rest = comma == std::string::npos ? std::string{} : rest.substr(comma + 1);\n'
           '            if (item.empty()) continue;\n'
           '            const size_t slash = item.find(\'/\');\n'
           '            SkipEntry entry{std::strtoull(item.c_str(), nullptr, 16), 0, slash != std::string::npos, false};\n'
           '            if (entry.pair) entry.ps = std::strtoull(item.c_str() + slash + 1, nullptr, 16);\n'
           '            list.push_back(entry);\n'
           '        }\n'
           '        if (!list.empty()) std::printf("Skip shaders: %zu entries\\n", list.size());\n'
           '        return list;\n'
           '    }();\n'
           '    if (!skip_entries.empty()) {\n'
           '        const u64 vs_hash = pipeline->GetStage(Shader::SwStage::Vertex).pgm_hash;\n'
           '        const auto* ps_stage = pipeline->GetStages()[u32(Shader::SwStage::Fragment)];\n'
           '        const u64 ps_hash = ps_stage ? ps_stage->pgm_hash : 0;\n'
           '        for (auto& entry : skip_entries) {\n'
           '            const bool hit = entry.pair ? (vs_hash == entry.vs && ps_hash == entry.ps)\n'
           '                                        : (vs_hash == entry.vs || (ps_hash && ps_hash == entry.vs));\n'
           '            if (!hit) continue;\n'
           '            if (!entry.logged) {\n'
           '                entry.logged = true;\n'
           '                std::printf("Skip shaders: left out vs %016llx ps %016llx (%ux%u)\\n",\n'
           '                            (unsigned long long)vs_hash, (unsigned long long)ps_hash,\n'
           '                            unsigned(state.width), unsigned(state.height));\n'
           '            }\n'
           '            if (needs_barrier) {\n'
           '                runtime.FlushBarriers();\n'
           '            }\n'
           '            scheduler.BeginRenderingForDraw(state);\n'
           '            DebugState.IncDrawCall();\n'
           '            ResetBindings(false);\n'
           '            scheduler.KickRecording();\n'
           '            return;\n'
           '        }\n'
           '    }\n'
           '\n'
           '    if (!inputs_resolved) {\n')
    text = replace_once(text, old, new, 'DrawRecord skip shaders')
    return replace_once(text, '#include <vector> // dmc-android-depthrange\n',
                        '#include <vector> // dmc-android-depthrange\n#include <string> // dmc-android-skipshaders\n',
                        'rasterizer string include')

SHADOWS4_MARK = 'dmc-android-shadows4'


def patch_rasterizer_noshadows4(text):
    """vk_rasterizer.cpp: shadows off also leaves out the shadow casters drawn WITH a pixel shader
    (masked materials such as Dante's sword: its shadow stayed on the PC). A draw of at most 6
    indices into the map is kept (a clear or copy quad). Depth-only draws into other depth images
    without stencil are kept and logged once, to find further shadow maps."""
    old = ('    if (no_shadows && db_desc.first &&\n'
           '        !pipeline->GetStages()[u32(Shader::SwStage::Fragment)]) {\n')
    new = ('    // dmc-android-shadows4: with a pixel shader too (masked casters), except quads.\n'
           '    if (no_shadows && db_desc.first &&\n'
           '        (!pipeline->GetStages()[u32(Shader::SwStage::Fragment)] || regs.num_indices > 6)) {\n')
    text = replace_once(text, old, new, 'shadows off pixel shader casters')
    old = ('        if (!any_color && !depth_image.info.props.has_stencil && w == h && w >= 256) {\n')
    new = ('        if (!any_color && !depth_image.info.props.has_stencil && !(w == h && w >= 256)) {\n'
           '            static std::mutex kept_log_mutex;\n'
           '            static std::vector<u64> kept_logged;\n'
           '            std::scoped_lock lock{kept_log_mutex};\n'
           '            const u64 id = (u64(w) << 40) | (u64(h) << 16) | u64(depth_image.info.pixel_format);\n'
           '            if (kept_logged.size() < 8 &&\n'
           '                std::find(kept_logged.begin(), kept_logged.end(), id) == kept_logged.end()) {\n'
           '                kept_logged.push_back(id);\n'
           '                std::printf("Shadows off: depth-only draws into %ux%u %s are kept (not square)\\n", w, h,\n'
           '                            vk::to_string(depth_image.info.pixel_format).c_str());\n'
           '            }\n'
           '        }\n'
           + old)
    return replace_once(text, old, new, 'shadows off kept log')

FILTERLOG_MARK = 'dmc-android-filterlog'


def patch_rasterizer_filterlog(text):
    """vk_rasterizer.cpp BindTextures: every format sampled through a view whose format has no
    linear filtering on this device is logged once (up to 32), with the image size. A texture the
    game filters bilinearly comes out blocky (hard straight edges) when the driver cannot filter
    its format: the suspect for DmC's baked building shadows on Adreno."""
    old = ('            image_infos.emplace_back(VK_NULL_HANDLE, view, layout);\n'
           '            if (set_ok && binding_index < resolved.size()) {\n')
    new = ('            // dmc-android-filterlog: formats sampled without linear filtering support.\n'
           '            if (!is_storage) {\n'
           '                static std::mutex filter_log_mutex;\n'
           '                static std::vector<int> filter_logged;\n'
           '                const vk::Format view_format = image_view.info.format;\n'
           '                if (!instance.IsFormatSupported(view_format,\n'
           '                                                vk::FormatFeatureFlagBits2::eSampledImageFilterLinear)) {\n'
           '                    std::scoped_lock lock{filter_log_mutex};\n'
           '                    if (filter_logged.size() < 32 &&\n'
           '                        std::find(filter_logged.begin(), filter_logged.end(), int(view_format)) ==\n'
           '                            filter_logged.end()) {\n'
           '                        filter_logged.push_back(int(view_format));\n'
           '                        std::printf("Texture filter: %s cannot be filtered linearly here (first: %ux%u, "\n'
           '                                    "%u mips, image %s)\\n",\n'
           '                                    vk::to_string(view_format).c_str(), image.info.size.width,\n'
           '                                    image.info.size.height, image.info.resources.levels,\n'
           '                                    vk::to_string(image.info.pixel_format).c_str());\n'
           '                    }\n'
           '                }\n'
           '            }\n'
           + old)
    return replace_once(text, old, new, 'BindTextures filter log')

PASSDUMP_MARK = 'dmc-android-passdump'

PASSDUMP_HELPER = r'''
// dmc-android-passdump: GOW3_PASS_DUMP_TRIGGER=<file>. When the file exists it is removed and the
// next full frame (display pass to display pass) is dumped: the first color target of every
// render pass, as it is when the next pass begins, downscaled to at most 320 pixels wide and
// written as a PPM picture to GOW3_DUMP_DIR (default out/dump):
//   pass_<nnn>_<w>x<h>_<format>_vs<hash>_ps<hash>.ppm
// HDR formats are tone mapped (v / (1 + v)) the same way on every device, so a tablet dump and a
// PC dump of the same scene compare pass by pass.
static float DmcHalfToFloat(u16 h) {
    const u32 sign = u32(h & 0x8000) << 16;
    const u32 exp = (h >> 10) & 0x1f;
    const u32 mant = h & 0x3ff;
    u32 bits;
    if (exp == 0) {
        if (mant == 0) {
            bits = sign;
        } else {
            u32 m = mant;
            int e = -1;
            do { ++e; m <<= 1; } while ((m & 0x400) == 0);
            bits = sign | (u32(127 - 15 - e) << 23) | ((m & 0x3ff) << 13);
        }
    } else if (exp == 31) {
        bits = sign | 0x7f800000 | (mant << 13);
    } else {
        bits = sign | ((exp + 127 - 15) << 23) | (mant << 13);
    }
    float f;
    std::memcpy(&f, &bits, 4);
    return f;
}

/// Bytes per texel of the formats the dump can convert; 0 = not dumped.
static u32 DmcDumpTexelSize(vk::Format format) {
    switch (format) {
    case vk::Format::eR16G16B16A16Sfloat:
    case vk::Format::eR16G16B16A16Unorm:
        return 8;
    case vk::Format::eR8G8B8A8Unorm:
    case vk::Format::eR8G8B8A8Srgb:
    case vk::Format::eB8G8R8A8Unorm:
    case vk::Format::eB8G8R8A8Srgb:
    case vk::Format::eA2B10G10R10UnormPack32:
    case vk::Format::eR16G16Sfloat:
    case vk::Format::eR32Sfloat:
        return 4;
    case vk::Format::eR8G8Unorm:
    case vk::Format::eR16Sfloat:
        return 2;
    case vk::Format::eR8Unorm:
        return 1;
    default:
        return 0;
    }
}

/// One texel as RGB in [0, 1] (HDR tone mapped).
static void DmcDumpTexel(vk::Format format, const u8* p, float rgb[3]) {
    const auto tone = [](float v) { return v <= 0.f ? 0.f : (v != v ? 0.f : v / (1.f + v)); };
    u16 h[4];
    u32 w;
    float f;
    switch (format) {
    case vk::Format::eR16G16B16A16Sfloat:
        std::memcpy(h, p, 8);
        for (int i = 0; i < 3; ++i) rgb[i] = tone(DmcHalfToFloat(h[i]));
        return;
    case vk::Format::eR16G16B16A16Unorm:
        std::memcpy(h, p, 8);
        for (int i = 0; i < 3; ++i) rgb[i] = h[i] / 65535.f;
        return;
    case vk::Format::eR8G8B8A8Unorm:
    case vk::Format::eR8G8B8A8Srgb:
        for (int i = 0; i < 3; ++i) rgb[i] = p[i] / 255.f;
        return;
    case vk::Format::eB8G8R8A8Unorm:
    case vk::Format::eB8G8R8A8Srgb:
        for (int i = 0; i < 3; ++i) rgb[i] = p[2 - i] / 255.f;
        return;
    case vk::Format::eA2B10G10R10UnormPack32:
        std::memcpy(&w, p, 4);
        rgb[0] = (w & 0x3ff) / 1023.f;
        rgb[1] = ((w >> 10) & 0x3ff) / 1023.f;
        rgb[2] = ((w >> 20) & 0x3ff) / 1023.f;
        return;
    case vk::Format::eR16G16Sfloat:
        std::memcpy(h, p, 4);
        rgb[0] = tone(DmcHalfToFloat(h[0]));
        rgb[1] = tone(DmcHalfToFloat(h[1]));
        rgb[2] = 0.f;
        return;
    case vk::Format::eR32Sfloat:
        std::memcpy(&f, p, 4);
        rgb[0] = rgb[1] = rgb[2] = (f != f) ? 0.f : std::clamp(f, 0.f, 1.f);
        return;
    case vk::Format::eR8G8Unorm:
        rgb[0] = p[0] / 255.f;
        rgb[1] = p[1] / 255.f;
        rgb[2] = 0.f;
        return;
    case vk::Format::eR16Sfloat:
        std::memcpy(h, p, 2);
        rgb[0] = rgb[1] = rgb[2] = tone(DmcHalfToFloat(h[0]));
        return;
    case vk::Format::eR8Unorm:
        rgb[0] = rgb[1] = rgb[2] = p[0] / 255.f;
        return;
    default:
        rgb[0] = rgb[1] = rgb[2] = 0.f;
        return;
    }
}

static void DmcDumpPass(const Instance& instance, Scheduler& scheduler, Runtime& runtime,
                        VideoCore::Image& image, int index, u64 vs_hash, u64 ps_hash) {
    const vk::Format format = image.info.pixel_format;
    const u32 texel = DmcDumpTexelSize(format);
    const u32 w = image.info.size.width, h = image.info.size.height;
    if (!texel || !w || !h || image.info.num_samples > 1 || image.info.props.is_depth) {
        std::printf("Pass dump: pass %03d skipped (%ux%u %s)\n", index, w, h,
                    vk::to_string(format).c_str());
        return;
    }
    const VkBufferCreateInfo buffer_ci{.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
                                       .size = VkDeviceSize(w) * h * texel,
                                       .usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT};
    const VmaAllocationCreateInfo alloc_ci{
        .flags = VMA_ALLOCATION_CREATE_MAPPED_BIT | VMA_ALLOCATION_CREATE_HOST_ACCESS_RANDOM_BIT,
        .usage = VMA_MEMORY_USAGE_AUTO_PREFER_HOST};
    VkBuffer buffer{};
    VmaAllocation allocation{};
    VmaAllocationInfo info{};
    if (vmaCreateBuffer(instance.GetAllocator(), &buffer_ci, &alloc_ci, &buffer, &allocation,
                        &info) != VK_SUCCESS) {
        std::printf("Pass dump: pass %03d: no staging buffer\n", index);
        return;
    }
    scheduler.EndRendering();
    const vk::ImageLayout old_layout = image.backing->state.layout;
    runtime.Transit(&image, vk::ImageLayout::eTransferSrcOptimal, vk::PipelineStageFlagBits2::eTransfer,
                    vk::AccessFlagBits2::eTransferRead);
    runtime.FlushBarriers();
    const vk::Image src = image.GetImage();
    const vk::Buffer dst{buffer};
    scheduler.Record([src, dst, w, h](vk::CommandBuffer cmdbuf) {
        cmdbuf.copyImageToBuffer(src, vk::ImageLayout::eTransferSrcOptimal, dst,
                                 vk::BufferImageCopy{
                                     .imageSubresource = {vk::ImageAspectFlagBits::eColor, 0, 0, 1},
                                     .imageExtent = {w, h, 1}});
    });
    // Back to the layout the draw's descriptors were written with (the image may be sampled).
    if (old_layout != vk::ImageLayout::eUndefined && old_layout != vk::ImageLayout::eTransferSrcOptimal) {
        runtime.Transit(&image, old_layout, vk::PipelineStageFlagBits2::eAllCommands,
                        vk::AccessFlagBits2::eShaderRead | vk::AccessFlagBits2::eColorAttachmentRead);
        runtime.FlushBarriers();
    }
    const char* dir = std::getenv("GOW3_DUMP_DIR");
    char path[640];
    std::snprintf(path, sizeof(path), "%s/pass_%03d_%ux%u_%s_vs%016llx_ps%016llx.ppm",
                  dir && *dir ? dir : "out/dump", index, w, h, vk::to_string(format).c_str(),
                  (unsigned long long)vs_hash, (unsigned long long)ps_hash);
    scheduler.DeferPriorityOperation([allocator = instance.GetAllocator(), buffer, allocation, info,
                                      w, h, texel, format, file = std::string{path}] {
        vmaInvalidateAllocation(allocator, allocation, 0, VK_WHOLE_SIZE);
        const u32 step = std::max(1u, (w + 319) / 320);
        const u32 ow = w / step, oh = h / step;
        std::vector<u8> out(size_t(ow) * oh * 3);
        const u8* data = static_cast<const u8*>(info.pMappedData);
        for (u32 y = 0; y < oh; ++y) {
            for (u32 x = 0; x < ow; ++x) {
                float sum[3] = {0.f, 0.f, 0.f};
                for (u32 sy = 0; sy < step; ++sy) {
                    for (u32 sx = 0; sx < step; ++sx) {
                        float rgb[3];
                        const size_t at = (size_t(y * step + sy) * w + (x * step + sx)) * texel;
                        DmcDumpTexel(format, data + at, rgb);
                        for (int i = 0; i < 3; ++i) sum[i] += rgb[i];
                    }
                }
                for (int i = 0; i < 3; ++i) {
                    const float v = std::clamp(sum[i] / float(step * step), 0.f, 1.f);
                    out[(size_t(y) * ow + x) * 3 + i] = u8(v * 255.f + 0.5f);
                }
            }
        }
        if (FILE* f = std::fopen(file.c_str(), "wb")) {
            std::fprintf(f, "P6\n%u %u\n255\n", ow, oh);
            std::fwrite(out.data(), 1, out.size(), f);
            std::fclose(f);
        }
        vmaDestroyBuffer(allocator, buffer, allocation);
    });
}

'''


def patch_rasterizer_passdump(text):
    """vk_rasterizer.cpp: GOW3_PASS_DUMP_TRIGGER pass dump (see the helper's comment)."""
    old = '#include "video_core/texture_cache/texture_cache.h"\n\nnamespace Vulkan {\n'
    new = ('#include "video_core/texture_cache/texture_cache.h"\n#include <cstring> // dmc-android-passdump\n'
           '\nnamespace Vulkan {\n' + PASSDUMP_HELPER)
    text = replace_once(text, old, new, 'rasterizer pass dump helper')
    old = ('    UpdateDynamicState(pipeline, is_indexed);\n'
           '    MarkPass(pipeline, state);\n'
           '    const auto zpass_query = predication.PrepareDrawQuery();\n'
           '    const auto predicate_state = predication.CapturePredicate();\n'
           '    scheduler.BeginRenderingForDraw(state); // dmc-android-renderarea\n'
           '\n'
           '    const auto& vs_info = pipeline->GetStage(Shader::SwStage::Vertex);\n')
    new = ('    UpdateDynamicState(pipeline, is_indexed);\n'
           '    // dmc-android-passdump: one frame of render pass pictures (GOW3_PASS_DUMP_TRIGGER).\n'
           '    {\n'
           '        static const char* dump_trigger = std::getenv("GOW3_PASS_DUMP_TRIGGER");\n'
           '        static bool dump_recording = false;\n'
           '        static int dump_index = 0;\n'
           '        static VideoCore::ImageId dump_prev{};\n'
           '        static u64 dump_vs = 0, dump_ps = 0;\n'
           '        if (dump_trigger && scheduler.WillBeginRendering(state)) {\n'
           '            const bool display_pass = regs.color_buffers[0] &&\n'
           '                                      FrameCapture::IsDisplayBuffer(regs.color_buffers[0].Address());\n'
           '            const auto in_use = [&](VideoCore::ImageId id) {\n'
           '                if (id == db_desc.first) return true;\n'
           '                for (u32 cb = 0; cb < AmdGpu::NUM_COLOR_BUFFERS; ++cb) {\n'
           '                    if (cb_descs[cb].first == id) return true;\n'
           '                }\n'
           '                return false;\n'
           '            };\n'
           '            if (dump_recording && dump_prev && !in_use(dump_prev)) {\n'
           '                DmcDumpPass(instance, scheduler, runtime, texture_cache.GetImage(dump_prev),\n'
           '                            dump_index, dump_vs, dump_ps);\n'
           '            }\n'
           '            if (dump_recording) ++dump_index;\n'
           '            dump_prev = {};\n'
           '            if (display_pass) {\n'
           '                if (dump_recording) {\n'
           '                    std::printf("Pass dump: %d passes written\\n", dump_index);\n'
           '                    dump_recording = false;\n'
           '                } else if (std::remove(dump_trigger) == 0) {\n'
           '                    std::printf("Pass dump: recording one frame\\n");\n'
           '                    dump_recording = true;\n'
           '                    dump_index = 0;\n'
           '                }\n'
           '            }\n'
           '            if (dump_recording) {\n'
           '                for (u32 cb = 0; cb < state.num_color_attachments; ++cb) {\n'
           '                    if (state.color_attachments[cb].image_view && cb_descs[cb].first) {\n'
           '                        dump_prev = cb_descs[cb].first;\n'
           '                        break;\n'
           '                    }\n'
           '                }\n'
           '                dump_vs = pipeline->GetStage(Shader::SwStage::Vertex).pgm_hash;\n'
           '                const auto* dump_ps_stage = pipeline->GetStages()[u32(Shader::SwStage::Fragment)];\n'
           '                dump_ps = dump_ps_stage ? dump_ps_stage->pgm_hash : 0;\n'
           '            }\n'
           '        }\n'
           '    }\n'
           '    MarkPass(pipeline, state);\n'
           '    const auto zpass_query = predication.PrepareDrawQuery();\n'
           '    const auto predicate_state = predication.CapturePredicate();\n'
           '    scheduler.BeginRenderingForDraw(state); // dmc-android-renderarea\n'
           '\n'
           '    const auto& vs_info = pipeline->GetStage(Shader::SwStage::Vertex);\n')
    return replace_once(text, old, new, 'DrawRecord pass dump')

PASSDUMP2_MARK = 'dmc-android-passdump2'


def patch_rasterizer_passdump2(text):
    """vk_rasterizer.cpp: the pass dump uses VMA directly (vk_mem_alloc.h, as vk_presenter.cpp)."""
    old = '#include <cstring> // dmc-android-passdump\n'
    return replace_once(text, old, old + '#include <vk_mem_alloc.h> // dmc-android-passdump2\n',
                        'rasterizer vma include')

PASSDUMP3_MARK = 'dmc-android-passdump3'


def patch_rasterizer_passdump3(text):
    """vk_rasterizer.cpp pass dump: also the passes whose target the next pass keeps drawing into
    (most of DmC's scene passes: they were skipped, 12 of 66 written). The layout is restored
    after the copy with read and write access, so the next pass can keep rendering into it."""
    old = ('            if (dump_recording && dump_prev && !in_use(dump_prev)) {\n')
    new = ('            (void)in_use; // dmc-android-passdump3: the layout is restored after the copy\n'
           '            if (dump_recording && dump_prev) {\n')
    text = replace_once(text, old, new, 'pass dump in use')
    old = ('        runtime.Transit(&image, old_layout, vk::PipelineStageFlagBits2::eAllCommands,\n'
           '                        vk::AccessFlagBits2::eShaderRead | vk::AccessFlagBits2::eColorAttachmentRead);\n')
    new = ('        runtime.Transit(&image, old_layout, vk::PipelineStageFlagBits2::eAllCommands,\n'
           '                        vk::AccessFlagBits2::eMemoryRead | vk::AccessFlagBits2::eMemoryWrite); // dmc-android-passdump3\n')
    return replace_once(text, old, new, 'pass dump restore access')

PASSDUMP4_MARK = 'dmc-android-passdump4'


def patch_rasterizer_passdump4(text):
    """vk_rasterizer.cpp pass dump: GOW3_PASS_DUMP_FROM (first pass number written, default 0) and
    GOW3_PASS_DUMP_MAX (passes written, default 40). Each pass holds a full-size staging copy
    until the GPU is past it: 650 passes of 1280x720 RGBA16F took the tablet's memory (the game
    froze after 6 pictures; the PC managed)."""
    old = ('            if (dump_recording && dump_prev) {\n')
    new = ('            // dmc-android-passdump4: a window of passes (memory).\n'
           '            static const int dump_from = [] {\n'
           '                const char* v = std::getenv("GOW3_PASS_DUMP_FROM");\n'
           '                return v ? std::atoi(v) : 0;\n'
           '            }();\n'
           '            static const int dump_max = [] {\n'
           '                const char* v = std::getenv("GOW3_PASS_DUMP_MAX");\n'
           '                return v ? std::atoi(v) : 40;\n'
           '            }();\n'
           '            if (dump_recording && dump_prev && dump_index >= dump_from &&\n'
           '                dump_index < dump_from + dump_max) {\n')
    return replace_once(text, old, new, 'pass dump window')

PASSDUMP5_MARK = 'dmc-android-passdump5'


def patch_rasterizer_passdump5(text):
    """vk_rasterizer.cpp pass dump: GOW3_PASS_DUMP_PS=<hex>,<hex>,... writes only the passes whose
    first draw uses one of these pixel shaders (the numbering shifts with every pass written: each
    one ends the render pass for its copy, so a FROM window lands elsewhere on another run)."""
    old = ('            if (dump_recording && dump_prev && dump_index >= dump_from &&\n'
           '                dump_index < dump_from + dump_max) {\n')
    new = ('            // dmc-android-passdump5: only passes with these pixel shaders.\n'
           '            static const std::vector<u64> dump_ps_list = [] {\n'
           '                std::vector<u64> list;\n'
           '                const char* v = std::getenv("GOW3_PASS_DUMP_PS");\n'
           '                for (std::string rest = v ? v : ""; !rest.empty();) {\n'
           '                    const size_t comma = rest.find(\',\');\n'
           '                    const std::string item = rest.substr(0, comma);\n'
           '                    rest = comma == std::string::npos ? std::string{} : rest.substr(comma + 1);\n'
           '                    if (!item.empty()) list.push_back(std::strtoull(item.c_str(), nullptr, 16));\n'
           '                }\n'
           '                return list;\n'
           '            }();\n'
           '            const bool dump_ps_ok = dump_ps_list.empty() ||\n'
           '                std::find(dump_ps_list.begin(), dump_ps_list.end(), dump_ps) != dump_ps_list.end();\n'
           '            if (dump_recording && dump_prev && dump_ps_ok && dump_index >= dump_from &&\n'
           '                dump_index < dump_from + dump_max) {\n')
    return replace_once(text, old, new, 'pass dump pixel shader filter')

SHADOWS5_MARK = 'dmc-android-shadows5'


def patch_run_bionic_shadows5(text):
    """run-bionic.sh: shadows off also leaves out UE3's shadow projection (the box drawn over the
    scene that darkens what the shadow map says is in shadow; pixel shader 2cd721c4c8cdd80a in
    DmC's first level). Without it the box stayed: hard-edged dark areas on Turnip (the
    "building shadows"). A GOW3_SKIP_SHADERS from dmc.env wins."""
    old = ('    if [ "$dmc_shadows" = 0 ]; then\n'
           '        export GOW3_DMC_NO_SHADOWS=${GOW3_DMC_NO_SHADOWS:-1}\n'
           '    fi\n')
    new = ('    if [ "$dmc_shadows" = 0 ]; then\n'
           '        export GOW3_DMC_NO_SHADOWS=${GOW3_DMC_NO_SHADOWS:-1}\n'
           '        # dmc-android-shadows5: the shadow projection pass too.\n'
           '        export GOW3_SKIP_SHADERS=${GOW3_SKIP_SHADERS:-2cd721c4c8cdd80a}\n'
           '    fi\n'
           '    echo "DmC: GOW3_SKIP_SHADERS=${GOW3_SKIP_SHADERS:-none}"\n')
    return replace_once(text, old, new, 'run-bionic shadows5')


MENUDIAG_MARK = 'dmc-android-menudiag'


def patch_rasterizer_menudiag(text):
    """vk_rasterizer.cpp, frame capture only (GOW3_CAPTURE_TRIGGER): for every draw of at most 64
    indices the viewport and the four scissors, and for the UI draws (Scaleform vertex shaders
    fdf35da0........) the first 64 bytes of each vertex stream. For DmC's title-screen background:
    at 720p/540p (eboot resolution patch) only the top-left quarter of the Bink video shows,
    with the same shader constants as at 1080p."""
    old = ('            FrameCapture::Note(note);\n'
           '        }\n'
           '    }\n'
           '    DebugState.IncDrawCall();\n')
    new = ('            FrameCapture::Note(note);\n'
           '        }\n'
           '        // dmc-android-menudiag: viewport and scissors of small draws.\n'
           '        if (num_indices <= 64) {\n'
           '            const auto& vp = regs.viewports[0];\n'
           '            const auto& ss = regs.screen_scissor;\n'
           '            const auto& ws = regs.window_scissor;\n'
           '            const auto& gs = regs.generic_scissor;\n'
           '            const auto& v0 = regs.viewport_scissors[0];\n'
           '            char note[320];\n'
           '            std::snprintf(note, sizeof(note),\n'
           '                          "\\n  draw vs %08x ps %08x idx %u: vp scale %g %g off %g %g; screen %d,%d-%d,%d "\n'
           '                          "window %u,%u-%u,%u generic %u,%u-%u,%u vp0 %u,%u-%u,%u",\n'
           '                          u32(vs_info.pgm_hash), u32(ps ? ps->pgm_hash : 0), num_indices,\n'
           '                          vp.xscale, vp.yscale, vp.xoffset, vp.yoffset,\n'
           '                          int(ss.top_left_x), int(ss.top_left_y), int(ss.bottom_right_x),\n'
           '                          int(ss.bottom_right_y), u32(ws.top_left_x), u32(ws.top_left_y),\n'
           '                          u32(ws.bottom_right_x), u32(ws.bottom_right_y), u32(gs.top_left_x),\n'
           '                          u32(gs.top_left_y), u32(gs.bottom_right_x), u32(gs.bottom_right_y),\n'
           '                          u32(v0.top_left_x), u32(v0.top_left_y), u32(v0.bottom_right_x),\n'
           '                          u32(v0.bottom_right_y));\n'
           '            FrameCapture::Note(note);\n'
           '        }\n'
           '    }\n'
           '    DebugState.IncDrawCall();\n')
    text = replace_once(text, old, new, 'capture viewport and scissors')
    old = ('    // Object motion research: vertex streams of G-buffer draws.\n'
           '    if (FrameCapture::Active() && gbuffer_draw) {\n')
    new = ('    // dmc-android-menudiag: vertex streams of the UI draws (Scaleform), first 64 bytes.\n'
           '    if (FrameCapture::Active() && !gbuffer_draw &&\n'
           '        (pipeline->GetStage(Shader::SwStage::Vertex).pgm_hash >> 32) == 0xfdf35da0ull) {\n'
           '        for (const auto& vb : guest_buffers) {\n'
           '            char note[512];\n'
           '            int n = std::snprintf(note, sizeof(note), "\\n  ui vb at %#llx size %u stride %u:",\n'
           '                                  (unsigned long long)vb.base_address, u32(vb.GetSize()),\n'
           '                                  u32(vb.GetStride()));\n'
           '            if (vb.base_address && memory->IsValidGpuMapping(vb.base_address, 0)) {\n'
           '                const u64 bytes = std::min<u64>(64, memory->ClampRangeSize(vb.base_address,\n'
           '                                                                        std::max<u64>(vb.GetSize(), 64)));\n'
           '                const auto* p = reinterpret_cast<const u8*>(vb.base_address);\n'
           '                for (u64 i = 0; i < bytes && n > 0 && n < int(sizeof(note)) - 4; ++i) {\n'
           '                    n += std::snprintf(note + n, sizeof(note) - n, "%s%02x", (i % 4) ? "" : " ", p[i]);\n'
           '                }\n'
           '            }\n'
           '            FrameCapture::Note(note);\n'
           '        }\n'
           '    }\n'
           + old)
    return replace_once(text, old, new, 'capture UI vertex streams')


MENUBG_MARK = 'dmc-android-menubg'


def patch_rasterizer_menubg(text):
    """vk_rasterizer.cpp UpdateViewportScissorState: GOW3_DMC_SCREEN_SCISSOR=1 widens the screen
    scissor to viewport scissor 0 when the screen scissor starts at 0,0 and is smaller. With the
    eboot resolution patch DmC sets PA_SC_SCREEN_SCISSOR to the patched size (1280x720/960x540)
    for every pass, also for the Bink pass that converts the title-screen video into its own
    1920x1080 target: only the top-left 2/3 (720p) or 1/2 (540p) of the video was written, and the
    menu background showed only that part (frame capture: screen 0,0-1280,720, vp0 0,0-1920,1080).
    Draws into the render-size targets have vp0 <= the screen scissor and stay as they were."""
    old = ('    const bool enable_offset = !regs.window_scissor.window_offset_disable;\n'
           '\n'
           '    AmdGpu::Scissor scsr{};\n')
    new = ('    const bool enable_offset = !regs.window_scissor.window_offset_disable;\n'
           '\n'
           '    // dmc-android-menubg: screen scissor of the resolution patch widened to viewport scissor 0.\n'
           '    static const bool dmc_screen_scissor = [] {\n'
           '        const char* v = std::getenv("GOW3_DMC_SCREEN_SCISSOR");\n'
           '        const bool on = v && v[0] == \'1\';\n'
           '        if (on) std::printf("DmC: screen scissor follows viewport scissor 0 (GOW3_DMC_SCREEN_SCISSOR=1)\\n");\n'
           '        return on;\n'
           '    }();\n'
           '    s16 screen_br_x = regs.screen_scissor.bottom_right_x;\n'
           '    s16 screen_br_y = regs.screen_scissor.bottom_right_y;\n'
           '    if (dmc_screen_scissor && regs.screen_scissor.top_left_x == 0 && regs.screen_scissor.top_left_y == 0) {\n'
           '        const auto& vs0 = regs.viewport_scissors[0];\n'
           '        screen_br_x = std::max<s16>(screen_br_x, s16(vs0.bottom_right_x));\n'
           '        screen_br_y = std::max<s16>(screen_br_y, s16(vs0.bottom_right_y));\n'
           '    }\n'
           '\n'
           '    AmdGpu::Scissor scsr{};\n')
    text = replace_once(text, old, new, 'screen scissor widen')
    text = replace_once(text, '        regs.screen_scissor.bottom_right_x, regs.window_scissor.bottom_right_x,\n',
                        '        screen_br_x, regs.window_scissor.bottom_right_x,\n', 'screen scissor br x')
    return replace_once(text, '        regs.screen_scissor.bottom_right_y, regs.window_scissor.bottom_right_y,\n',
                        '        screen_br_y, regs.window_scissor.bottom_right_y,\n', 'screen scissor br y')


def patch_run_bionic_menubg(text):
    old = '    echo "DmC: render_resolution $(setting render_resolution) (eboot resolution patch), surface $GOW3_WINDOW_SIZE" ;;\n'
    new = ('    # dmc-android-menubg: the resolution patch\'s screen scissor cut the title-screen video.\n'
           '    export GOW3_DMC_SCREEN_SCISSOR=${GOW3_DMC_SCREEN_SCISSOR:-1}\n'
           '    echo "DmC: render_resolution $(setting render_resolution) (eboot resolution patch), surface $GOW3_WINDOW_SIZE, screen scissor fix $GOW3_DMC_SCREEN_SCISSOR" ;;\n')
    return replace_once(text, old, new, 'run-bionic menubg')


HOME3_MARK = 'dmc-android-home3'

HOME3_BODY = '''    // dmc-android-ui dmc-android-ui2 dmc-android-fg: their Home lines were replaced by dmc-android-home3.
    // dmc-android-home3: simple Home: title, three quick chips (resolution, shadows, driver) and
    // PLAY, placed by percent of the content area (layout B; phone portrait and tablet landscape).
    // The driver panel, FPS limit, saves placeholder and frame generation card left Home; the
    // driver list and FPS limit stay in Settings.
    val home3Res = com.gow3.android.data.model.LaunchParams.forCatalog(homeCatalog)
        .firstOrNull { it.key == "render_resolution" }
    val home3ResOptions = home3Res?.options.orEmpty()
    val home3ResValue = iniValues["render_resolution"] ?: home3Res?.defaultValue ?: "native"
    val home3ResLabel = home3ResOptions.firstOrNull { it.value == home3ResValue }?.let { stringResource(it.labelRes) }
        ?: home3ResValue
    val home3ShadowsOn = (iniValues["dmc_shadows"] ?: "1") != "0"
    val home3DriverId = DriverManager.selectedId(iniValues)
    val home3Drivers = listOf<DriverEntry?>(null) + driverEntries.filter { it.valid }
    val home3DriverName = home3DriverId?.let { id -> driverEntries.firstOrNull { it.id == id }?.name } ?: systemDriverName
    val home3Status = when (val state = identity) {
        is GameIdentityState.Ready -> "${state.catalog.titleId} · VER ${state.catalog.appVersion}"
        is GameIdentityState.Failed -> stringResource(GameIdentity.problemMessageRes(state.problem))
        GameIdentityState.Loading -> stringResource(R.string.mods_loading)
    }
    val home3Layout = if (wide) Home3Layout.TABLET else Home3Layout.PHONE
    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val areaW = maxWidth
        val areaH = maxHeight
        Column(
            modifier = Modifier
                .offset(x = areaW * (home3Layout.titleX / 100f), y = areaH * (home3Layout.titleY / 100f))
                .widthIn(max = areaW * 0.9f),
        ) {
            Text(stringResource(R.string.title_god_of_war_iii), color = LauncherColors.textPrimary,
                fontSize = home3Layout.titleSize.sp, lineHeight = home3Layout.titleSize.sp,
                fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
            Text(stringResource(R.string.title_remastered), color = LauncherColors.textMuted,
                fontSize = (home3Layout.titleSize * 0.3f).sp, fontWeight = FontWeight.Medium,
                letterSpacing = 2.sp, modifier = Modifier.padding(top = 6.dp))
            Text(home3Status, color = LauncherColors.textMuted, fontSize = (home3Layout.titleSize * 0.2f).sp,
                lineHeight = (home3Layout.titleSize * 0.28f).sp,
                modifier = Modifier.padding(top = 8.dp).let {
                    if (identity is GameIdentityState.Failed) it.clickable(onClick = onOpenStorageCategory) else it
                })
        }
        Home3Chips(
            modifier = Modifier
                .offset(x = areaW * (home3Layout.chipsX / 100f), y = areaH * (home3Layout.chipsY / 100f))
                .widthIn(max = areaW * 0.92f),
            size = home3Layout.chipSize,
            chips = listOf(
                Triple(stringResource(R.string.param_resolution), home3ResLabel) {
                    if (home3ResOptions.isNotEmpty()) {
                        val i = home3ResOptions.indexOfFirst { it.value == home3ResValue }
                        saveUpdates(mapOf("render_resolution" to home3ResOptions[(i + 1).mod(home3ResOptions.size)].value))
                    }
                },
                Triple(stringResource(R.string.param_dmc_shadows), if (home3ShadowsOn) "ON" else "OFF") {
                    saveUpdates(mapOf("dmc_shadows" to if (home3ShadowsOn) "0" else "1"))
                },
                Triple("Driver", home3DriverName) {
                    val i = home3Drivers.indexOfFirst { it?.id == home3DriverId }
                    val next = home3Drivers[(i + 1).mod(home3Drivers.size)]
                    selectDriver(next?.id, next?.name ?: systemDriverName)
                },
            ),
        )
        Home3PlayButton(
            modifier = Modifier
                .offset(x = areaW * (home3Layout.playX / 100f), y = areaH * (home3Layout.playY / 100f))
                .width(minOf(home3Layout.playW.dp, areaW * 0.96f))
                .height(home3Layout.playH.dp),
            heightDp = home3Layout.playH,
            onClick = ::launch,
        )
    }
}

/** dmc-android-home3: positions in percent of the content area, sizes in dp (layout editor, layout B). */
private enum class Home3Layout(
    val titleX: Float, val titleY: Float, val titleSize: Float,
    val chipsX: Float, val chipsY: Float, val chipSize: Float,
    val playX: Float, val playY: Float, val playW: Int, val playH: Int,
) {
    PHONE(8f, 16f, 56f, 8f, 44f, 13f, 8f, 70f, 346, 88),
    TABLET(8f, 22f, 64f, 8f, 56f, 15f, 8f, 68f, 360, 96),
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Home3Chips(modifier: Modifier, size: Float, chips: List<Triple<String, String, () -> Unit>>) {
    FlowRow(
        modifier = modifier,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        for ((label, value, onClick) in chips) {
            Row(
                modifier = Modifier
                    .clip(RoundedCornerShape(50))
                    .background(LauncherColors.navSurface)
                    .border(BorderStroke(1.dp, LauncherColors.gold.copy(alpha = 0.45f)), RoundedCornerShape(50))
                    .clickable(onClick = onClick)
                    .padding(horizontal = (size * 0.9f).dp, vertical = (size * 0.55f).dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy((size * 0.4f).dp),
            ) {
                Text(label, color = LauncherColors.textMuted, fontSize = size.sp, fontWeight = FontWeight.Medium, maxLines = 1)
                Text(value, color = LauncherColors.textPrimary, fontSize = size.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
            }
        }
    }
}

@Composable
private fun Home3PlayButton(modifier: Modifier, heightDp: Int, onClick: () -> Unit) {
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(12.dp))
            .background(Brush.linearGradient(listOf(Color(0xFFA8141A), Color(0xFF7A0C10), Color(0xFFA8141A))))
            .border(BorderStroke(1.dp, LauncherColors.gold), RoundedCornerShape(12.dp))
            .clickable(onClick = onClick),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Text(stringResource(R.string.launch_button), color = LauncherColors.textPrimary,
            fontSize = (heightDp * 0.34f).sp, lineHeight = (heightDp * 0.38f).sp,
            fontWeight = FontWeight.Black, letterSpacing = 1.3.sp)
        Text(stringResource(R.string.start_game_button), color = LauncherColors.textPrimary,
            fontSize = (heightDp * 0.11f).sp, fontWeight = FontWeight.Medium, letterSpacing = 1.5.sp)
    }
}
'''

HOME3_IMPORTS = ('import androidx.compose.foundation.layout.BoxWithConstraints // dmc-android-home3\n'
                 'import androidx.compose.foundation.layout.ExperimentalLayoutApi\n'
                 'import androidx.compose.foundation.layout.FlowRow\n'
                 'import androidx.compose.foundation.layout.offset\n'
                 'import androidx.compose.foundation.layout.width\n'
                 'import androidx.compose.foundation.layout.widthIn\n')


def patch_home3(text):
    """HomeScreen.kt: the simple Home (dmc-android-home3), replacing the two layouts (narrow column,
    wide two columns) of the four-zone Home. The old zone composables stay in the file, unused."""
    import re
    start = text.find('    // —— 四区内容')
    end = text.find('\n}\n\n/**\n * FRAME GENERATION')
    if start < 0 or end < 0 or end < start:
        sys.exit('ERROR: HomeScreen.kt: Home layout block not found (home3).')
    text = text[:start] + HOME3_BODY + text[end + len('\n}\n'):]
    return replace_once(text, 'import androidx.compose.foundation.layout.size\n',
                        'import androidx.compose.foundation.layout.size\n' + HOME3_IMPORTS, 'home3 imports')


MEMSTATS_MARK = 'dmc-android-memstats'

MEMSTATS_BUFFER_GLOBALS = '''
// dmc-android-memstats: device memory the buffer cache made resident for guest memory (sparse
// arena blocks; never released), in total and per 256 MiB of guest address space. Printed with
// the image totals by TextureCache (GOW3_MEM_STATS=1).
std::atomic<u64> dmc_resident_bytes{0};
std::atomic<u64> dmc_resident_allocs{0};
std::mutex dmc_resident_mutex;
std::map<u64, u64> dmc_resident_regions;
u64 dmc_block_size = 0;
u64 dmc_bda_table_bytes = 0;
'''


def patch_buffer_cache_memstats(text):
    """buffer_cache.cpp: count the device memory EnsureResident allocates (GOW3_MEM_STATS=1)."""
    text = replace_once(text, '#include <vk_mem_alloc.h>\n',
                        '#include <vk_mem_alloc.h>\n#include <atomic> // dmc-android-memstats\n'
                        '#include <map>\n#include <mutex>\n', 'buffer cache includes')
    text = replace_once(text, 'static constexpr size_t GDS_BUFFER_SIZE = 64_KB;\n',
                        MEMSTATS_BUFFER_GLOBALS + '\nstatic constexpr size_t GDS_BUFFER_SIZE = 64_KB;\n',
                        'buffer cache globals')
    text = replace_once(text, '''    bda_pagetable_buffer = std::make_unique<Buffer>(
        instance, 0, bda_pagetable_size, MemoryType::DeviceLocal, "BDA Page Table Buffer");
''', '''    bda_pagetable_buffer = std::make_unique<Buffer>(
        instance, 0, bda_pagetable_size, MemoryType::DeviceLocal, "BDA Page Table Buffer");
    dmc_block_size = block_size; // dmc-android-memstats
    dmc_bda_table_bytes = bda_pagetable_size;
''', 'buffer cache sizes')
    return replace_once(text, '''    const auto device_memory = Vulkan::Check(instance.GetDevice().allocateMemory(alloc_info));
''', '''    const auto device_memory = Vulkan::Check(instance.GetDevice().allocateMemory(alloc_info));
    // dmc-android-memstats: resident guest memory, by 256 MiB region.
    dmc_resident_bytes.fetch_add(alloc_info.allocationSize, std::memory_order_relaxed);
    dmc_resident_allocs.fetch_add(1, std::memory_order_relaxed);
    {
        std::scoped_lock lock{dmc_resident_mutex};
        for (const auto& range : bind_ranges) {
            dmc_resident_regions[(range.start << block_shift) >> 28] += (range.end - range.start) << block_shift;
        }
    }
''', 'EnsureResident count')


MEMSTATS_TEXTURE_HELPER = '''
// dmc-android-memstats: GOW3_MEM_STATS=1 prints every 5 s where the GPU memory goes: guest memory
// the buffer cache made resident (by 256 MiB region of guest addresses), the registered images
// (guest sizes), the fixed buffer-cache tables and the driver's own usage figure.
extern std::atomic<u64> dmc_resident_bytes;
extern std::atomic<u64> dmc_resident_allocs;
extern std::mutex dmc_resident_mutex;
extern std::map<u64, u64> dmc_resident_regions;
extern u64 dmc_block_size;
extern u64 dmc_bda_table_bytes;
static std::atomic<u64> dmc_image_bytes{0};
static std::atomic<s64> dmc_image_count{0};

static void DmcPrintMemStats(const Vulkan::Instance& instance) {
    static const bool enabled = [] {
        const char* v = std::getenv("GOW3_MEM_STATS");
        return v && v[0] == '1';
    }();
    if (!enabled) {
        return;
    }
    static auto last = std::chrono::steady_clock::now();
    const auto now = std::chrono::steady_clock::now();
    if (now - last < std::chrono::seconds(5)) {
        return;
    }
    last = now;
    const double mb = 1024.0 * 1024.0;
    const u64 usage = instance.CanReportMemoryUsage() ? instance.GetDeviceMemoryUsage() : 0;
    std::printf("Mem stats: buffers resident %.0f MB (%llu allocations, block %llu KB, BDA table %.0f MB), "
                "images %.0f MB (%lld), driver usage %.0f MB\\n",
                dmc_resident_bytes.load() / mb, (unsigned long long)dmc_resident_allocs.load(),
                (unsigned long long)(dmc_block_size >> 10), dmc_bda_table_bytes / mb,
                dmc_image_bytes.load() / mb, (long long)dmc_image_count.load(), usage / mb);
    std::vector<std::pair<u64, u64>> regions;
    {
        std::scoped_lock lock{dmc_resident_mutex};
        regions.assign(dmc_resident_regions.begin(), dmc_resident_regions.end());
    }
    std::sort(regions.begin(), regions.end(), [](const auto& a, const auto& b) { return a.second > b.second; });
    std::string line = "Mem stats: resident by region:";
    char item[64];
    for (size_t i = 0; i < regions.size() && i < 12; ++i) {
        std::snprintf(item, sizeof(item), " %#llx %.0f MB", (unsigned long long)(regions[i].first << 28),
                      regions[i].second / mb);
        line += item;
    }
    std::printf("%s\\n", line.c_str());
}
'''


def patch_texture_cache_memstats(text):
    """texture_cache.cpp: image totals and the periodic GOW3_MEM_STATS line."""
    text = replace_once(text, '#include <xxhash.h>\n',
                        '#include <xxhash.h>\n#include <algorithm> // dmc-android-memstats\n#include <atomic>\n'
                        '#include <chrono>\n#include <cstdio>\n#include <cstdlib>\n#include <map>\n#include <mutex>\n'
                        '#include <string>\n#include <utility>\n#include <vector>\n', 'texture cache includes')
    text = replace_once(text, 'namespace VideoCore {\n', 'namespace VideoCore {\n' + MEMSTATS_TEXTURE_HELPER,
                        'texture cache helper')
    text = replace_once(text, '''    image.flags |= ImageFlagBits::Registered;
    ++registry_generation;
    total_used_memory += Common::AlignUp(image.info.guest_size, 1024);
''', '''    image.flags |= ImageFlagBits::Registered;
    ++registry_generation;
    total_used_memory += Common::AlignUp(image.info.guest_size, 1024);
    dmc_image_bytes.fetch_add(image.info.guest_size, std::memory_order_relaxed); // dmc-android-memstats
    dmc_image_count.fetch_add(1, std::memory_order_relaxed);
''', 'RegisterImage count')
    text = replace_once(text, '''    lru_cache.Free(image.lru_id);
    total_used_memory -= Common::AlignUp(image.info.guest_size, 1024);
''', '''    lru_cache.Free(image.lru_id);
    total_used_memory -= Common::AlignUp(image.info.guest_size, 1024);
    dmc_image_bytes.fetch_sub(image.info.guest_size, std::memory_order_relaxed); // dmc-android-memstats
    dmc_image_count.fetch_sub(1, std::memory_order_relaxed);
''', 'UnregisterImage count')
    return replace_once(text, '''void TextureCache::GarbageCollectImages() {
    Gow3Stats::Timer gc_timer{Gow3Stats::t_gc};
''', '''void TextureCache::GarbageCollectImages() {
    Gow3Stats::Timer gc_timer{Gow3Stats::t_gc};
    DmcPrintMemStats(instance); // dmc-android-memstats
''', 'GarbageCollectImages stats')


BLOCKSIZE_MARK = 'dmc-android-blocksize'


def patch_buffer_cache_blocksize(text):
    """buffer_cache.cpp: GOW3_BUFFER_BLOCK_KB=N (a power of two, at least 16) sets the sparse block
    size of the buffer arenas. The BDA page table is one 8-byte entry per block over the whole 40-bit
    guest GPU address space: 512 MB of device memory at shadPS4's 16 KB blocks, 128 MB at 64 KB
    (measured on PES 2017: table 512 MB, all resident guest buffers together 169 MB). Bigger blocks
    make a little more guest memory resident around each buffer. The shaders take the block shift
    from the buffer cache (Profile::sparse_page_shift), so they follow."""
    old = '    block_size = Common::AlignUp(std::max<u64>(reqs.alignment, MIN_BLOCK_SIZE), reqs.alignment);\n'
    new = ('    // dmc-android-blocksize: GOW3_BUFFER_BLOCK_KB (default shadPS4\'s 16 KB).\n'
           '    u64 min_block = MIN_BLOCK_SIZE;\n'
           '    if (const char* env = std::getenv("GOW3_BUFFER_BLOCK_KB")) {\n'
           '        const u64 kb = std::strtoull(env, nullptr, 10);\n'
           '        if (kb >= 16 && kb <= 1024 && std::popcount(kb) == 1) {\n'
           '            min_block = kb << 10;\n'
           '        }\n'
           '    }\n'
           '    block_size = Common::AlignUp(std::max<u64>(reqs.alignment, min_block), reqs.alignment);\n'
           '    std::printf("GPU: buffer arena blocks of %llu KB (BDA page table %llu MB)\\n",\n'
           '                (unsigned long long)(block_size >> 10),\n'
           '                (unsigned long long)(((u64{1} << ADDRESS_SPACE_BITS) / block_size * 8) >> 20));\n')
    text = replace_once(text, old, new, 'buffer block size')
    return replace_once(text, '#include <atomic> // dmc-android-memstats\n',
                        '#include <atomic> // dmc-android-memstats\n#include <bit> // dmc-android-blocksize\n'
                        '#include <cstdio>\n#include <cstdlib>\n', 'blocksize includes')


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    root, link_json, nid_db = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    for p in (root / 'src' / 'runtime.c', link_json, nid_db):
        if not p.is_file():
            sys.exit(f'ERROR: {p} not found.')
    dmc_c = root / 'src' / 'runtime_dmc.c'
    if dmc_c.is_file() and dmc_c.read_text(encoding='utf-8') == RUNTIME_DMC_C:
        print('src/runtime_dmc.c: up to date')
    else:
        dmc_c.write_text(RUNTIME_DMC_C, encoding='utf-8')
        print('src/runtime_dmc.c: written')
    files_c = root / 'src' / 'runtime_dmc_files.c'
    if files_c.is_file() and files_c.read_text(encoding='utf-8') == RUNTIME_DMC_FILES_C:
        print('src/runtime_dmc_files.c: up to date')
    else:
        files_c.write_text(RUNTIME_DMC_FILES_C, encoding='utf-8')
        print('src/runtime_dmc_files.c: written')
    xml = root / 'patches' / 'God_of_War_III_Remastered_CUSA01022.xml'
    if not xml.is_file() or xml.read_text(encoding='utf-8') != DMC_PATCH_XML:
        xml.write_text(DMC_PATCH_XML, encoding='utf-8')
        print('patches/God_of_War_III_Remastered_CUSA01022.xml: written')
    jobs = [('src/runtime.h', patch_header),
            ('src/runtime.c', patch_runtime),
            ('src/runtime_thread.c', patch_thread),
            ('src/import_names.inc', lambda t: patch_import_names(t, link_json, nid_db)),
            ('gpu/shadps4/video_core/amdgpu/liverpool.cpp', patch_liverpool),
            ('gpu/shadps4/video_core/amdgpu/regs_shader.h', patch_regs_shader),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_presenter.h', patch_presenter),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_presenter.cpp', patch_presenter_cpp),
            ('gpu/shadps4/shader_recompiler/ir/passes/flatten_extended_userdata_pass.cpp', patch_srt_pass),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_instance.cpp', patch_vk_instance),
            ('android-launcher/app/src/main/java/com/gow3/android/data/PatchCatalog.kt', patch_catalog),
            ('android-launcher/app/src/main/java/com/gow3/android/data/session/GameFolderManager.kt', patch_folder_manager),
            ('android-launcher/app/src/main/java/com/gow3/android/game/GameActivity.java', patch_game_activity),
            ('android-launcher/app/src/main/java/com/gow3/android/data/Gow3Prepare.kt', patch_prepare_kt),
            ('tools/android/device/run-bionic.sh', patch_run_bionic),
            ('tools/android/device/run-bionic.sh', patch_run_bionic_mask, 'dmc-android-mask2'),
            ('tools/android/device/run-bionic.sh', patch_run_bionic_mask3, 'dmc-android-mask3'),
            ('tools/android/device/run-bionic.sh', patch_run_bionic_nativeui, 'dmc-android-nativeui'),
            ('tools/android/device/run-bionic.sh', patch_run_bionic_reso, RESO_MARK),
            ('tools/android/device/run-bionic.sh', patch_run_bionic_reso3, RESO3_MARK),
            ('src/runtime_file.c', patch_file_reso, RESO_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_gpu_profiler.cpp', patch_gpu_profiler, GPUPROF_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_scheduler.h', patch_scheduler_h_area, RENDERAREA_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_scheduler.cpp', patch_scheduler_cpp_area, RENDERAREA_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_scheduler.cpp', patch_scheduler_cpp_area2, RENDERAREA2_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_area, RENDERAREA_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/game/PadBridge.java', patch_padbridge_sony, 'dmc-android-sony'),
            ('tools/android/device/run-bionic.sh', patch_run_bionic_padlog, 'dmc-android-padlog'),
            ('tools/android/device/run-bionic.sh', patch_run_bionic_envfile, 'dmc-android-envfile'),
            ('gpu/shim/gow3_toggles.h', patch_toggles_waitstats, WAITSTATS_MARK),
            ('gpu/shadps4/video_core/amdgpu/liverpool.cpp', patch_liverpool_waitstats, WAITSTATS_MARK),
            ('gpu/shadps4/core/libraries/videoout/driver.cpp', patch_driver_waitstats, WAITSTATS_MARK),
            ('gpu/shim/gow3_toggles.h', patch_toggles_waitstats2, WAITSTATS2_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_presenter.cpp', patch_presenter_waitstats2, WAITSTATS2_MARK),
            ('gpu/shadps4/core/libraries/videoout/driver.cpp', patch_driver_waitstats2, WAITSTATS2_MARK),
            ('gpu/shim/gow3_toggles.h', patch_toggles_waitstats3, WAITSTATS3_MARK),
            ('gpu/shadps4/video_core/amdgpu/liverpool.cpp', patch_liverpool_waitstats3, WAITSTATS3_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_scheduler.cpp', patch_scheduler_waitstats3, WAITSTATS3_MARK),
            ('gpu/shadps4/core/libraries/videoout/driver.cpp', patch_driver_waitstats3, WAITSTATS3_MARK),
            ('gpu/shim/gow3_toggles.h', patch_toggles_waitstats4, WAITSTATS4_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_scheduler.cpp', patch_scheduler_waitstats4, WAITSTATS4_MARK),
            ('gpu/shadps4/core/libraries/videoout/driver.cpp', patch_driver_waitstats4, WAITSTATS4_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_runtime.cpp', patch_runtime_depthcopy, DEPTHCOPY_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_depthrange, DEPTHRANGE_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_noshadows, SHADOWS3_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_skipshaders, SKIPSHADERS_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_noshadows4, SHADOWS4_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_filterlog, FILTERLOG_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_passdump, PASSDUMP_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_passdump2, PASSDUMP2_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_passdump3, PASSDUMP3_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_passdump4, PASSDUMP4_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_passdump5, PASSDUMP5_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/game/GameActivity.java', patch_game_restart, 'dmc-android-restart'),
            ('android-launcher/app/src/main/java/com/gow3/android/game/TouchControllerOverlay.java', patch_touch),
            ('android-launcher/app/src/main/res/values/strings.xml', patch_strings_en, TEXT_MARK),
            ('android-launcher/app/src/main/res/values-zh-rCN/strings.xml', patch_strings_zh, TEXT_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/game/GameActivity.java', patch_game_activity_text, TEXT_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/game/RuntimeInstaller.java',
             patch_literal('status.accept("Installing God of War III runtime…");', 'status.accept("Installing DmC runtime…");'), TEXT_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/game/SettingsDialog.java',
             patch_literal('restartNote.setText("For God of War III 1.09 offline play. They switch at once, while you play.");',
                           'restartNote.setText("For DmC offline play. They switch at once, while you play.");'), TEXT_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/game/AudioBridge.java', patch_audio_thread, TEXT_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/data/session/SaveManager.kt',
             patch_literal('private const val DEFAULT_EXPORT_NAME = "GodOfWar3-Saves"', 'private const val DEFAULT_EXPORT_NAME = "DmC-Saves"'), TEXT_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/data/session/LogManager.kt',
             patch_literal('private const val DEFAULT_EXPORT_NAME = "GodOfWar3-Logs"', 'private const val DEFAULT_EXPORT_NAME = "DmC-Logs"'), TEXT_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/ui/LauncherScreen.kt', patch_tabs, UI_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/feature/home/HomeScreen.kt', patch_home, UI_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/feature/about/AboutScreen.kt', patch_about, UI_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/data/model/ProjectRepo.kt', patch_repo, UI_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/ui/components/LauncherComponents.kt', patch_colors, UI_MARK),
            ('android-launcher/app/src/main/res/values/strings.xml', patch_about_credit_en, UI_MARK),
            ('android-launcher/app/src/main/res/values-zh-rCN/strings.xml', patch_about_credit_zh, UI_MARK),
            ('android-launcher/app/src/main/res/values/strings.xml', patch_titles(False), UI2_MARK),
            ('android-launcher/app/src/main/res/values-zh-rCN/strings.xml', patch_titles(True), UI2_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/feature/home/HomeScreen.kt', patch_home2, UI2_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/feature/home/HomeScreen.kt', patch_home_framegen, FG_MARK),
            ('android-launcher/app/src/main/res/values/strings.xml', patch_app_name_value, NAME_MARK),
            ('android-launcher/app/src/main/res/values-zh-rCN/strings.xml', patch_app_name_value, NAME_MARK),
            ('android-launcher/app/src/debug/res/values/strings.xml', patch_app_name_value, NAME_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/data/Gow3Data.java', patch_gow3data, INI_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/game/GameActivity.java', patch_activity_ini, INI_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/data/session/LogManager.kt', patch_logmanager_ini, INI_MARK),
            ('android-launcher/app/src/main/res/values/strings.xml', patch_strings_ini, INI_MARK),
            ('android-launcher/app/src/main/res/values-zh-rCN/strings.xml', patch_strings_ini, INI_MARK),
            ('android-launcher/app/build.gradle.kts', patch_gradle),
            ('tools/android/runtime/runtime-manifest.bionic.json', patch_manifest),
            ('android-launcher/app/src/main/res/values/strings.xml', patch_app_name('God of War III')),
            ('android-launcher/app/src/debug/res/values/strings.xml', patch_app_name('God of War III Debug')),
            ('android-launcher/app/src/main/java/com/gow3/android/data/model/LaunchParams.kt', patch_launch_params_shadows, SHADOWS_MARK),
            ('android-launcher/app/src/main/res/values/strings.xml', patch_strings_shadows_en, SHADOWS_MARK),
            ('android-launcher/app/src/main/res/values/strings.xml', patch_strings_shadows2_en, SHADOWS2_MARK),
            ('android-launcher/app/src/main/res/values-zh-rCN/strings.xml', patch_strings_shadows_zh, SHADOWS_MARK),
            ('tools/android/device/run-bionic.sh', patch_run_bionic_shadows, SHADOWS_MARK),
            ('android-launcher/app/src/main/res/values/strings.xml', patch_app_name2, NAME2_MARK),
            ('android-launcher/app/src/main/res/values-zh-rCN/strings.xml', patch_app_name2, NAME2_MARK),
            ('android-launcher/app/src/debug/res/values/strings.xml', patch_app_name2, NAME2_MARK),
            ('tools/android/device/run-bionic.sh', patch_run_bionic_shadows3, SHADOWS3_MARK),
            ('tools/android/device/run-bionic.sh', patch_run_bionic_shadows5, SHADOWS5_MARK),
            ('android-launcher/app/src/main/res/values/strings.xml', patch_strings_shadows3_en, SHADOWS3_MARK),
            ('android-launcher/app/src/main/res/values-zh-rCN/strings.xml', patch_strings_shadows3_zh, SHADOWS3_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_menudiag, MENUDIAG_MARK),
            ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', patch_rasterizer_menubg, MENUBG_MARK),
            ('tools/android/device/run-bionic.sh', patch_run_bionic_menubg, MENUBG_MARK),
            ('android-launcher/app/src/main/java/com/gow3/android/feature/home/HomeScreen.kt', patch_home3, HOME3_MARK),
            ('gpu/shadps4/video_core/buffer_cache/buffer_cache.cpp', patch_buffer_cache_memstats, MEMSTATS_MARK),
            ('gpu/shadps4/video_core/texture_cache/texture_cache.cpp', patch_texture_cache_memstats, MEMSTATS_MARK),
            ('gpu/shadps4/video_core/buffer_cache/buffer_cache.cpp', patch_buffer_cache_blocksize, BLOCKSIZE_MARK),
    ]
    for rel, fn, *marker in jobs:
        marker = marker[0] if marker else MARK
        path = root / rel
        text, crlf = load(path)
        if marker in text:
            print(f'{rel}: already patched ({marker})')
            continue
        save(path, fn(text), crlf)
        if rel != 'src/import_names.inc':
            print(f'{rel}: patched ({marker})')
    sync_touch_layout(root / 'android-launcher/app/src/main/java/com/gow3/android/game/TouchControllerOverlay.java',
                      Path(__file__).resolve().parent / 'dmc_layout.json')
    sync_assets(root, Path(__file__).resolve().parent / 'dmc_assets')
    sync_theme(root)


if __name__ == '__main__':
    main()
