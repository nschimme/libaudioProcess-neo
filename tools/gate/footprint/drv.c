/* Footprint driver (quality_gate_proposal.md 3a, F2/F3): heap per instance via the malloc interposer (interpose.c, LD_PRELOAD),
 * peak stack of one process call by painting a 512 KiB makecontext stack with 0xA5. usage: drv <lib.so> [frames] [empty_dir: the profile path of the "dirpath" AEC rows]. Built by footprint.py. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <stdint.h>
#include "audio_process.h"
#include "audio_process_internal.h"
extern size_t hp_live, hp_peak, hp_nalloc;   /* from interposer (LD_PRELOAD) */
static void *L;
#define SYM(n) static __typeof__(&audio_process_##n) p_##n
SYM(ns_create);SYM(ns_set_config);SYM(ns_process);SYM(ns_free);
SYM(agc_create);SYM(agc_set_config);SYM(agc_process);SYM(agc_free);
SYM(aec_create);SYM(aec_process);SYM(aec_free);
static void load(const char*p){ dlopen("libm.so.6",RTLD_NOW|RTLD_GLOBAL); L=dlopen(p,RTLD_NOW); if(!L){puts(dlerror());exit(1);}
#define G(n) p_##n=dlsym(L,"audio_process_" #n); if(!p_##n){printf("missing %s\n",#n);exit(1);}
G(ns_create)G(ns_set_config)G(ns_process)G(ns_free)G(agc_create)G(agc_set_config)G(agc_process)G(agc_free)G(aec_create)G(aec_process)G(aec_free)}
static unsigned rs=1; static int rnd(void){ rs=rs*1103515245+12345; return (rs>>16)&0x7fff; }
static int N=1000;
/* ---- stack painting: run body on a pthread with a known stack ---- */
#define STK (512*1024)
static void *(*body)(void*); static void *barg;
static void *tramp(void*a){ return body(barg); }
static size_t stack_hw;
#include <ucontext.h>
static ucontext_t mainctx, subctx; static void (*cur)(void);
static void ctxfn(void){ body(barg); }
static void run_painted(void *(*f)(void*), void *a){
  void *stk; posix_memalign(&stk, 4096, STK); memset(stk,0xA5,STK);
  body=f; barg=a; getcontext(&subctx); subctx.uc_stack.ss_sp=stk; subctx.uc_stack.ss_size=STK; subctx.uc_link=&mainctx;
  makecontext(&subctx,ctxfn,0); swapcontext(&mainctx,&subctx);
  size_t i=0; while(i<STK && ((unsigned char*)stk)[i]==0xA5) i++;
  stack_hw=STK-i; free(stk);
}
/* each job runs ONE process call on the painted stack (state already created) */
static void *job_ns(void*a){ void**v=a; float*in=v[1],*out=v[2]; const float*ip=in; float*op=out; p_ns_process(v[0],&ip,1,&op); return 0; }
static void *job_agc(void*a){ void**v=a; int16_t*in=v[1],*out=v[2]; const int16_t*ip=in; int16_t*op=out; int32_t ml=128; uint8_t sat; p_agc_process(v[0],&ip,1,(size_t)v[3],&op,128,&ml,0,&sat); return 0; }
static void *job_aec(void*a){ void**v=a; p_aec_process(v[0],v[1]); return 0; }
static void *job_nop(void*a){ return 0; }
static void rep(const char*name,size_t create_live,size_t peak_proc,size_t after_free){
  printf("%-22s create_live=%7zu peak_during_%d_calls=%7zu leak_after_free=%zd stack_hw=%zu\n",name,create_live,N,peak_proc,(ssize_t)after_free,stack_hw); fflush(stdout);}
int main(int c,char**v){
  load(v[1]); if(c>2) N=atoi(v[2]); const char*edir=c>3?v[3]:"/nonexistent";
  run_painted(job_nop,0); size_t base_stack=stack_hw; printf("baseline_stack(nop thread)=%zu\n",base_stack);
  for(int pol=1;pol<=2;pol++) for(int sr=8000;sr<=16000;sr+=8000){
    int fs=sr/100; float*in=malloc(fs*4),*out=malloc(fs*4);
    size_t l0=hp_live; void*h=p_ns_create(); p_ns_set_config(h,sr,pol); size_t cl=hp_live-l0;
    hp_peak=hp_live; size_t mx=0, stk=0;
    for(int i=0;i<N;i++){ for(int k=0;k<fs;k++) in[k]=(rnd()-16384)*0.5f; const float*ip=in; float*op=out; p_ns_process(h,&ip,1,&op); }
    mx=hp_peak-l0;
    void*a[3]={h,in,out}; run_painted(job_ns,a); stk=stack_hw-base_stack;
    p_ns_free(h); size_t lk=hp_live-l0; char nm[40]; sprintf(nm,"NS pol%d %dHz",pol,sr); stack_hw=stk; rep(nm,cl,mx,lk);
  }
  { int sr=16000, fs=160; int16_t*in=malloc(fs*2),*out=malloc(fs*2);
    size_t l0=hp_live; void*h=p_agc_create(); WebRtcAgcConfig cfg={10,0,1};
    p_agc_set_config(h,0,255,3,sr,cfg); size_t cl=hp_live-l0; hp_peak=hp_live;
    for(int i=0;i<N;i++){ for(int k=0;k<fs;k++) in[k]=rnd()-16384; const int16_t*ip=in; int16_t*op=out; int32_t ml=128; uint8_t sat; p_agc_process(h,&ip,1,fs,&op,128,&ml,0,&sat); }
    size_t mx=hp_peak-l0; void*a[4]={h,in,out,(void*)(size_t)fs}; run_painted(job_agc,a); size_t st=stack_hw-base_stack;
    p_agc_free(h); stack_hw=st; rep("AGC 16000Hz mode3",cl,mx,hp_live-l0);
    /* also AGC mode 2 (adaptive digital) */
    l0=hp_live; h=p_agc_create(); p_agc_set_config(h,0,255,2,sr,cfg); cl=hp_live-l0; hp_peak=hp_live;
    for(int i=0;i<N;i++){ for(int k=0;k<fs;k++) in[k]=rnd()-16384; const int16_t*ip=in; int16_t*op=out; int32_t ml=128; uint8_t sat; p_agc_process(h,&ip,1,fs,&op,128,&ml,0,&sat); }
    mx=hp_peak-l0; void*a2[4]={h,in,out,(void*)(size_t)fs}; run_painted(job_agc,a2); st=stack_hw-base_stack;
    p_agc_free(h); stack_hw=st; rep("AGC 16000Hz mode2",cl,mx,hp_live-l0);
  }
  for(int pass=0;pass<2;pass++) for(int sr=8000;sr<=16000;sr+=8000){
    int fs=sr/100; int16_t*far=malloc(fs*2),*near=malloc(fs*2);
    size_t l0=hp_live; void*h=p_aec_create(sr,pass?edir:NULL); size_t cl=hp_live-l0; hp_peak=hp_live;
    struct aec_frame f={far,near,0,fs*2};
    for(int i=0;i<N;i++){ for(int k=0;k<fs;k++){ far[k]=rnd()-16384; near[k]=(far[k]>>2)+(rnd()&255);} p_aec_process(h,&f); }
    size_t mx=hp_peak-l0; void*a[2]={h,&f}; run_painted(job_aec,a); size_t st=stack_hw-base_stack;
    p_aec_free(h); char nm[40]; sprintf(nm,"AEC %dHz %s",sr,pass?"dirpath":"NULL"); stack_hw=st; rep(nm,cl,mx,hp_live-l0);
  }
  return 0; }
