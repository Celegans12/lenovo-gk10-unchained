# Brief: naming and typing unnamed RAM globals (GK10 Lite 98 firmware)

Offline static analysis only: never run anything that talks to USB/HID/serial/Bluetooth devices. Edit nothing except
your own output file. Read the `wiki\README.md` rules section and the subsystem pages
in `wiki\subsystems\` first for context (they hold what's known about each area).

## Context
- Firmware decompile: `research\full-decompile-20261204\output\GK10-Lite-98-app.decompiled.c` (functions headed
  `/* ===== <addr> <name> ===== */`). ~1,300 of 1,373 functions are now named; 580 are real JieLi SDK names
  (byte-exact or near-exact matches), the rest evidence-based names. Unnamed globals appear as `DAT_xxxxxxxx`.
- `naming\names.tsv`: every current name with its evidence (columns address, kind, name, confidence, evidence, type).
  Use the names of already-named neighbouring globals and accessing functions as context.
- **RAM 0x7500–0x7FFF is an LLVM "merged globals" block**: unrelated variables from many modules packed together and
  addressed as base 0x7560 + offset. Neighbouring addresses can belong to different modules: name each variable by
  what its accessors do, not by its neighbours.
- `naming\worklists\ram-access.tsv`: per address, static access widths (`1:3,2:2` = 3 byte and 2 halfword accesses),
  reads and writes, accessing functions. Your worklist file has: address, static widths, read/write counts, decompile
  casts, accessing functions.
- SDK sources (for library-owned globals): `research\sdk-ac63\src-v2.4.0\` (apps/, include_lib/); SDK IR function
  summaries in `research\full-decompile-20261204\sdkmatch\ir-v2.4.0.json` (globals each function uses are in `globals`).

## Task
For each address in your worklist, read the accessing functions in the decompile and decide:
1. **name**: snake_case with `g_` prefix and a subsystem prefix after it (`g_kb_`, `g_knob_`, `g_rgb_`, `g_disp_`, `g_bat_`,
   `g_pwr_`, `g_link_`, `g_usb_`, `g_hid_`, `g_proto_`, `g_cfg_`, `g_ble_`, `g_btctl_`, `g_os_`, `g_sys_`, ...). If the
   variable belongs to SDK library code and the SDK source/IR shows its real name, use the real name (no g_ needed).
2. **type**: `u8 s8 u16 s16 u32 s32 u64 char bool ptr`, or an array `u8[N]` when the code indexes it (give N from the
   loop bounds / memset sizes / next variable). Use the access widths; if mixed, pick the type of the variable's start
   and make it an array or leave the narrower accesses alone.
3. **confidence**: `high` when the code makes the role unambiguous, `medium` for a well-supported inference. Skip the
   address if you can't justify a name (don't output low-confidence guesses). Arrays covering several worklist
   addresses: output only the start address.

## Output
`research\full-decompile-20261204\naming\data-<your group>.tsv`, tab-separated, header exactly:
`address	kind	name	confidence	evidence	type`
address = 8 lowercase hex digits; kind = `data`; evidence = one short line with the decisive code fact; type as above.
Names must be unique across `names.tsv` and your file. Aim to cover at least 60% of your worklist.

Final report (short): rows by confidence, coverage, the 10 most useful names, arrays found, anything surprising.
