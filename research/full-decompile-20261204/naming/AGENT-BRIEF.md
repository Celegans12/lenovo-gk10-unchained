# Brief for function-naming agents (GK10 Lite 98 firmware, second naming pass)

Offline static analysis only. Never run anything that talks to USB/HID/serial/Bluetooth devices.
Edit nothing except your own output file.

## The firmware
Lenovo GK10 Lite 98 keyboard, JieLi BR23/AC635-family MCU (pi32v2 ISA), built with JieLi's AC63 BT SDK.
Ghidra decompile at runtime addresses. Every instruction has been verified against JieLi's own objdump,
so the pseudo-C is trustworthy apart from clumsy `if`-block modelling (`cres`) and missing struct types.

Already established (see `names.tsv`, 610 names): FreeRTOS kernel running from RAM (`os_*`), ROM libc stubs
(`memcpy`, `memset`, `memcmp`, `strcmp`…), `irq_critical_enter/exit` (interrupt lock), `malloc/free/zalloc`,
`sys_timer_*`, `sys_event_*`, `task_create`, soft-float `__adddf3` etc., the USB stack (`usb_*`, `hid_*`),
keyboard (`kb_*`, `knob_*`, `macro_*`), lighting (`rgb_*`, `disp_*`), power/battery (`adc_*`, `bat_*`, `chg_*`,
`pwr_*`), mode/channel (`link_*`), vendor protocol (`proto_*`), settings storage (`cfg_*`), BLE GATT (`ble_*`).
There is no printf/log code (strings stripped).

Task entry points: `task_btctrler` 0x1E028DC (Bluetooth controller: link layer, HCI, radio), `task_btstack`
0x1E0A526 (host stack: L2CAP/ATT/SMP/GAP), `task_sys_event` 0x1E0E608, `task_systimer` 0x1E0E23A,
`task_rcsp` 0x1E15A5C (JieLi RCSP app protocol), `task_app_core` 0x1E111C6. Version strings in flash:
"BTCTRLER-@20241025-$ef94fac", "UPDATE-@20231222-$330d72d". Other strings: "H4_Controller", "link_layer",
"ble 5.0_1", "LOADER.BIN", "mnt/sdfile", "mnt/sdfile/app/USERIF", "EXT_RESERVED", "app_area_head" (file
system / flash layout), "btencry" task (encryption: likely AES-CCM / ECDH P-256 for LE pairing).
BLE only (it's an LE keyboard: HOGP, battery service); 2.4G dongle mode also goes through the radio code.

## Inputs (under research\full-decompile-20261204\)
- `naming/worklists/<your group>.tsv`: your functions (entry, current name, bytes, callers, callees).
- `output/GK10-Lite-98-app.decompiled.c`: pseudo-C, each function headed `/* ===== <addr> <name> ===== */`
  (already shows existing names for callees and globals).
- `output/callgraph.tsv`: `<entry>\t<callee entries…>`; `output/functions.tsv`: all functions and names.
- `output/instructions.tsv`: disassembly. `naming/names.tsv`: all existing names with evidence.
- `../battery-debug-20261020/app-strings.txt`: strings by APP-FILE offset (runtime = offset + 0x1E00120).
- Memory map: flash 0x1E00120+, RAM 0x0–0x2FFFF, RAM code executes at 0x2000000+x, boot ROM 0x110000
  (mirrored 0x2110000), MMIO 0x1E0000–0x1EFFFF (e.g. 0x1E5xxx GPIO, 0x1E07xx timers, 0x1E35xx CRC, 0x10Fxxx IRQ ctrl).

## Method
Work through your worklist, biggest and most-connected first. Use what a function does (body), who calls it
and what it calls (names of neighbours), constants (HCI opcodes 0x0c03…, LE event codes, L2CAP CIDs 4/5/6,
ATT opcodes 0x01–0x1e, SMP codes, AES S-box 0x63 0x7c…, P-256 constants, CRC polynomials, USB request codes),
MMIO registers touched, and strings referenced. Name small helpers by what they do (`list_insert_tail`,
`bt_reg_set_bits`, `u16_read_le`). Name the data they own (`g_…`) when clear. It's fine to give a helper a
generic but accurate name; it's not fine to guess a specific protocol meaning without evidence.

## Naming rules
- snake_case, max 60 chars, unique across `names.tsv` and your file. Don't rename anything already named.
- Prefixes: `btctl_` (controller/link layer/radio/HCI controller side), `hci_` (HCI transport/commands/events),
  `l2cap_`, `att_`/`gatt_`, `smp_`, `gap_`, `btcrypt_` (AES, ECC, CMAC, RNG), `rcsp_`, `fs_` (sdfile/flash
  file system), `flash_` (SPI flash driver), `update_` (firmware update/loader), `sys_`, `os_`, `lib_` (generic
  helpers: lists, queues, bit ops, math), `fp_` (soft float), plus the existing app prefixes if a function
  clearly belongs to keyboard/lighting/power/usb/link.
- confidence: `high` = the body or a decisive constant/string proves it; `medium` = well-supported by
  behaviour plus call-graph context. No low-confidence guesses: leave those functions out.
- Aim to name at least 60% of your worklist. Thunks (a single goto/jump) may be named `<target name>_thunk`.

## Output
`naming/<your group>.tsv`, tab-separated, header exactly: `address	kind	name	confidence	evidence`
address = 8 lowercase hex digits without 0x; kind = `function` or `data`; function addresses must be entries
in `output/functions.tsv`; evidence = one short line with the decisive fact.

Final report (short): rows by confidence, how many of your worklist you named, the 10 most important names,
and anything notable (e.g. a decompile problem, or a feature not seen before).
