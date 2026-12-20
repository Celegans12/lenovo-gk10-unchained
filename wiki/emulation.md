# Offline emulation test bench

Status: working, [static] (emulation of the **original** app `firmware/GK10-Lite-98-app.bin` + captured mask ROM; no
device involved). Updated 2026-12-05.
Home: `research/full-decompile-20261204/emu/` — `GK10Emu.java` (bench), `GK10EmuScan.java` (static scan),
`run-emu.ps1` (runner), `tests/*.txt` (specs), `results/*.out.txt` (last run).

Purpose: run single firmware functions without the keyboard so a patch can be checked before flashing.
There is no pi32v2 emulator; the bench drives Ghidra 12.1.4's p-code emulator (`PcodeEmulator`) with our fixed JieLi
module, and itself implements the instruction constructs whose SLEIGH semantics are wrong (below).

## How to run

```powershell
cd research\full-decompile-20261204\emu      # from the project root
& .\run-emu.ps1 tests\battery.txt tests\libc.txt tests\functions.txt tests\semantics.txt tests\scan.txt
& .\run-emu.ps1 -Scan            # static scan -> results\static-scan.txt
```

About 1 minute for everything. The runner opens `GK10Full.gpr` with `-process GK10-Lite-98-app.bin -noanalysis -readOnly`
(same JAVA_HOME / profile as `run-ghidra.ps1`), so the project is never changed. Ghidra's own log goes to `%TEMP%`.
To test a **patched** image, rebuild a project from the patched app (copy of `run-ghidra.ps1` pointing at a different
project folder) and run the same specs against it.

## Spec format (`tests/*.txt`, `#` = comment)

| Line | Meaning |
|---|---|
| `test NAME` … `end` | one test; each test starts from a fresh machine (flash, ROM, RAM = .data image + zero .bss) |
| `call FUNC r0=.. r1=..` | run FUNC (name, `name+off` or `0x…`) with argument registers; several calls run in sequence on the same state |
| `mem ADDR HEX…` / `memw ADDR V32…` | preset bytes / little-endian words; after a `call` line they apply before the next call |
| `mmio ADDR V[,V2,…]` | values returned by successive reads of a peripheral register (last repeats) |
| `stub FUNC [ret=V] [dump=rN:LEN]` | don't run FUNC: log r0–r3 (+ buffer dump), return V (default 0). Before the first `test` = for all tests |
| `expect r0=V`, `expectmem ADDR HEX` | checked at the end of the test (fixed mode counts; raw mode is reported) |
| `dump ADDR LEN` | print memory at the end; `trace` = instruction trace with registers; `maxsteps N` (default 200000) |
| `crcmodel` | model the CRC peripheral (`JL_CRC_REG` 0x1E3504 / `JL_CRC_FIFO` 0x1E3500 as CRC-16/XMODEM) |
| `mode fixed\|raw\|both` | default `both`: runs bench semantics and raw Ghidra semantics and reports any difference |

Machine model: `sp` = 0x2B000 (bench stack 0x29000–0x2B000, its writes are summarised separately), `rets` = sentinel
0x0FFFFFF0 (run stops when reached), scratch buffers at 0x28000+. RAM stores are mirrored into the 0x2000000 code view.
MMIO (0x100000–0x1FFFFF) reads return the preset/last written value (0 by default); all accesses are logged with PC.
Unknown userops (`CoreSynchronize`, `DisableInterrupts`, …) are no-ops and listed. Output per test: return value,
stub calls, MMIO log, coalesced RAM writes outside the stack (with symbol names), corrections applied, expectations.

## What the bench corrects ("fixed" mode) — SLEIGH semantic bugs found

All four are invisible to the existing objdump checks (decode and operands are right; the p-code meaning is not).
Proven by emulation against known results (memcpy/memset/copy loops) and by compiler-generated code that only makes
sense one way.

| # | Construct | Example (address: bytes) | Hardware / expected | Ghidra emulates | Scope (`static-scan.txt`) |
|---|---|---|---|---|---|
| 1 | parallel pair `X #` + `Y` | `0x2001DAC: 74 F1 78 04 30 60` = `r4 = r0 & 0x7FFFFFF #` ‖ `r0 = [r3+0]` (jiffies_half_msec) | X reads r0 **before** Y loads it: `(jiffies & 0x7FFFFFF)*20 + …` → 2010 for jiffies 100, CNT/PRD 500/1000 | `delayslot(1)` runs Y first, X sees the new r0 (`prev_half_msec`): returns 10 | 1,311 pairs; 24 where X reads a register Y writes (e.g. `kb_process_keys` 0x1E1C746 `21 D8 02 29`, `usb_setup_hook`, `otp_api_verify`, `__muldf3`, ROM memmove `0x1100A6 A6 F1 20 44 14 07`); 0 write-write, 0 with control flow in Y. Site count reconciled with `parallel-hazards.tsv` (22 in flash/RAM code, 24 incl. ROM copies): [jieli-isa.md](jieli-isa.md#semantics-found-by-running-code-emulator-bench-2026-12-05) |
| 2 | `if (…) { … }` slot count | ROM memset `0x2110126: 33 EA 03 40 \| F2 F0 01 20 \| B1 07 \| F7 99` (`if ((r3&3)!=0) { r2-=1 # ‖ b[r3++]=r1; goto top }`) | a parallel pair is **one** slot, so the 2-slot block includes the `goto` | counts the pair as 2 instructions: `goto` falls outside, unaligned memset loops forever (5,000-step cut-off) | 747 if-blocks, **1** with a pair (this ROM memset; it is called by `memset` 0x21127B4, 38 callers) |
| 3 | `rep N, rX` (register count) | ROM `0x11013C: 04 03 B1 05` (`rep 2,r4 { [r3++=4] = r1 }`), app `reset_entry 0x1E00148: 12 03 03 05 93 05` | repeat the block rX times, rX counts down to 0; rX = 0 skips it (ROM memcpy tail `rep 4,r2` has no loop-back) | before 2026-12-05: **could not run** ("Could not find cached delayslot parser context"), statically the body ran once, also for rX = 0. **SLEIGH fixed 2026-12-05** (`pi32v2_ins_gk10.sinc`: count, skip on 0, loop-back via the same block context as #4): decompile now right; Ghidra's emulator still drops the loop-back like #4 (raw `libc.txt` cases fail) | 24 (ROM memcpy/memmove/memset, `reset_entry`, `vcopy_`, `sys_mmu_pages_move`, `__BT_UPDATA_JUMP`) |
| 4 | `rep #N, #K` (immediate) | `get_ldo_trim_res 0x1E00FF0: 10 88 12 07 82 07` (`rep 4 9 { r2=b[r1++]; b[r0++]=r2 }`) | 9 iterations (9 bytes copied) | the loop-back is a context commit at the block end (`globalset(repblock_endaddr)`), which `PcodeThread` drops ("Context applied somewhere other than the counter"): 1 byte copied | 293 (decompile is fine: the static disassembler honours the commit) |

Bench-side issue also found: `PcodeThread.overrideContextWithDefault()` does nothing for this language (the pspec has no
context defaults), so stale `ifblock`/`thenbranch` context leaked into later instructions until the bench switched to an
explicit all-zero context. Raw mode still shows Ghidra's behaviour.

**Decompile impact of #1** [static]: the decompiler uses the same wrong order, so the hazard pairs decompile wrongly,
e.g. `jiffies_half_msec` shows `(prev_half_msec & 0x7ffffff) * 0x14` (should be `jiffies`), and the `kb_process_keys`
sum at 0x1E1C746 drops `[sp+0x14]` and adds `[sp+0x24]` twice. Fix in the SLEIGH (not done): for `prefix=6` and the
group-7 parallel form, compute X's inputs into temporaries before `delayslot(1)` (or run X first into temporaries and
commit after Y). #2 needs the then/else counters to treat a parallel X+Y as one slot. #3 is fixed in the SLEIGH
(2026-12-05); #3/#4 still need the bench's loop model for emulation (counter in rX or K, loop-back after the last
block byte), because `PcodeThread` drops the block-end context commit.

## Validation (2026-12-05, all in `results/`; 45 expectations, 45 pass in fixed mode)

| Spec | Tests | Result |
|---|---|---|
| `battery.txt` — `bat_report_level` 0x1E19BF8, original firmware | 91 (BLE) → **90** and report `AA 55 CC 33 0E 5A 00` to `hid_ble_notify_report(3, buf, 0x14)`; 100 (USB, arg 1) → 100, `hid_vendor_tx_data(0, buf, 0x40)` with `… 0E 64 03`; 55 → **60**; 81 → 90; 80 → 80; 10 → 10; 1 → 10; report hold-off (`0x7606` ≠ 0) → unchanged | pass. Rounding is **up** to the next 10 (55 → 60, not 50); only 81–99 → 90 is the bug. Decompile agrees. Raw mode cannot finish (memset `rep`) |
| `libc.txt` — ROM `memset`/`memcpy` (memmove) via stubs 0x21127B4/0x21127A8 | aligned/unaligned/zero-length memset; aligned, src-unaligned, dst-unaligned memcpy; overlapping backward copies (aligned and unaligned) | all pass; raw fails every case except length 0 |
| `functions.txt` | `lib_crc16_ccitt_nibble` 0x1E08F96 vs Python `crc_hqx` ("123456789" → 0x31C3, init 0xFFFF → 0x29B1, 37 random bytes init 0x1D0F → 0x4051); `CRC16` 0x1E166E6 (hardware CRC, `crcmodel`, mutex stubbed) → 0x31C3 / 0xB65B; `kb_set_key_bit`/`kb_clear_key_bit` on `g_kb_matrix_bitmap` (HID 04/29/E9/39/65, table-0 key ignored); FreeRTOS `vListInitialise`, `vListInsertEnd` ×2, `vListInsert` (sorted), `uxListRemove` → full list/item layouts and return 2 | all pass, raw = fixed |
| `semantics.txt` | one test per bug above (#4 `get_ldo_trim_res`, #1 `jiffies_half_msec`, #2 memset), plus `bat_report_level` with memset stubbed so raw can run its if-blocks | pass; raw differs exactly where predicted |
| `scan.txt` (optional item) — `kb_debounce_scan_row` 0x1E196F6, one matrix row per call | key at matrix position 1 (HID 04), presets press threshold `0x75B2` = 3 and `g_kb_debounce_latch_val` `0x75B3` = 0x8C (a test value: the firmware sets 2l = 2/4/6 from command `0D`, see [subsystems/keyboard.md](subsystems/keyboard.md#scan); 0x8C makes the release finish after 4 scans instead of 17): 3 scans → not set (counter 3); 4th scan → bit set, counter = 0x8C; 4 released scans → bit cleared, counter 0x90, `g_kb_key_released` = 1 | pass, raw = fixed |

No mismatch between emulation and the decompile was found except the parallel-pair cases (#1), which are the decompile's
error, not the emulation's.

## Limits

- Not a system emulator: no interrupts, tasks, timers or scheduler; peripherals are plain memory unless modelled
  (only the CRC unit is). Functions that poll a status bit need `mmio` sequences or a stub.
- Calls into code that cannot run usefully (OS waits, radio, flash) must be stubbed by name; unknown userops are no-ops.
- Fixed-mode rules are the bench's model of the hardware, inferred from code (memcpy/memset results, compiler patterns),
  not from JieLi documentation: rep count limits/interrupt behaviour, a `rep` inside an if-slot, branches out of a rep
  block and pairs whose X branches are not modelled (logged when seen). X of a pair is executed from its non-parallel
  encoding at scratch address 0x2F000, so a PC-relative X would be wrong (none seen).
- Remaining unchecked semantics: `trigger`, `swi`/`rti`, 64-bit multiply/divide and DSP ops were not exercised.
- The RAM-code view (0x2000000+) is refreshed only by stores the emulated code makes.

Related: [decompile.md](decompile.md) (project, verification), [jieli-isa.md](jieli-isa.md) (encodings),
[patching-guide.md](patching-guide.md) (how a patch is built; run the bench on it before any flash).
