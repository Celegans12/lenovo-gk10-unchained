# Reverse-engineering approach (research 2026-12-04)

Status: research 2026-12-04; steps 1 and 3 done the same day (see "Results so far"). Updated 2026-12-05. Counts in the
result sections below are snapshots of the day; current counts: [decompile.md](decompile.md).

## Results so far (2026-12-04)
- Downloaded (user approved) BR23 libs, linker files and headers from `fw-AC63_BT_SDK` tag v2.4.0 (commit 0438c86a) and
  the libs/linker files from v2.3.0 (commit 97114708) into `research/sdk-ac63/<tag>/` (with `SOURCE.txt`, `SHA256SUMS`).
- **No public build matches exactly**: firmware has `BTCTRLER-@20241025-$ef94fac` / `UPDATE-@20231222-$330d72d`;
  v2.3.0 libs are `@20240331`, v2.4.0 libs `@20241231` (btctrler, btstack, update). The repo has no commit in between.
- **The `.a` libraries are LLVM bitcode, not machine code** (`BC C0 DE`; producer "clang version 4.0.1", target pi32v2);
  only 1–2 objects per library are real ELF (assembly, no sized symbols). So byte matching needs the bitcode compiled to
  pi32v2 first (JieLi toolchain), or IR-level matching (function names, callees, constants) via an LLVM bitcode reader.
- Applied: 602 register names from `br23.h`/`csfr.h` (`naming/sdk-sfr.tsv`, generator `sdkmatch/sfr_from_headers.py`),
  two new volatile blocks in the memory map (`sfr_hs` `0x1F0000`, `csfr` `0x100000`), boot-ROM symbols from
  `maskrom_stubs.ld` (`naming/sdk-rom.tsv` + overrides). Corrections: ROM `sfc_resume` (was guessed `sfc_enable`),
  `nvram_set_boot_state` (was `set_boot_magic`; current names: [boot-and-recovery.md](boot-and-recovery.md) §1 step 3); `0x10F1A8` = `q32DSP_IPMASK`; `0x100300` = `JL_MMU_CON`.

## What others have done with pi32v2 / JieLi SDK firmware

- **Quarkslab (Damien Cauquil), blog post 2026-03-12** ("Nerd Life weeks firmware teardown",
  https://blog.quarkslab.com/nerd-life-weeks-firmware-teardown-we-were-right.html) and the SSTIC 2026 paper
  "Rétro-ingénierie de micrologiciel pi32v2" (French PDF on sstic.org; not yet read, text extraction needed).
  - Improved Ghidra processor: https://github.com/quarkslab/ghidra-jieli (fork of kagaimiq/ghidra-jieli; pushed
    2026-03-09, ~85 KB). Keeps mnemonic syntax; "some semantics may be wrong". Our installed module is probably the
    kagaimiq original (unverified); we've since fixed it ourselves ([jieli-isa.md](jieli-isa.md)). Worth diffing to
    pick up anything they got right that we haven't touched (e.g. `rep` loops, parallel instructions, calling convention).
  - Function names: they built a JieLi SDK sample (AC630N), kept the linked `sdk.elf` with symbols, built a Ghidra
    **Function ID database** from it and applied it to the app → many SDK functions auto-named.
- **Faraday Security**: `infobyte/isa_recovery` (AI pipeline that generates a SLEIGH spec from objdump output);
  research proof of concept. Not needed now that our spec is verified.
- **kagaimiq/jielie** (https://kagaimiq.github.io/jielie/): CPU notes (pi32v2: ELF machine 0xF1, r0–r15, pairs,
  sr0 reti, sr1 rete, sr2 retx, sr3 rets, sr5 psr, sr11 icfg, sr12 usp, sr13 ssp, sr14 sp, sr15 pc), firmware formats
  (`datafmt/newfw.html`), chips/peripherals pages not yet read.

## JieLi's official SDK (the big lever)

`Jieli-Tech/fw-AC63_BT_SDK` (GitHub/Gitee, Apache-2.0). Tags: v2.3.0 (2024-04-07), **v2.4.0 (2025-01-13)**,
`ac63_patch_release_20250224` (2025-03-18). Our firmware's controller string is `BTCTRLER-@20241025-$ef94fac`, which falls
between v2.3.0 and v2.4.0. Check which tag's `btctrler.a` contains that exact string.

For BR23 it ships:
- `cpu/br23/liba/*.a`: precompiled libraries, including `btctrler.a` (5.4 MB), `btstack.a` (2.9 MB), `system.a` (1.9 MB),
  `cpu.a` (1.5 MB), `update.a`, `rcsp_stack.a`, `crypto_toolbox_Osize.a`, `math.a`, `agreement.a`. If, as expected,
  these are unstripped ELF relocatable objects (machine 0xF1), every library function in our firmware can be matched
  **byte-exactly** (mask the relocated bytes) and given its real SDK name. The firmware's controller, host stack, system,
  update and crypto code (most of `0x1E00120`–`0x1E16000` and `0x1E22000`+) comes from these.
- `cpu/br23/maskrom_stubs.ld`: names of boot-ROM functions at their ROM addresses.
- `cpu/br23/sdk_ld.c`: linker script (code0 `0x1E00120`, ram0 `0x0`–`0x2BF00`, ram1 `0x2C000`–`0x2FF80`,
  ISR table `0x2BF00`, update area `0x2FF80`, psram `0x800000`). This matches our memory map and refines it (RAM ends at
  `0x2FF80`, not `0x30000`).
- `include_lib/driver/cpu/br23/asm/` (35 headers, 160 KB: `br23.h`, `csfr.h`, `gpio.h`, `usb.h`, `uart.h`…): register
  names for the `0x1E0000` peripheral block and the struct layouts of each peripheral.
- `apps/hid` (already in `research/battery-debug-20261020/official-sdk/`): the app-side source the keyboard app was built
  from, with OEM changes. Use it to name and type the app layer.

## Plan

1. Download the BR23 libs, linker files and headers for the tag matching `BTCTRLER-@20241025` (and the neighbour tag if
   needed), plus `quarkslab/ghidra-jieli`. Store under `research/sdk-ac63/<tag>/`. (Needs the user's OK.)
2. Write an `.a`/ELF parser (Python, no toolchain needed) → per-function bytes + relocation masks → exact matcher against
   the app (and RAM/ROM views). Produce `naming/sdk-exact.tsv` (confidence high, evidence = library/object name).
   SDK names override our guessed names where they differ (keep ours as comments).
3. Import `maskrom_stubs.ld` names for ROM functions; import SFR names from `br23.h`/`csfr.h` as labels on the `sfr` block.
4. Use the SDK headers (`include_lib/*`) to define structs for the busiest state blocks, and the `apps/hid` sources to
   name the app layer.
5. Re-verify (all four checks in [decompile.md](decompile.md)), rebuild, update the wiki.

## Results: SDK-based naming (2026-12-05)

**A. Reading the bitcode** (llvmlite 0.50 / LLVM 22 in `sdkmatch/.venv-llvm`; reads JieLi's clang-4.0.1 bitcode fine,
debug info included: source files, lines, struct types, static function names). `sdkmatch/ir_extract.py` →
`ir-<tag>.json` (~6,700 functions per version: name, lib, object, section, calls, constants, strings). IR-level
matching (`match.py`, `match2.py`) reached ~83% precision on held-out anchors but low coverage, because full-LTO
inlining and reordering hide the structure. Kept only as a cross-check (`sdkmatch/deferred-renames.tsv`).

**B. Compiling the bitcode** with JieLi's own toolchain (Linux build 20260730.1, 26 MB, run under WSL Ubuntu, unpacked
to `tools/jieli-toolchain-linux/`; `pi32v2/bin/clang` = clang 4.0.1). `sdkcompile/build.sh` compiles every module with
the firmware's options from the SDK Makefile (`-target pi32v2 -mcpu=r3 -Oz`, `-inline-threshold=5`, `-enable-ipra`,
`-pi32v2-enable-rep-memop`, …). Result: the compiled code is the same machine code as the firmware's for most
library functions (e.g. `vListInitialise` byte-identical at RAM `0x3154`).
- `sdkmatch/exact.py`: relocation-masked byte search of every compiled function in the app image → 177 unique
  exact matches applied (+ identical-code/multi-site ones for unnamed functions); 23 matches were at addresses Ghidra had
  not made functions, now seeded.
- `sdkmatch/fuzzy.py`: for the rest, similarity of normalised instruction sequences (shape + constant-keeping form, both
  must agree), candidates from the SDK object files of neighbouring matched functions (the linker keeps each object's
  functions together) plus a global pass for large functions → 161 more (≥ 0.95 high, ≥ 0.85 medium).
- `sdkmatch/write_names.py` writes `naming/sdk-exact.tsv` / `sdk-fuzzy.tsv`; the merge ranks sdk-exact above every other
  source and sdk-fuzzy above guesses. 315 guessed names were replaced by real SDK names (old name kept in the evidence).
- Not reproduced exactly: functions changed between the public SDK builds and the firmware's (2024-10-25 controller),
  functions affected by whole-program LTO (cross-module inlining, IPRA), and the OEM app code (not in the SDK).

Possible next steps: a closer LTO reproduction (link all library bitcode + stubs through `lto-wrapper` with the
Makefile's plugin options) for more exact matches; use the IR's struct types and the SDK app sources (`apps/hid`) to
type and name the app layer.

## Results: full-LTO reproduction (2026-12-05)

`sdklto/link.sh` links the nine SDK libraries through JieLi's GNU ld 2.26 + `LLVMgold.so` with every plugin option from the
SDK Makefile (adds `-global-merge-on-const`, `-inline-max-allocated-size=32`, `-inline-normal-into-special-section`,
`-mattr=+fprev1`, `-dont-used-symbol-list=…`), `--noinhibit-exec` for the missing app symbols (809 undefined), and
`save-temps`, which leaves the whole-program object `out.elf.o` with symbols and relocations. LTO drops or inlines
anything not referenced from outside, so the app's references are approximated with `-u` roots:
- `roots.args`: SDK functions already found as standalone functions in the firmware + `sdfile_vfs_ops`, `sbc_hwaccel`
  (from `sdk_used_list.c`) → 1,232 functions, 201 unique exact matches (78 not found per-module);
- `roots-allext.args` (`link-var.sh`, VARIANT=-allext): every non-static SDK function → 6,473 functions, 25 more.
Combined `sdkmatch/exact-all.tsv`: **279 unique byte-exact** (+101 identical-code, 25 multi-site); fuzzy pass with the
LTO code as extra variants: 146 more. Snapshot at that step (**superseded** by the SDK app build below): 425 functions
with real SDK names (was 338), 1,279 / 1,359 functions named.
Remaining non-SDK names are the OEM app layer and library code that changed between the public builds and the firmware's.

## Results: SDK app build, prototypes, typed globals (2026-12-05)

- Sparse checkout of the SDK sources (tag v2.4.0, apps/include_lib/cpu/br23, 63 MB) in `research/sdk-ac63/src-v2.4.0/`,
  configured as **AC6351D keyboard board + `CONFIG_APP_STANDARD_KEYBOARD`** (matches the firmware strings
  `standard_keyboard` / `app_stdkb_deal`; edits in `apps/hid/board/br23/board_config.h`, `apps/hid/include/app_config.h`;
  empty stand-in archives for the audio libraries). `make TOOL_DIR=…/pi32v2/bin` in WSL builds a complete `sdk.elf` with
  DWARF (the post-build packaging step fails; not needed). Copies in `research/full-decompile-20261204/sdkapp/v2.4.0/`.
- Exact matching against its LTO object: 385 unique, 162 new → combined 436 unique exact hits (`sdkmatch/combine_exact.py`);
  after filtering, `naming/sdk-exact.tsv` has **434** rows. Total SDK-named functions **580** (434 exact + 146
  similarity); 1,309 / 1,373 functions named at that point (later passes: [decompile.md](decompile.md)).
- **The OEM app layer is not the SDK's standard-keyboard app**: of 177 firmware app-range functions only ~6 resemble SDK
  app functions (`sdkmatch/app_match.py`, `app-pairs.tsv`). Lenovo/Shinetek wrote their own matrix scan, 2.4G, lighting,
  display and vendor protocol; names there stay evidence-based guesses (`naming/sdk-app.tsv` has the 2 clear matches).
- **Prototypes**: `sdk.elf` imported into a separate Ghidra project (`sdkapp/GK10Sdk.gpr`) with a new DWARF register map
  for pi32v2 (`pi32v2.dwarf`: DWARF 0–15 = r0–r15, 16 = sp/CFA, 17 = rets); `scripts/GK10SdkTypesExport.java` writes
  `sdkapp/sdk-types.gdt` (4,605 types, 1,823 function definitions) and `sdk-global-types.tsv`;
  `scripts/GK10ApplyTypes.java` (runs in `run-ghidra.ps1`) applied 625 prototypes and 56 global types at that point (current counts: [decompile.md](decompile.md)).
- **Globals**: `sdkmatch/globals.py` reads the address relocations of byte-exact SDK functions and the addresses the
  firmware's identical instructions hold → 110 SDK global names (`naming/sdk-globals.tsv`), e.g. `CurrentTCB` `0x3F3C`,
  `irq_lock_cnt` `0x73E8`, `jiffies` `0x4400`, `timer_head` `0x4404`, `sm_global_info` `0x3964`.
