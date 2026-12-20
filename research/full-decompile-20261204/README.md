# Full Ghidra decompile of the GK10 Lite 98 firmware (2026-12-04)

Input: the original, unpatched `firmware/GK10-Lite-98-app.bin`
(SHA-256 `68084a74…5d2d5275`) plus the captured mask ROM
`firmware/GK10-Lite-98-mask-rom-110000-1127FF.bin`. Nothing was sent to the keyboard.

Replaces the 2026-10-20 battery-only pass in `../battery-debug-20261020/`, which
loaded the image at address 0 and found 110 functions.

## Result

| | 2026-10-20 pass | This pass |
|---|---|---|
| Load address | 0 (wrong) | `0x1E00120` (runtime) |
| Functions | 110 | 1,373 (incl. RAM-resident and ROM code); 1,309 named (98% of code bytes), 580 with real JieLi SDK names (434 byte-exact), 625 with SDK prototypes |
| Flash bytes recognised as code | — | 150,690 of the 165,628-byte code area (~91%) |
| Calls to unknown addresses | many | 0 |

- `output/GK10-Lite-98-app.decompiled.c`: pseudo-C for every function (1.3 MB). For reading only; it does not compile back into firmware.
- `output/functions.tsv`: entry, name, size, caller/callee counts.
- `GK10Full.gpr`: the Ghidra project. Open it in `tools/ghidra-12.1.4` to browse, rename and comment.
- `run-ghidra.ps1`: rebuilds everything in about a minute and applies `naming/names.tsv`. It overwrites the project, so add names to the `naming/*.tsv` files, not in the GUI.

Check: `bat_report_level` (`0x1E19BF8`, file offset `0x19AD8`) decompiles into the exact
battery-rounding bug from `../battery-debug-20261020/ROOT-CAUSE.md`. The level lives
in RAM byte `0x4340`. 81–99 becomes 90, which is written back to it before the `AA 55 CC 33 0E <level>` report.

## Memory map (from the startup code at `0x1E00120`)

| Range | Block | Source |
|---|---|---|
| `0x1E00120`–`0x1E2CD4B` | `flash_code0` | app image, executed in place (BR23 `code0`) |
| `0x0`–`0x2FFFF` | `ram0` | `.data` = 0x4508 bytes copied from flash `0x1E2881C`; `.bss` zeroed `0x5240`–`0xB167`; initial sp `0x51F0`. The 0x30000 size is a generous guess |
| `0x2000000`–`0x202FFFF` | `ram0_ibus` | instruction-bus mirror of RAM: code copied into RAM is called here (e.g. `0x20000E2` = RAM `0xE2`) |
| `0x110000`–`0x1127FF` | `mask_rom` | captured ROM dump |
| `0x2110000`–`0x21127FF` | `mask_rom_ibus` | instruction-bus mirror of the ROM (`0x21127A8`… are ROM call stubs) |
| `0x1E0000`–`0x1EFFFF` | `sfr` | hardware registers, marked volatile (timer at `0x1E0700`, GPIO-like `0x1E0200`, `0x1E5100`) |

Function starts were seeded (`scripts/seeds.txt`, 724 entries) from the linear objdump in
`../battery-debug-20261020/GK10-Lite-98-app.disasm.txt`. The seeds are call targets (`target = addr + insn_len + offset`)
and code pointers in immediates or data words, kept only where the target starts with a register push or is
called more than once.

## JieLi SLEIGH fixes (2026-12-04, second pass)

The JieLi pi32v2 language in `tools/ghidra-12.1.4/.../Processors/JieLi` was patched. The originals are in `sleigh-original/`,
the patched copies in `sleigh-modified/` (re-copy them if Ghidra is reinstalled), and the diff is in `sleigh-work/jieli-pi32v2-gk10.diff`.
Most changes are in the new `pi32v2_ins_gk10.sinc`, and each replaced older rule is marked `[GK10 2026-12-04]`.
Each encoding was worked out from, and checked against, every occurrence in the JieLi objdump listing
(`sleigh-work/memverify.py`, `arverify.py`, `ifscan.py`, `brverify.py`, `br4verify.py`).

Added (previously undecodable):
- byte/halfword pre-increment loads and stores, post-increment byte loads, and negative byte offsets
- all `if`/`ifs` block forms (register, packed-constant and 12-bit-constant variants of `== != < >= > <=`, signed and unsigned)
- 64-bit pair shifts by constant or register (`<<`, `>>`, `>>>`), 64/32 unsigned divide
- `smax`/`umax`, `sp += imm13`, `trigger`, `[rA+off] ^= rB`, `[rA+off] >>= n`, push `{r3-r0}`

Corrected (previously decoded, but to wrong values):
- `b[rB+off]` loads read the offset as `C<<8|L` instead of `C<<4|L` (781 places); signed byte loads moved the base pointer;
  post-increment signed loads read from the wrong address; byte stores only allowed r0–r7
- 16-bit constant loads zero-extended instead of sign-extending (104 places, e.g. `0xFC00` is -1024)
- scaled-index load/stores computed `(rB+rC)<<n` instead of `rB+(rC<<n)`; scaled halfword loads dropped the `<<1`
- the 64-bit pair shift `<<` and `>>` were swapped
- `ldw`/`sdw` offsets, `lw`/`sw [sp+off]` offsets, halfword offset sign, `add` with opcode 0x13 (−4096..−1),
  stores of packed constants, `and` with packed masks, and packed-constant type 1 (`0x00XX00XX`). Type 2 (`0xXX00XX00`)
  is inferred: no instance was seen.
- all compare-and-branch instructions (third pass, during naming): the add-on's 4-byte `or [rA+off], packed` and
  64-bit/stack load-store rules ignored bit 12 and swallowed the 6-byte compare-branches (~300 places, which also
  shifted the following instruction). `jbe` tested `>=`. `==`/`!=` constants were unsigned. Register compares used the wrong
  register field. The bit-test branch treated its encoded bit number as a mask and ignored its polarity (390 places).
  All 4- and 6-byte forms were regenerated from one verified condition table.
- 16-bit `and`/`not` were swapped (101 places); 64-bit `mul` had signed and unsigned swapped; labels of a few
  correct rules were misleading (`lsl` that shifts right, `lb.z` that sign-extends, `sw` that loads).

Checks against JieLi's own objdump, all in `sleigh-work/`:
- alignment: 51,189 of 51,190 Ghidra instructions start where the objdump starts one and have the same length.
- `crosscheck.py`: registers and constants of every non-branch instruction. 0 mismatches; 4 display-only differences
  (`[r0 --= 4]` vs `[r0++=-4]`) in `crosscheck-result.txt`.
- `brcheck.py`: condition, registers, constant and target of every branch. 7,236 of 7,236 match.
- `opcheck.py`: every Ghidra mnemonic maps to one consistent objdump operation (`opcheck-result.txt`). This is the check
  that caught the swapped `and`/`not`, which the value checks can't see.

| | Before SLEIGH fixes | After |
|---|---|---|
| Functions | 1,304 | 1,332 |
| Flash bytes as code | 141,898 | 150,690 |
| Undecodable spots | 167 (113 functions) | 6 |

## Names (`naming/`)

1,448 names: 1,176 function rows and 272 globals/tables (2026-12-04, two passes). Each comes with a confidence (high/medium) and a one-line evidence note, which shows
in Ghidra as the function's plate comment or the variable's end-of-line comment.

| File | Area | Prefixes |
|---|---|---|
| `input.tsv` | key scan, debounce, keymaps, Fn layer, macros, knob, HID reports | `kb_ knob_ macro_ fn_ hid_` |
| `lighting-display.tsv` | RGB effects, 8-slot frame, palettes, PC7 status display | `rgb_ disp_` |
| `power.tsv` | ADC, battery gauge, charging, sleep/idle, 2.4G/BT/USB mode and channels | `adc_ bat_ chg_ pwr_ link_` |
| `usb-protocol.tsv` | USB stack and descriptors, vendor `AA 55 CC 33` protocol, settings storage, BLE GATT | `usb_ hid_ proto_ cfg_ ble_` |
| `runtime.tsv` | ROM libc stubs, FreeRTOS kernel (runs from RAM), tasks, IRQs, timers, heap, soft-float | `sys_ os_ irq_ task_ timer_ rom_` |
| `g1-low.tsv` … `g6-high.tsv` | second pass by address range: BT controller/link layer, btstack host (L2CAP/ATT/SMP), file system, VM storage, RCSP, update/loader, clocks, flash driver, anti-clone checks | `btctl_ hci_ l2cap_ att_ smp_ gap_ btcrypt_ rcsp_ fs_ flash_ update_ lib_` |
| `aliases.tsv` | generated by `make_aliases.py`: the same RAM/ROM code at its other addresses (`_dbus`, `_flash_copy`) | |
| `overrides.tsv` | reviewed decisions where two areas named the same thing differently | |
| `sdk-exact.tsv`, `sdk-fuzzy.tsv` | real JieLi SDK names from SDK bitcode compiled with JieLi's clang, per module (`sdkcompile/`) and as a full-LTO link (`sdklto/`); matchers in `sdkmatch/`; exact matches beat every other source | |
| `sdk-sfr.tsv`, `sdk-rom.tsv` | 602 register names from the SDK's `br23.h`/`csfr.h`; boot-ROM symbols from `maskrom_stubs.ld` | |

`naming/merge_names.py` checks the files (valid identifiers, each function address is a real entry, unique names),
merges them into `names.tsv` and writes `merge-report.txt` (currently 0 clashes, 0 problems). To add or change names,
edit a `.tsv`, run `merge_names.py`, `make_aliases.py`, `merge_names.py` again, then `run-ghidra.ps1`.
The 124 still-unnamed functions are listed in the worklist reports (mostly small register pokes, flag accessors and
functions with truncated decompiles).

Useful starting points: `main`, `task_app_core`, `kb_app_event_handler` (`0x1E1CFCA`: matrix scan event + vendor command
`switch`), `kb_process_keys`, `sys_tick_timer_isr` (lighting, display, mode switch, idle, battery events),
`hid_vendor_rx_data` / `proto_cmd_ingest` (USB command intake), `ble_acl_rx_vendor_intercept` (wireless command intake),
`bat_report_level`, `link_switch_channel`, `cfg_syscfg_read`/`cfg_syscfg_write`.

## Known limits

- 6 undecodable spots remain. 2 are real one-off instructions not modelled: `r5 = [r0++=-52]` (`0x1E05712`) and
  `r2 = [sp+184]` (16-bit, `0x1E0AD26`). The other 4 are bytes the objdump also can't decode (`<unknown instruction>`).
- `if` blocks are modelled with a `cres` flag, so their decompiled form can be clumsier than a plain `if`.
- 124 functions are still auto-named (`FUN_…`). Second-pass names are mostly medium confidence (behaviour + call graph).
  No structures or types are defined yet, so state blocks show up as `(&DAT_x)[n]` or offsets from `0x7560`.
- The names were assigned while the third-pass SLEIGH fixes were under way. A few medium-confidence evidence notes describe
  the older, wrong pseudo-C (for example "decompile shows bogus `~`"). The names themselves were checked against the disassembly.
- About 9% of the code area is still undecided: jump tables, padding, or code reached only by function pointers that
  don't begin with a push.
