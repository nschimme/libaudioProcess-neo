# Caller-side reverse engineering: how `libimp` and OpenIMP use libaudioProcess

Consolidates work from earlier sessions (2026-11-09 to 2026-12-03) that is otherwise scattered across the architecture doc and the
ground-truth brief. **This page adds method and detail.** The contract summary is `modern_replacement_architecture.md` §2.1 and §4.7; where this page is newer (section 7, the 2.1.0 `libimp`, derived `agc_process` registers, the `EnableHpf` table, no NULL `far`), this page wins and §4.7 should be updated. Provenance tags: **[vendor binary]** read from disassembly of a vendor `libimp.so`;
**[source]** read from OpenIMP source; **[unverified]** second-hand or not re-derived.

## 0. Scope and rules

- Only the **caller side** of the vendor `libimp.so` was read (call sites, argument registers, struct layouts, return handling).
  The vendor `libaudioProcess.so` algorithms were never read; this keeps the replacement clean-room.
- Binaries come from `gtxaspec/ingenic-lib` at `ea62f3d`. The `libimp.so` files are not stripped. No vendor binary and no
  reverse-engineering script is in this repository (ask before adding any).
- The sweep script was kept in a session scratchpad that no longer exists. Section 2 records the method so it can be rebuilt.
  Correction to earlier notes: **no Ghidra step was run in the sweep**; everything is `llvm-objdump` / `llvm-readelf`
  (`llvm-objdump --triple=mipsel-linux-gnu --mcpu=mips32r2 -d --no-show-raw-insn`). Ghidra is installed but was only a plan.

## 1. How the vendor `libimp` loads the library [vendor binary]

- `libimp` embeds its own `audio_process.c` and calls `dlopen("libaudioProcess.so")`; names are resolved with `dlsym`. Failure
  strings: `"fun:%s,init audioProcess library failed"`, `"line:%d get fun address failed"`, and the hint
  `"Usage:please check file:libaudioProcess.so is in path of /lib or /usr/lib"`.
- **Each `IMP_AI_Enable*` resolves its own group** into its own table: `IMP_AI_EnableAec` (create, process, free only),
  `IMP_AI_EnableNs` (NS set, with get/set_config), `IMP_AI_EnableHs`, and an AGC-only five-entry table. A missing name in any
  group fails that feature. `IMP_AI_EnableHpf` has no dlsym table of its own in the checked build (T23 1.3.0 offsets: HS table
  -0x2898, AEC -0x2880, NS -0x286c/-0x2870/-0x287c); `libimp` also carries its own `_ai_InitializeFilter` / `_ai_HPF_Filter`
  (untraced, **[unverified]** what they do).
- AGC mode: `libimp` exports `IMP_AI_SetAgcMode(int)` (accepts 0-3, `slti $2,$4,4`) and a `.data` global `agcMode`, initial 2
  (T31 1.1.6: `IMP_AI_SetAgcMode` at 0xa89c0, `agcMode` at 0x109710).
- There is also an **output-side AGC path** (`IMP_AO_EnableAgc`, `_ao_Agc_Process`, `handle_ao_agc`, `handle_ai_agc`,
  `agc_sample_i/o`). The earlier docs describe only the AI side; the AO path has not been traced.

## 2. Method of the 38-build sweep [vendor binary]

1. **Build set** (one per SoC and SDK version, mostly glibc): A1 1.1.6, 1.5.2, 1.6.2, 1.7.0; C100 2.1.0; T20 3.9.0, 3.12.0;
   T21 1.0.33; T23 1.1.0, 1.1.0-zrt, 1.1.2, 1.3.0; T30 1.0.5; T31 1.1.1, 1.1.2, 1.1.3/ZRT, 1.1.4, 1.1.5-zrt, 1.1.5.2,
   1.1.5/ZRT, 1.1.6; T32 1.0.4, 1.0.6, 2.1.0.0, 2.2.0; T33 2.0.2.1; T40 1.0.2-zrt, 1.2.0, 1.2.0-NN (uclibc), 1.3.1;
   T41 1.0.1, 1.1.0, 1.1.0-zrt, 1.1.1, 1.2.0, 1.2.0-zrt, 1.2.5, 1.2.6. Not covered: the uclibc/other-gcc variant of each version,
   and which variant Thingino ships.
2. **Locate calls by slot, not by heuristics.** `libimp` keeps a static `{name pointer, slot}` table in `.rodata` (words pointing
   at `audio_process_*` strings; T23 1.3.0: table at 0xf5a90, strings 0xe70c4-0xe743c and 0xe7bc4, library name at 0xe6fe0), or
   builds an equivalent one in code (`addiu lo(name); sw K(base)` then `sw slot, K+4`). A call is `lw $25, off(reg); jalr`
   within 12 instructions, matched against the slot address.
3. **Why slots:** a first pass that looked for a float-conversion loop near a `jalr` reported extra "MIXED" sites on T32, T33,
   T41-zrt and T31-ZRT. Labelling by slot showed they were other callees. Result: no band-count caller of `ns_process` exists.
4. **Four invariants checked on every build:**
   - `ns_process` is called with a literal 1 for `num_bands` (call-site counts per build range 1-3);
   - no clamp between `trunc.w.s` and the 16-bit store after NS;
   - `IMP_AI_EnableNs` constants 0x1f40, 0x3e80, 0x7d00, 0xbb80 (8/16/32/48 kHz) plus `sltiu rX, rY, 4` for the mode;
   - the `aec_process` frame argument is `addiu $5, $sp|$fp, off` within 10 instructions before the call.
5. **Result:** 37 of 38 pass all four; T20 3.9.0 predates the NS/AEC API (N/A, rates pass). Reproduced the hand-derived T23 1.3.0 and
   T31 1.1.1 results.

## 3. Per-entry-point findings [vendor binary]

The full table is `modern_replacement_architecture.md` §4.7. Additions and corrections from the sweep logs:

| Item | Finding |
|---|---|
| `aec_process` | `(handle, &frame)`, 16-byte stack frame `{far, mic, out (= mic), count}`; word at 0x8 (`reserved`) is stored from the same source at all 48 located sites. `aec_create(rate, path)` verified by hand on T23 1.3.0 and T31 1.1.1 (the script's locator misses it). |
| `ns_process` | `(ns, in, 1, out)`, four args; `ns_set_config(ns, rate, mode)`; `EnableNs` stores 160 samples per call (80 at 8 kHz), two float buffers. |
| `agc_set_config` | T31 1.1.6 at 0xa8d60: `$4` handle, `$5` = 0 (min), `$6` = 0xff (max), `$7` = `*agcMode` (loaded through `$gp`), then on the stack the sample rate at 0x10($sp) and the 8-byte config struct (`sh` target at 0x60, `sh` gain at 0x62, `sb` limiter at 0x64, passed by value as two words). Matches OpenIMP's argument order `(agc, 0, 255, mode, rate, config)`. |
| `agc_process` | `num_bands` is literal 1 at all 19 located sites (T31 8, T23 3, T32 2, one each C100, T20, T21, T30, T33, T40; A1 and T41 none located). **Argument registers not re-derived.** |
| `hs_process` | `(handle, buf, buf, n)`; `$7 = lw 0x10(reg)` identically in every build. Wired T23, T32, T33, T40, T41; **T31 has no `audio_process_hs` strings at all**. **Build count unreconciled:** the sweep log's per-build list (T23 x4, T32 x4, T33 x1, T40 x2, T41 x7) sums to 18, the architecture doc says 19, an earlier note said 17. Quote the list, not a number. |
| `hs_create` | Located only on T40/T41 (T41 1.2.6: stack args at 0x18-0x20($sp), **not decoded**); not located on T23/T32/T33. |
| `drc_eq_*` | `create`, `enable`, `free` wired on T32/T33 with call sites; `drc_eq_create` has `addiu $6, $zero, 5` in its window (**not decoded**); `set_config` has nine words (§4.6). |
| `drc_*` | T31 and T41; `drc_free` located on both. T31 `drc_create`/`drc_set_config` not located. Contract not read. |
| `lpf_*` | `create`, `process` on T32/T33 via a `libimp` wrapper that halves a byte count; `lpf_free` not located. |
| never called | `hpf_free`, `agc_get_config`, `ns_get_config`: loaded by `dlsym`, no call site on any build. |

## 4. OpenIMP (`opensensor/openimp`, checkout 1c8d531, 2026-11-07) [source]

OpenIMP is the open reimplementation of `libimp` that Thingino packages. It `dlopen`s `libaudioProcess.so` for **NS, AGC and HPF
only** and bundles its own AEC.

| Topic | Fact |
|---|---|
| Callers | `src/t31/openimp_t31_audio.c`, `src/t40/openimp_p3_audio.c`, `src/t31/openimp_t31_dmic.c`; `src/t23/openimp_t23_audio_ext.c` for howling suppression. |
| Loading | `openimp_t31_audio.c:524` `dlopen("libaudioProcess.so", RTLD_NOW\|RTLD_LOCAL)`; lines 534-544 resolve exactly **11** symbols: `hpf_{create,process,free}`, `ns_{create,set_config,process,free}`, `agc_{create,set_config,process,free}`. Any failure → `dlclose`, return -1. Not requested: `ns_get_config`, `agc_get_config`, any AEC or HS symbol. |
| Neo detection | line 549 (and `openimp_p3_audio.c:385`): `effects_neo = dlsym("audio_process_drc_create") != NULL`, because neo's HPF state is a float biquad, not libimp's coefficient pointer. **A v2 export is therefore detectable the same way.** Test double: `tests/t31/fake_audio_process.c:47`. |
| NS | int16 → float, `ns_process(ns, in, 1, out)`, clamp ±32767, **only when rate ≤ 16000**; also applied on the AO path (`t31_ao_fx`, ~1878, 2173-2195). |
| AGC | `agc_set_config(agc, 0, 255, agc_mode, rate, cfg)` with `limiter_enable = 1` (~1487); `agc_process(agc, in, 1, n, out, 127, &level, 0, &sat)` (~610). Agrees with the vendor order. |
| AEC | Own `openimp_aec_create/process/free` (bundled WebRTC AECM), ~1183 and 1621-1659. Never touches this library's AEC. |
| HS (T23) | `hs_create(rate)`, `hs_process(h, samples, count)`: three args, per its source comment following the neo API. **Not evidence of the vendor shape.** |
| Mode 4 | `IMP_AI_EnableNs` accepts 0-4 (~1441), from OpenIMP commit 80240071 (Matt Davis, 2026-08-20, "audio: expose music noise suppression policy"). The vendor `libimp` rejects 4 before calling the library; this library rejects policy > 3. |
| HPF cut-off | OpenIMP `CHANGELOG.md` (~1397, 1433): `IMP_AI_SetHpfCoFrequency` is "a float biquad in libaudioProcess", "pending, no device test yet". **[unverified]** |

## 5. Consequences for this library

- 19 dlsym names are the hard floor (`scripts/check_abi.sh`); OpenIMP needs a subset of 11.
- Anything that OpenIMP does differently from the vendor (rate cap 16 kHz for NS/AGC, mode 4, 3-arg `hs_process`, own AEC) is a
  compatibility surface of its own: keep it working, but derive contracts from the vendor binary.
- A v2 interface can live beside v1 under new names; OpenIMP can probe with `dlsym`, vendor `libimp` never calls them.
- The 2.1.0 vendor SDK adds a second audio stack (VOXA) beside this path; see `vendor/tassadar_2.1.0_audio_analysis.md`, including the
  fallback to `libaudioProcess` (verified, section 7).

## 6. Open items

1. Reconcile the `hs_process` build list (it sums to 18; the docs say 19): re-read the HS call sites.
2. (`agc_process` registers: derived on 2.1.0 only.) Read the HS/DRC/LPF contracts; decode `drc_eq_create` arg 3 and `hs_create` args.
3. What `frame[3]` of the AEC frame counts exactly (bytes per channel?) and whether stereo changes the call; AEC never run on a camera.
4. NULL `far`: not seen in 2.1.0 (section 7); older builds not re-read for this. This library still dereferences it unguarded.
5. Trace the AO-side AGC path and `libimp`'s internal HPF.
6. Check the same invariants on the `libimp` Thingino ships (2.1.0 done for T32Pro/T33). Re-check the 9-vs-8-word `drc_eq_set_config` on 2.1.0.
7. ~~AEC `profile_path`~~ resolved: the full INI path (section 7, below).

## 7. Tassadar 2.1.0 `libimp` (T32Pro/T33, glibc + uclibc, read 2026-12-09)

Same caller-side method, slot-labelled (this build names its function-pointer variables `fun_ai_*`, `fun_ao_*`, `fun_dmic_*`).
- 27 `audio_process_*` names, identical in both builds, **no new names**: aec 3, agc 5, ns 5, hpf 3, hs 3, lpf 3, drc_eq 5.
- Invariants re-confirmed: `ns_process(ns,in,1,out)` (AI 0x170a9c, AO 0x1825d8, DMIC 0x18af90); `EnableNs` `sltiu 4` + rates; 80/160 samples; `aec_process(h,&frame)` frame at `$sp+0x70` (AI 0x1706f4, DMIC 0x18b060); `hs_process(h,buf,buf,lw 0x10($fp))` (AI 0x170634); `agc_process(h,in,1,n,out,127,&x,0,&y)` (AI 0x170904, **argument registers now derived**, matches OpenIMP); `agc_set_config` (AI 0x1714b0) `(h,0,0xff,*agcMode,rate,cfg)`.
- **`IMP_AI_EnableHpf` (0x17224c) and `IMP_AO_EnableHpf` resolve their own `hpf_create/process/free`**: corrects the T23 1.3.0 note above.
- NULL `far` pointer: not passed at the AI/DMIC sites read (guarded by `beqz` on the far/ref enable words; read from branch structure).
- VOXA coupling: four weak hooks and an 80-byte ops table; see `vendor/tassadar_2.1.0_audio_analysis.md` §7. VOXA enable refuses (-1) when WebRTC enable words are set; the reverse was not found.
- Build detail: `libimp` glibc sha256 `aa880b64…3496` (2,538,908 B), uclibc `35f8ec76…2030`.
- **AEC profile path:** `IMP_AI_Set_WebrtcProfileIni_Path(dir)` (0x178c5c) checks `dir` with a libc call (`$5 = 0`, probably `access(dir, F_OK)`) then `snprintf(buf, 0x80, "%s/%s", dir, "webrtc_profile.ini")` into a global; `IMP_AI_EnableAec` (0x17a2c4) passes that global as the second `aec_create` argument. The default string `/etc/webrtc_profile.ini` is present. So `aec_create` gets the **file** path, not a directory. The NULL-argument branch was not decoded.
- Not covered: `libimp.a`, the per-device words 0x1a8-0x1c0, `libaudio.so` internals.
