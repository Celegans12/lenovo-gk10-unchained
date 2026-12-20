# JieLi pi32v2 instruction notes

Status: verified against every occurrence in this firmware (JieLi llvm-objdump as reference). Updated 2026-12-05.
Rules live in `tools/ghidra-12.1.4/.../Processors/JieLi/data/languages/pi32v2_ins_gk10.sinc` (copy in
`research/full-decompile-20261204/sleigh-modified/`); verifiers in `research/full-decompile-20261204/sleigh-work/`.

Notation: `w1`, `w2`, `w3` = 16-bit little-endian halfwords of the instruction. 32/48-bit instructions
have `w1 >> 13 == 7` ("group 7").

## Encoding layout facts

- **Bit 12 of w1 matters.** With bit 11 = 1: bit 12 = 0 is an ordinary instruction, bit 12 = 1 is
  (almost always) a compare-and-branch (`0xF8xx`–`0xFFxx`). With bit 11 = 0, bit 12 = 1 marks a *parallel*
  instruction (objdump prints `#`). The original Ghidra module ignored bit 12 in ~60 rules, which made
  ~300 6-byte branches decode as 4-byte `or`/`ldw`/`sdw`. All bit-11 rules now require `ins1112=1`.
- Register fields in w2: `A` = bits 12–15, `C` = 8–11, `B` = 4–7, `L` = 0–3.
- **9-bit memory offsets**: `(w1 bit0 << 8) | (C << 4) | L`. For byte accesses `w1 bit0` is the sign
  (range −256..255). Halfword `[rB + off]` offsets are 10-bit signed with w1 bits 0–1 as bits 8–9 and
  w1 bit 2 = signed-load flag; halfword pre-increment uses bit 16 (w2 bit 0) as store flag and is unsigned.
- **16-bit constant loads (`rA = imm16`) sign-extend** (`0xFC00` = −1024).
- **Packed 12-bit constants** (`and`, `or`, `if`, stores): `C`=0 → `0x000000XX`; 1 → `0x00XX00XX`;
  2 → `0xXX00XX00` (inferred, unseen); 3 → `0xXXXXXXXX`; `C>=4` → `(0x80|x7) << (8*(4-k)) >> s`
  (shifted single run of bits).
- **Condition codes** (shared by `if` blocks and all compare-branches):
  `0 ==`, `1 !=`, `2 >=u`, `3 <u`, `8 >u`, `9 <=u`, `a >=s`, `b <s`, `c >s`, `d <=s`.
  Constants are sign-extended for `==`, `!=` and the signed compares, zero-extended for unsigned ones.
- **`if` blocks** (`if (…) { … } else { … }`, w1 bits 4–11 = `0xFT`): F = 8 (==/!=), 9 (>=/< u), C (>/<= u),
  D (>=/< s), E (>/<= s); T bit 3 picks the second operator; T low bits 1 = register (C field), 2 = packed,
  3 = 12-bit constant. `0xA1/0xA2/0xA3` are bit tests. w2 bits 12–15 = then/else counts.
- **4-byte compare-branch**: w1 bits 7–12 = `0x30|cond` (constant: `w1[4:6] << 7 | w2[9:15]`, 10 bits) or
  `0x10|cond` with `w1[4:6] = 0` (register: `w2[12:15] op w1[0:3]`); w2 bits 0–8 = signed halfword offset.
  `w1 = 0xE85r` is a bit-test branch: w2 bit 9 = jump-if-set, bits 11–15 = bit number.
- **6-byte compare-branch**: `w1 = 0xFF00 | packed<<5 | cond` (constant in w2: 12-bit or packed),
  `0xFF40 | cond` (register in w2 C field); w3 = signed halfword offset.
- `add rA, rB, #imm14`: w1 bits 4–5 are the top bits of a 14-bit signed constant (opcode `0x10..0x13`).
- 64-bit pairs print as `r1_r0` (high_low). Pair shift `w1 = 0xE1D0` (by constant: w2 bits 10–11 = 0 `<<`,
  2 `>>`, 3 `>>>`) and `0xE1D8` (by register). `0xE1F6` = 64/32 unsigned divide. `0xE1F8` multiply:
  w2 bit 12 = 0 unsigned, 1 signed.
- 16-bit `0x33xx`-family (`ins0712=0x33`): bit 3 = 0 is `rA &= rB`, bit 3 = 1 is `rA = ~rB`.
- 16-bit push `0x046X`: pushes r3 down to rX (X = 0 allowed).

## Bugs fixed in the original Ghidra JieLi module (summary)

Wrong values: byte offset field (781 places), sign of 16-bit constants (104), scaled index
`(b+c)<<n` vs `b+(c<<n)`, 64-bit `<<`/`>>` swapped, `ldw/sdw`, `lw/sw [sp+off]`, `add` 0x13 sign,
packed constants. Wrong control flow: `jbe` tested `>=`, bit-test branches (390), register-compare branches,
6-byte branches swallowed by `or`. Wrong operation: 16-bit `and`/`not` swapped (101), `mul` signedness.
Missing: pre/post-increment byte/half loads/stores, many `if` forms, 64-bit shifts/divide, `smax/umax`,
`sp += imm13`, `trigger`, memory `^=`/`>>=`. Full list: `research/full-decompile-20261204/README.md`.

## Calling convention and DWARF numbering (2026-12-05)
- Arguments r0–r3, then stack; return in r0, 64-bit in r1:r0 (r1 high); r4–r15 callee-saved; return address `rets`
  [module convention, consistent with the applied SDK prototypes (count: [decompile.md](decompile.md)) and the objdump pair naming; not separately proven].
- DWARF register numbers [from the SDK build's .debug_frame]: 0–15 = r0–r15, 16 = sp (CFA register), 17 = rets (return-address column). Mapping file
  `pi32v2.dwarf` added to the JieLi module (registered in `JieLi.ldefs`); `pi32.cspec` 64-bit return join fixed to
  high-word-first. Copies in `research/full-decompile-20261204/sleigh-modified/`.
- Halfword post-increment (`w1 = 0xEDD0|s`, `0xEDD4|s` sign-extending): w2 bit 0 = store, step =
  `(w1 bit0 << 8) | (w2[8:11] << 4) | (w2[1:3] << 1)`; the original rules treated every instance as a load (found
  2026-12-05 when the checks were extended to RAM-resident code; 21/21 verified).
- **Semantics (not encodings) still wrong in the module** [static + emulation, 2026-12-05]: a parallel pair `X #` + `Y`
  reads registers from before the pair but the SLEIGH runs Y first; hardware counts a pair as one `if`-block slot, the
  SLEIGH as two. (`rep N, rX` was also wrong and is fixed, see below; `rep #N,#K` decodes and decompiles correctly,
  only Ghidra's emulator drops its loop-back.) Details and examples: [emulation.md](emulation.md).


## Semantics found by running code (emulator bench, 2026-12-05)

Bench and method: [emulation.md](emulation.md).

- **Parallel pairs `X # Y` execute simultaneously**: both read the old register values. Proof: at app `0xF6`
  `r1 = r3 & 0xF # r4 = [r1+0]` right after r1 = `0x1E0200` only makes sense if Y uses the old r1; 316 pairs rely on
  this. Ghidra models a pair as "Y (delay slot) then X", which is exact except where Y overwrites a register X reads:
  **22 sites in flash/RAM code (24 including ROM copies)** decompile with the new value in X. The 22 are listed in
  `research/full-decompile-20261204/sleigh-work/parallel-hazards.tsv` (e.g. `hci_event_handler` `0x1E0A204`,
  `usb_setup_hook` `0x1E144DA`, `task_rcsp` `0x1E15B5A`, `jiffies_half_msec` `0x2001DAC`). The emulator's static scan
  (`emu/results/static-scan.txt`) reports 24: 16 of those flash/RAM sites plus 8 in the ROM `memmove` copies
  (`0x1100A6…`, `0x21100A6…`); it does not list 6 flash sites the tsv has (`0x1E07E78`, `0x1E07ECC`, `0x1E08052`,
  `0x1E08898`, `0x1E11E52`, `0x1E23F92`). Not fixed in SLEIGH (an exact model would clutter every pair);
  read those spots in the disassembly.
- **`rep nwords, rX`** repeats the body rX times (skipped when 0) and leaves rX = 0; the compiler adds an
  `if (rX > 0) goto` resume path after it. Fixed in `pi32v2_ins_gk10.sinc` on 2026-12-05 (old rule ran the body once).
  `reset_entry` now decompiles as the real `.bss`-zero and `.data`-copy loops.
- **if-blocks count a parallel pair as one slot** (only case: ROM `memset` `0x2110126`); not fixed in SLEIGH,
  modelled in the emulator.
- Ghidra's emulator needs an all-zero context per instruction for this language (`overrideContextWithDefault` is a
  no-op here); handled in the bench.
