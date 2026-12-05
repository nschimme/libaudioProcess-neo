/* Cycle-estimate driver (quality_gate_proposal.md 3b). usage: pdrv <lib.so> <module: ns|agc|aec|hpf> <rate> <N>
 * Setup always generates 1000 frames, so setup cost is identical for N=0 and N=1000 and cancels in C(1000)-C(0). Built by cycles.py with -O1 (the optimisation level the recorded numbers were taken at; the checksum loop at the end is part of the per-frame cost). */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#include "audio_process.h"
struct aec_frame { const int16_t *far; int16_t *near; int reserved; int num_bytes; };
#define MAXF 1000
static unsigned rs=12345; static int rnd(void){ rs=rs*1103515245u+12345u; return (rs>>16)&0x7fff; }
static void *fn(void*L,const char*n){ void*p=dlsym(L,n); if(!p){printf("missing %s\n",n);exit(1);} return p; }
int main(int c,char**v){
  if(c<5) return 2;
  const char*mod=v[2]; int sr=atoi(v[3]), N=atoi(v[4]); if(N>MAXF) return 2;
  dlopen("libm.so.6",RTLD_NOW|RTLD_GLOBAL);
  void*L=dlopen(v[1],RTLD_NOW); if(!L){puts(dlerror());return 1;}
  int fs=sr/100; int D=40; size_t T=(size_t)MAXF*fs+D;
  /* deterministic speech-like signal: voiced harmonics (f0 100-160Hz), 3.5Hz syllabic gating, + PRNG noise */
  int16_t *sp=malloc(T*2); double ph=0;
  for(size_t i=0;i<T;i++){ double t=(double)i/sr; double f0=130+30*sin(2*M_PI*0.7*t);
    ph+=2*M_PI*f0/sr; double env=0.5+0.5*sin(2*M_PI*3.5*t); env*=env;
    double s=0; for(int h=1;h<=12;h++) if(h*f0<sr/2-200) s+=sin(h*ph)/h;
    sp[i]=(int16_t)(6000*env*s+(rnd()-16384)*0.03); }
  int16_t *buf=malloc((size_t)MAXF*fs*2), *buf2=malloc((size_t)MAXF*fs*2);
  float *fin=malloc((size_t)MAXF*fs*4), *fout=malloc((size_t)fs*4);
  for(size_t i=0;i<(size_t)MAXF*fs;i++){ buf[i]=sp[i+D]; fin[i]=(float)sp[i+D]; }
  if(!strcmp(mod,"ns")){
    void*(*cr)(void)=fn(L,"audio_process_ns_create"); int(*sc)(void*,int,int)=fn(L,"audio_process_ns_set_config");
    void(*pr)(void*,const float*const*,int,float*const*)=fn(L,"audio_process_ns_process");
    void*h=cr(); sc(h,sr,1);
    for(int i=0;i<N;i++){ const float*ip=fin+(size_t)i*fs; float*op=fout; pr(h,&ip,1,&op); }
  } else if(!strcmp(mod,"agc")){
    void*(*cr)(void)=fn(L,"audio_process_agc_create");
    int(*sc)(void*,int,int,int,int,WebRtcAgcConfig)=fn(L,"audio_process_agc_set_config");
    int(*pr)(void*,const int16_t*const*,size_t,size_t,int16_t*const*,int32_t,int32_t*,int16_t,uint8_t*)=fn(L,"audio_process_agc_process");
    void*h=cr(); WebRtcAgcConfig cfg={10,0,1}; int src=sc(h,0,255,2,sr,cfg); if(getenv("DBG")) fprintf(stderr,"agc setcfg rc=%d\n",src);
    for(int i=0;i<N;i++){ const int16_t*ip=buf+(size_t)i*fs; int16_t*op=buf2+(size_t)i*fs; int32_t ml; uint8_t sat; int rc=pr(h,&ip,1,fs,&op,128,&ml,0,&sat); if(i<2&&getenv("DBG")) fprintf(stderr,"agc rc=%d ml=%d\n",rc,(int)ml); }
  } else if(!strcmp(mod,"aec")){
    void*(*cr)(int,const char*)=fn(L,"audio_process_aec_create"); int(*pr)(void*,struct aec_frame*)=fn(L,"audio_process_aec_process");
    /* near = 0.25*far delayed by D samples + small noise; far = sp */
    for(size_t i=0;i<(size_t)MAXF*fs;i++) buf2[i]=(int16_t)((sp[i+D-D]>>2)+(rnd()&63)-32);
    void*h=cr(sr,NULL);
    for(int i=0;i<N;i++){ struct aec_frame f={sp+D+(size_t)i*fs,buf2+(size_t)i*fs,0,fs*2}; pr(h,&f); }
  } else if(!strcmp(mod,"hpf")){
    void(*cr)(int16_t*,int16_t*,int16_t,int16_t,int,int)=fn(L,"audio_process_hpf_create");
    int(*pr)(int16_t*,int16_t*,int)=fn(L,"audio_process_hpf_process");
    int16_t st[16]; memset(st,0,sizeof st); cr(st,st+8,0,0,8,8);
    for(int i=0;i<N;i++) pr(st,buf+(size_t)i*fs,fs);
  } else return 2;
  unsigned long ck=0; for(size_t i=0;i<(size_t)N*fs;i++) ck=ck*31+(uint16_t)buf2[i]+(uint16_t)buf[i];
  printf("done %s %d N=%d ck=%lu\n",mod,sr,N,ck);
  return 0; }
