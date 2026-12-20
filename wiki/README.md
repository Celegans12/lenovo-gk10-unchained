# GK10 Lite 98 keyboard project wiki

Claude's working knowledge base for this project. Read this page first in every session, then
the pages that match the task. Keep it current: when something is found, verified, decided or
ruled out, update the relevant page and add a line to [log.md](log.md) in the same session.

## Rules for this wiki

- **One fact, one home.** Each fact lives on one page; other pages link to it.
- **Every claim carries its evidence level and source**:
  - `[device]` demonstrated on the real keyboard (say when)
  - `[static]` read from the firmware/disassembly/decompile (give the address)
  - `[notes]` taken from an older research note not re-checked since
  - `[hypothesis]` inferred, not proven
  Link the evidence file (paths relative to the project root).
- **Addresses**: runtime addresses unless marked "file offset". Runtime = app-file offset + `0x1E00120`.
- **Code and current measurements beat notes.** If the firmware, decompile or a fresh measurement
  disagrees with a page, follow the evidence and fix the page (note the correction in the log).
- **Dates are absolute** (YYYY-MM-DD).
- **Device safety**: never write to the keyboard without the user's explicit go-ahead for that
  specific write. See [device-and-access.md](device-and-access.md) for the procedures used so far.
- Large generated data (names, call graph, decompile) stays in `research/full-decompile-20261204/`;
  the wiki summarises and links to it.

## Pages

| Page | What it covers |
|---|---|
| [status.md](status.md) | Where things stand right now: installed firmware, open work, next steps |
| [log.md](log.md) | Dated, append-only record of sessions, findings, flashes and corrections |
| [device-and-access.md](device-and-access.md) | Identity, chip, USB IDs, how firmware was read/written, flash layout, modification history, safety rules |
| [firmware-map.md](firmware-map.md) | Memory map, startup, RTOS tasks, IRQs, where each subsystem lives |
| [decompile.md](decompile.md) | The Ghidra setup, how to rebuild, verification checks, naming workflow |
| [re-approach.md](re-approach.md) | Research on JieLi RE (Quarkslab, SDK libraries) and the plan for SDK-based naming |
| [jieli-isa.md](jieli-isa.md) | pi32v2 instruction encodings learned while fixing Ghidra's JieLi module |
| [subsystems/keyboard.md](subsystems/keyboard.md) | Matrix scan, debounce, keymaps, Fn layer, macros, knob, HID reports |
| [subsystems/lighting-display.md](subsystems/lighting-display.md) | RGB effects, frame/palette buffers, status display on PC7 |
| [subsystems/power-battery.md](subsystems/power-battery.md) | ADC, battery gauge, charging, idle/sleep, mode switch, channels |
| [subsystems/link-and-power.md](subsystems/link-and-power.md) | Connection and power state machines: mode switch, channels/pairing, 2.4G dongle link (access address, 20-byte packets), BLE adv/connection/security/bonds, reconnection, idle → lights off → power-off → wake, USB/charging interplay, tick units |
| [subsystems/usb-protocol.md](subsystems/usb-protocol.md) | USB stack, vendor `AA 55 CC 33` protocol, settings storage, BLE GATT |
| [protocol-spec.md](protocol-spec.md) | Byte-level host protocol: USB/2.4G/BLE transports, every vendor command, `0E` reply, `FF EE DD CC`, `FE DC BA 98 24`, JL frames, RCSP, dangerous inputs |
| [subsystems/system-runtime.md](subsystems/system-runtime.md) | FreeRTOS, tasks, timers, IRQs, heap, ROM libc, Bluetooth stack layout |
| [data-tables.md](data-tables.md) | Built-in firmware tables extracted to CSV/JSON: key matrix and readable layout, keymaps, Fn shortcuts, USB/HID descriptors, BLE GATT, battery/sleep tables, lighting tables, tasks, IRQs, syscfg items |
| [cases/battery-stuck-at-90.md](cases/battery-stuck-at-90.md) | The 90% battery bug: root cause, fix, result |
| [cases/battery-discharge.md](cases/battery-discharge.md) | The battery discharge / gauge investigation and the AE10 diagnostic |
| [mod-ideas.md](mod-ideas.md) | Candidate firmware mods with feasibility and confidence |
| [emulation.md](emulation.md) | Offline test bench: run firmware functions in Ghidra's p-code emulator (spec format, stubs, MMIO log), validation results, the SLEIGH semantic bugs it corrects (parallel pairs, if-slot count, rep loops) |
| [boot-and-recovery.md](boot-and-recovery.md) | Mask ROM → uboot → app boot flow, what each stage checks, chip-key decryption, ROM and RAM-loader USB commands (which write/erase), recovery matrix per failure kind (PC + cable vs USB_KEY dongle vs opening the case) |
| [patching-guide.md](patching-guide.md) | How to build a safe firmware patch: image format and CRC compensation, anti-clone checks, free flash/RAM, compiling with JieLi clang, hook-point catalogue, risks |
| [open-questions.md](open-questions.md) | Unresolved questions, with what would settle each |
| [dead-ends.md](dead-ends.md) | Approaches tried and ruled out, and superseded hypotheses |
| [history-2026-10.md](history-2026-10.md) | Detailed digest of the October 2026 sessions (snapshot; the pages above own the live facts) |
