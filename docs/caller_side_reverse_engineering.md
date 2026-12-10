# Caller-side reverse engineering: how `libimp` and OpenIMP use libaudioProcess

**Owner of:** the method, the evidence and the open questions about how the vendor `libimp.so` and OpenIMP call this library. The contract that follows
from it is summarised in `design_and_interface.md` §2 and, as originally derived, in `modern_replacement_architecture.md` §2.1 and §4.7. Where this page
is newer (the 2.1.0 `libimp`, derived `agc_process` registers, the `IMP_AI_EnableHpf` table, the AEC profile path), this page wins.
Provenance tags: **[vendor binary]** read from disassembly of a vendor `libimp.so`; **[source]** read from OpenIMP source; **[unverified]**.
Replaces the first ground-truth brief (`thingino_ground_truth_brief.md`, historical).

## 1. Scope and rules
- Only the **caller side** of `libimp.so` was read: call sites, argument registers, struct layouts, return handling, dlopen/dlsym logic. The vendor
  `libaudioProcess.so` algorithms were never read (clean-room). No vendor binary and no reverse-engineering script is in this repository; ask before adding any.
- Tools: `llvm-objdump --triple=mipsel-linux-gnu --mcpu=mips32r2 -d --no-show-raw-insn` and `llvm-readelf`. **No Ghidra step was run** for any result here
  (earlier notes that mention Ghidra describe a plan). Older binaries: `gtxaspec/ingenic-lib` at `ea62f3d` (not stripped); 2.1.0: the Tassadar SDK archive
  `software/board/Ingenic-SDK.7z`, unpacked into a scratchpad.
- The scripts that did the sweeps lived in session scratchpads and no longer exist; section 3 records the method so it can be rebuilt.

## 2. How `libimp` loads and uses the library [vendor binary]
- `libimp` embeds its own `audio_process.c`: `dlopen("libaudioProcess.so")` and `dlsym` for each name. Failure strings: `"fun:%s,init audioProcess library failed"`,
  `"line:%d get fun address failed"`, hint `"Usage:please check file:libaudioProcess.so is in path of /lib or /usr/lib"`.
- **Each `IMP_AI/AO/DMIC_Enable*` resolves its own group** into its own table (AEC: create, process, free; NS with get/set_config; HS; an AGC-only five-entry
  table). A missing name fails that feature. In the 2.1.0 build `IMP_AI_EnableHpf` and `IMP_AO_EnableHpf` also resolve their own `hpf_create/process/free`
  (the T23 1.3.0 build showed no such table). `libimp` also carries `_ai_InitializeFilter` / `_ai_HPF_Filter`: **traced 2026-12-10 on the Noorio T110 `/lib/libimp.so`, which is the vendor `libimp` (OpenIMP has no implementation of these names, only RE notes)** (1,571,188 bytes, md5 `db7c16e02f87d0f5a088c24ce0739171`, T41-class camera; `objdump -d` plus the GOT from `readelf -A`): `_ai_HPF_Filter` (0x941e4) has exactly one caller, `_ai_record_thread` (0x942d0, call at 0x94d8c), guarded by a per-device flag at offset 416 of the AI device structure and applied after the noise-suppression and gain block of the same thread; `_ai_InitializeFilter` (0x9412c) has one caller, `IMP_AI_EnableHpf` (call at 0x9604c). So this build has an **internal capture-thread high-pass inside `libimp`, separate from the `audio_process_hpf_*` of `libaudioProcess.so`** (both sets of names are present in the file). Whether the offset-416 flag is cleared when AEC is enabled was not read.
- AGC mode: `IMP_AI_SetAgcMode(int)` accepts 0-3; the `agcMode` global starts at 2 (T31 1.1.6: setter 0xa89c0, global 0x109710). There is an **output-side AGC path**
  (`IMP_AO_EnableAgc`, `_ao_Agc_Process`, `handle_ao_agc`) that has not been traced.
- **AEC profile path:** `IMP_AI_Set_WebrtcProfileIni_Path(dir)` (2.1.0, 0x178c5c) checks the directory (a libc call with `$5 = 0`, probably `access`) then
  `snprintf(buf, 0x80, "%s/%s", dir, "webrtc_profile.ini")` into a global; `IMP_AI_EnableAec` (0x17a2c4) passes that global as the second argument of `aec_create`.
  The default string `/etc/webrtc_profile.ini` exists. So `aec_create` receives the **file** path. The NULL-argument branch was not decoded.

## 3. Method of the 38-build sweep [vendor binary]
1. **Build set** (one per SoC and SDK version, mostly glibc): A1 1.1.6, 1.5.2, 1.6.2, 1.7.0; C100 2.1.0; T20 3.9.0, 3.12.0; T21 1.0.33; T23 1.1.0, 1.1.0-zrt, 1.1.2, 1.3.0;
   T30 1.0.5; T31 1.1.1, 1.1.2, 1.1.3/ZRT, 1.1.4, 1.1.5-zrt, 1.1.5.2, 1.1.5/ZRT, 1.1.6; T32 1.0.4, 1.0.6, 2.1.0.0, 2.2.0; T33 2.0.2.1; T40 1.0.2-zrt, 1.2.0, 1.2.0-NN (uclibc), 1.3.1;
   T41 1.0.1, 1.1.0, 1.1.0-zrt, 1.1.1, 1.2.0, 1.2.0-zrt, 1.2.5, 1.2.6. Not covered: **T10**; the other libc variant of each version; the `libimp` Thingino actually ships.
2. **Locate calls by slot, not by heuristics.** `libimp` keeps a static `{name pointer, slot}` table in `.rodata` (T23 1.3.0: table at 0xf5a90, name strings 0xe70c4-0xe743c and 0xe7bc4,
   library name 0xe6fe0) or builds one in code (`addiu lo(name); sw K(base)`, then `sw slot, K+4`); a call is `lw $25, off(reg); jalr` within 12 instructions. The 2.1.0 build names its
   function-pointer variables (`fun_ai_*`, `fun_ao_*`, `fun_dmic_*`), which makes labelling exact.
3. **Why slots:** a first pass that looked for a float-conversion loop next to a `jalr` reported extra "MIXED" sites on T32, T33, T41-zrt and T31-ZRT; labelling by slot showed they were other callees.
4. **Four invariants** checked on every build: (a) `ns_process` called with literal `num_bands` 1 (1-3 sites per build); (b) no clamp between `trunc.w.s` and the 16-bit store after NS;
   (c) `IMP_AI_EnableNs` constants 0x1f40/0x3e80/0x7d00/0xbb80 (8/16/32/48 kHz) and `sltiu rX, rY, 4` for the mode; (d) the `aec_process` frame argument is `addiu $5, $sp|$fp, off` within 10 instructions.
5. **Result:** 37 of 38 pass; T20 3.9.0 predates the NS/AEC API (N/A). No build has a multi-band caller of `ns_process` or `agc_process`.

## 4. Findings per entry point [vendor binary]
Wired set per SoC and the contract table: `modern_replacement_architecture.md` §4.7. Additions and corrections:

| Item | Finding |
|---|---|
| `aec_process` | `(handle, &frame)`; frame `{far, mic, out (= mic), count}` 16 bytes on the stack (2.1.0: `$sp+0x70`); the word at 0x8 is stored from the same source at all 48 located sites of the 38 builds. `aec_create(rate, path)` verified by hand on T23 1.3.0, T31 1.1.1 and 2.1.0. No NULL `far` was seen (2.1.0 AI/DMIC sites are guarded by a branch on the far/ref enable words; read from branch structure). |
| `ns_process` / `ns_set_config` | `(ns, in, 1, out)`; `ns_set_config(ns, rate, mode)`; `EnableNs` stores 160 samples per call (80 at 8 kHz) and two float buffers. |
| `agc_set_config` | T31 1.1.6 @0xa8d60 and 2.1.0 @0x1714b0: `(h, 0, 0xff, *agcMode, rate on the stack, cfg { sh target, sh gain, sb limiter })`; agrees with OpenIMP. |
| `agc_process` | 2.1.0 (AI @0x170904): `(h, in, 1, n, out, 127, &x, 0, &y)`, five stack arguments; agrees with OpenIMP. Literal `num_bands` 1 at all 19 sites located in the sweep. Registers not derived on older builds. |
| `hs_process` | `(handle, buf, buf, n)` with `$7 = lw 0x10(reg)` in every build; wired T23, T32, T33, T40, T41; **T31 has no `audio_process_hs` strings**. Per-build list from the sweep log: T23 x4, T32 x4, T33 x1, T40 x2 (1.2.0-NN, 1.3.1), T41 x7 (1.1.0 to 1.2.6): 18 builds, while the architecture doc says 19 and an earlier note 17. **Unreconciled; quote the list, not a number.** |
| `hs_create` | located only on T40/T41 (T41 1.2.6: stack arguments at 0x18-0x20($sp), undecoded); not on T23/T32/T33. |
| `drc_eq_*` | `create`, `enable`, `free` wired on T32/T33 with sites; `drc_eq_create` has `addiu $6, $zero, 5` in its window (undecoded); `set_config` has nine words (§4.6/§4.7); not re-read on 2.1.0. |
| `drc_*`, `lpf_*` | `drc_*` on T31 and T41 (`drc_free` located on both; contract not read). `lpf_create/process` on T32/T33 through a wrapper that halves a byte count; `lpf_free` not located. |
| never called | `hpf_free`, `agc_get_config`, `ns_get_config`: loaded by `dlsym`, no call site on any build. |

## 5. OpenIMP (`opensensor/openimp`, checkout 1c8d531, 2026-11-07) [source]
OpenIMP is the open `libimp` that Thingino packages. It `dlopen`s `libaudioProcess.so` for **NS, AGC and HPF only** and bundles its own AEC.
- Callers: `src/t31/openimp_t31_audio.c`, `src/t40/openimp_p3_audio.c`, `src/t31/openimp_t31_dmic.c`; `src/t23/openimp_t23_audio_ext.c` for howling suppression.
- Loading: `openimp_t31_audio.c:524` `dlopen(..., RTLD_NOW|RTLD_LOCAL)`; lines 534-544 resolve exactly **11** symbols (`hpf_{create,process,free}`, `ns_{create,set_config,process,free}`, `agc_{create,set_config,process,free}`); any failure → `dlclose`, return -1. Not requested: `get_config`, AEC, HS.
- Neo detection: line 549 (and `openimp_p3_audio.c:385`) `effects_neo = dlsym("audio_process_drc_create") != NULL`, because neo's HPF state is a float biquad, not `libimp`'s coefficient pointer. **A new export is detectable the same way.**
- NS: int16 → float, `ns_process(ns, in, 1, out)`, clamp ±32767, **only when rate ≤ 16000**; also on the AO path (`t31_ao_fx`).
- AGC: `agc_set_config(agc, 0, 255, mode, rate, cfg)`, limiter on; `agc_process(agc, in, 1, n, out, 127, &level, 0, &sat)`.
- AEC: own `openimp_aec_*` (bundled WebRTC AECM); never touches this library's AEC.
- HS (T23): `hs_create(rate)`, `hs_process(h, samples, count)` three arguments, following the neo API; not evidence of the vendor shape.
- Mode 4: `IMP_AI_EnableNs` accepts 0-4 (OpenIMP commit 80240071, 2026-08-20, "expose music noise suppression policy"); the vendor `libimp` rejects 4 before calling the library; this library rejects policy > 3.
- `IMP_AI_SetHpfCoFrequency` is described in OpenIMP's changelog as a float biquad "in libaudioProcess", "pending, no device test yet" [unverified].

### 5a. Hooks read from source (2026-12-09) [source]
Pinned: `opensensor/openimp` `1c8d531` (`src/t31/openimp_t31_audio.c`), `gtxaspec/raptor-hal` `551c1ec` (`src/hal_audio.c`), the local `raptor` checkout `bd38a49` (`rad/rad_main.c`), local `prudynt-t` (`src/IMPAudio.cpp`, `Config.cpp`). Nothing here needed a camera or a vendor binary.
- **HPF cutoff and rate reach the library through the state, with this library, for OpenIMP.** `IMP_AI_SetHpfCoFrequency(f)` stores `f` (0 = default; prudynt passes 0). `IMP_AI_EnableHpf` zeroes the 32-byte state, calls `hpf_create(state+4, state, 0, 0, 2, 4)`, and **when the neo library is detected and `0 < cutoff < rate/2`, writes a float biquad (RBJ, Q 0.7071, at the stream's rate) into the state**; `hpf.c` runs it as found because `b0 != 0`. With cutoff 0 (the default, and what `rad` and prudynt use) it writes `libimp`-style int16 coefficients through the pointer at +12 and **the library designs its own 300 Hz at an assumed 16 kHz**. So: a caller-set cutoff works on OpenIMP today; the *default* path, the one in use, is the library's own choice, and that is the lever for R3/item 26 (rate known at EnableHpf, not inside `hpf_process`). The vendor `libimp` writes only the pointer, never a float biquad.
- **NS mode 4 does not work today.** OpenIMP accepts 0-4 and calls 4 the neo "non-pumping music/video profile", but `ns_set_config` returns -1 for policy above 3 and `IMP_AI_EnableNs` then fails (NS stays off). No neo commit defines 4 (architecture record §2.1 note). It is an unused hook, reachable only by OpenIMP callers; the vendor `libimp` rejects 4 first.
- **`ns_level` maps 1:1.** `rad` reads `[audio] ns_level` (0-3, default 1), `raptor-hal`'s `hal_audio_enable_ns` translates `RSS_NS_LOW..VERYHIGH` (0-3) to the SDK's `NS_LOW..NS_VERYHIGH` and calls `IMP_AI_EnableNs(attr, mode)`. Nothing in the source explains why the camera's level 3 behaves like policy 1 (`field_observations.md` §18.6 item 1); the mapping question stays open and needs the camera's `libimp` identity or one camera test.
- **AGC mode default differs by caller:** OpenIMP starts at `agc_mode = 3` (FixedDigital), the vendor `libimp`'s global at 2 (AdaptiveDigital). `rad` does not call `set_agc_mode`, prudynt does not either (grep, both trees). The library ignores `mode` today (item 24), so honouring it would **change behaviour for every OpenIMP user, whose default is 3**, unless the library maps its default to today's behaviour.
- **Order and rates (OpenIMP):** HPF first (any rate), then NS (only at 16 kHz or below), then AGC, per 10 ms frame. That already satisfies R3's HPF-first premise for OpenIMP callers; the vendor order is AEC, NS, AGC, HPF.
- `rad` never calls `set_hpf_co_freq` or `set_agc_mode`; `rad` defaults: HPF off, NS off (level 1 when enabled), AGC off.

## 6. Tassadar SDK 2.1.0 `libimp` (T32Pro/T33, glibc and uclibc, read 2026-12-09) [vendor binary]
- **27 `audio_process_*` names**, identical in both builds, **none new**: aec 3, agc 5, ns 5, hpf 3, hs 3, lpf 3, drc_eq 5 (the `audio_process_drc_*` set is not referenced by this build).
- Invariants hold: `ns_process(ns,in,1,out)` at AI 0x170a9c, AO 0x1825d8, DMIC 0x18af90; `EnableNs` `sltiu 4`, rates, 80/160 samples; `aec_process` frame at `$sp+0x70` (AI 0x1706f4, DMIC 0x18b060); `hs_process` four arguments (AI 0x170634).
- **VOXA coupling:** `libimp` neither exports nor imports any `IMP_AI/AO_VOXA_*` (26 functions in `libaudio.so`, which needs `libvoxa.so`). It has **four weak undefined hooks** (`imp_voxa_provider_attach`, `imp_voxa_dump_enable`, `imp_voxa_dump_enable_pipeline`, `imp_voxa_tuning_control`) and exports 21 `imp_voxa_processor_*` functions forming an 80-byte ops table (`g_voxa_imp_ops`, 0x2284f4). `imp_voxa_processor_try_attach` (0x192fd0), called from `IMP_AI/AO/DMIC_EnableChn`, is a no-op when the provider hook is absent and otherwise hands the table over once. NEEDED: libpthread, libdl, libc only.
- **Fallback intact:** every `IMP_*_Enable{Aec,Ns,Agc,Hpf,Hs,Lpf,DrcAndEq}` still loads `libaudioProcess.so` itself (`dlopen(..., RTLD_LAZY)`); nothing there checks for VOXA.
- **Mutual exclusion is enforced in code, VOXA-side:** `imp_voxa_processor_ai_enable_duplex` (0x178dac) returns -1 silently if any of a set of per-device WebRTC enable words is nonzero (those set by `EnableAec`, `EnableAecRefFrame` and several undecoded words 0x1a8-0x1c0, 0x2c4); `_ai_record_thread` routes frames to the VOXA pointer (offset 0x2c4) when set, else runs the WebRTC chain. The reverse direction was not found.
- Sizes and hashes for later comparison: `libimp` glibc 2,538,908 B (sha256 `aa880b64…3496`), `libaudioProcess.so` glibc 413,960 B (`1b809384…7578`), uclibc 408,428 B (`9b1eee3d…2f2`). Whether `libaudioProcess.so` is byte-identical to SDK 2.0.0 cannot be determined without a 2.0.0 copy.

## 7. Consequences
- The 19 names are the floor (`scripts/check_abi.sh`); the 2.1.0 `libimp` also uses `lpf_*` and `drc_eq_*`, so the check should cover 27 (`test_harness_impact.md`).
- What OpenIMP does differently (NS/AGC capped at 16 kHz, mode 4, three-argument `hs_process`, own AEC) is a compatibility surface of its own: keep it working, derive contracts from the vendor binary.
- A v2 interface can live beside v1 under new names; OpenIMP can probe with `dlsym`; the vendor `libimp` never calls them.
- VOXA is a parallel stack, not a replacement of this ABI (`vendor/tassadar_2.1.0_audio_analysis.md`).

## 8. Open items
1. Reconcile the `hs_process` build list (18 listed, 19 in the architecture doc).
2. Decode `drc_eq_create` argument 3 and the `hs_create` arguments; read the HS, DRC and LPF contracts; re-read `drc_eq_set_config` (nine words) on 2.1.0.
3. What `frame[3]` of the AEC frame counts exactly (bytes per channel?) and whether stereo changes the call; the AEC has never run on a camera.
4. Trace the AO-side AGC path and `libimp`'s own HPF; decode the NULL-path default of `IMP_AI_Set_WebrtcProfileIni_Path`.
5. Re-check the invariants on the `libimp` Thingino ships, the other libc variants, T10, and `libimp.a`; map the per-device words 0x1a8-0x1c0.
6. The `agc_process` registers on builds older than 2.1.0.
