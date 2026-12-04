/* malloc interposer (LD_PRELOAD): live and peak heap bytes counted with malloc_usable_size; read by drv.c. */
#define _GNU_SOURCE
#include <stddef.h>
#include <string.h>
#include <malloc.h>
extern void *__libc_malloc(size_t), *__libc_calloc(size_t,size_t), *__libc_realloc(void*,size_t), *__libc_memalign(size_t,size_t);
extern void __libc_free(void*);
size_t hp_live, hp_peak, hp_nalloc;
static void add(void*p){ if(p){ hp_live+=malloc_usable_size(p); hp_nalloc++; if(hp_live>hp_peak)hp_peak=hp_live; } }
void *malloc(size_t n){ void*p=__libc_malloc(n); add(p); return p; }
void *calloc(size_t a,size_t b){ void*p=__libc_calloc(a,b); add(p); return p; }
void *realloc(void*q,size_t n){ size_t o=q?malloc_usable_size(q):0; void*p=__libc_realloc(q,n); if(p){ hp_live-=o; add(p);} return p; }
void free(void*p){ if(p) hp_live-=malloc_usable_size(p); __libc_free(p); }
void *memalign(size_t a,size_t n){ void*p=__libc_memalign(a,n); add(p); return p; }
void *aligned_alloc(size_t a,size_t n){ return memalign(a,n); }
int posix_memalign(void**r,size_t a,size_t n){ void*p=__libc_memalign(a,n); if(!p) return 12; add(p); *r=p; return 0; }
