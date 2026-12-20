# Firmware map

Status: [static], from the 2026-12-04 decompile of the original app. Updated 2026-12-05.
Function and variable names refer to `research/full-decompile-20261204/naming/names.tsv`.

## Image

- App `firmware/GK10-Lite-98-app.bin`: 183,340 bytes, runs in place from flash at `0x1E00120`
  (JieLi BR23 linker region `code0`). Code area `0x1E00120`–`0x1E2881B`; `.data` load image follows.
- How it sits inside the 512 KiB flash dump, and its encryption/packing: see
  [device-and-access.md](device-and-access.md).

## Memory map

| Range | What |
|---|---|
| `0x1E00120`–`0x1E2CD4B` | app in flash (execute in place) |
| `0x0`–`0x2FF7F` | RAM (SDK `sdk_ld.c`: ram0 `0x0`–`0x2BF00`, IRQ table `0x2BF00`, ram1 `0x2C000`–`0x2FF80`, update params `0x2FF80`). Boot-ROM private RAM `g_rom_private_mem` `0x2BDC0`+0x12C (`0x2BDC0`–`0x2BEEB`, SDK `maskrom_stubs.ld`) lies **inside heap 0**: the SDK linker itself ends heap 0 at `0x2BF00`, so after boot it is heap; the only app code that writes there is `__BT_UPDATA_JUMP` (`0x2001AF8`, `0x2BEDE`/`0x2BEE0`) just before it hands over to the ROM/loader [static]. So it is boot/update-only in the app; whether ROM routines called at runtime (libc stubs, `sfc_resume`) use it was not checked. `.data` = 0x4508 bytes copied from flash `0x1E2881C`; `.bss` `0x5240`–`0xB167`; initial sp `0x51F0` |
| `0x2000000+x` | instruction-bus view of RAM: code copied into RAM runs here (FreeRTOS kernel, critical sections, LED pixel driver, power-off routine) |
| `0x110000`–`0x1127FF` | boot ROM (captured: `firmware/GK10-Lite-98-mask-rom-110000-1127FF.bin`); `0x2110000+` = its instruction-bus view; `0x21127A8…` are libc call stubs (`memcpy`, `memset`, `memcmp`, `strcmp`…) |
| `0x1E0000`–`0x1EFFFF` | low-speed peripheral registers (`ls_base`; names from SDK `br23.h`, e.g. `JL_TIMER3_CON` `0x1E0700`, `JL_USB_CON0` `0x1E1800`, `JL_UART0_BUF` `0x1E200C`, `JL_CRC_REG` `0x1E3504`, ports `0x1E50xx`) |
| `0x1F0000`–`0x1FFFFF` | high-speed peripheral registers (`hs_base`: SFC, SFCENC, PSRAM, EQ, …) |
| `0x100000`–`0x10FFFF` | CPU core registers (`csfr.h`): MMU `0x100300`, debug, q32DSP core file at `0x10F000` (`ICFGxx` `0x10F100+`, `IPMASK` `0x10F1A8`) |
| `0x2BF00 + 4*n` | IRQ handler table filled by `request_irq` |

## RAM data layout (names: `research/full-decompile-20261204/naming/names.tsv`; counts in [decompile.md](decompile.md))

- `0x0`–`0x4508`: `.data` (initialised from flash `0x1E2881C`), includes RAM-resident code (executed at `0x2000000+`).
- `0x3900`–`0x4500`: Bluetooth controller/btstack and FreeRTOS state with real SDK names (`CurrentTCB` `0x3F3C`,
  `xTickCount` `0x3F58`, `rf` `0x396C`, `sm_global_info` `0x3964`, `jiffies` `0x4400`, `timer_head` `0x4404`, `handl` `0x43D4`…).
- `0x5240`–`0xB167`: `.bss`. Inside it, **`0x7500`–`0x7FFF` is an LLVM merged-globals block** (build option
  `-global-merge-on-const`): unrelated variables from many modules addressed as base `0x7560` + offset (261 base loads).
  Older notes call this "S" or "state+N" (S+925 = `0x78FD`, S+1226 = `0x7A2A`); it is not one app struct. Each
  variable is named on its own (agents 2026-12-05, `naming/data-ram-a.tsv`, `data-ram-b.tsv`).
  Examples: `g_link_key_flags` `0x75B0`, `g_battery_level` `0x4340` (outside), `g_rgb_effect_mode` `0x757A`,
  `g_kb_24g_packet` `0x78FC` (20 B), `g_rgb_frame` `0x7964`, `g_cfg_settings` `0x7A2A`, USB composite reports `0x7BB4`+.
- Heap: `0xB180`–`0x2BEFF` and `0x2D200`–`0x2FF7F` (runtime use unknown); ISR table `0x2BF00`; update boot-parameter
  record `0x2FF88` ([subsystems/usb-protocol.md](subsystems/usb-protocol.md#rcsp-jieli-app-protocol-and-firmware-update)).

## Startup

`reset_entry` (`0x1E00120`) copies `.data`, zeroes `.bss`, sets sp, then jumps to `main` (`0x1E10424`).
`main` sets up heap and MMU, registers IRQs 0/1 (exceptions), creates `app_core` and starts the scheduler.

## Tasks (FreeRTOS, created by `task_create` from table `task_info_table` at `0x1E2586C`)

| Task | Entry | Role |
|---|---|---|
| app_core | `task_app_core` `0x1E111C6` | application event loop |
| sys_event | `sys_event_task` `0x1E0E608` | system event dispatch |
| systimer | `sys_timer_task` `0x1E0E23A` | software timers |
| btctrler | `task_btctrler` `0x1E028DC` | Bluetooth controller (link layer / radio / HCI) |
| btstack | `task_btstack` `0x1E0A526` | Bluetooth host stack |
| btencry | — | Bluetooth crypto |
| rcsp_task | `task_rcsp` `0x1E15A5C` | JieLi RCSP app protocol |
| update | `0x1E27D72` | firmware update |

## IRQs

3 = OS tick, 5 = usr timer, 7 = `sys_tick_timer_isr` (`0x1E1E4AC`, timer `0x1E0700`: lighting effects,
status display, mode-switch debounce, idle counter, battery events), 0x3C = software IRQ (context switch),
0/1 = exceptions. USB: `usb_isr` / `usb_irq_entry`.

## Where code lives (rough)

| Range | Content |
|---|---|
| `0x1E00120`–`0x1E0E000` | Bluetooth controller and host stack (named since 2026-12-05, mostly real SDK names) |
| `0x1E0E000`–`0x1E11800` | system services: sys_timer, sys_event, tasks, heap, IRQ setup, `main` |
| `0x1E12000`–`0x1E15000` | ADC/charger drivers, USB stack, vendor HID |
| `0x1E16000`–`0x1E18300` | settings storage (syscfg/USERIF), RGB profile load/store |
| `0x1E18E00`–`0x1E1E4AC` | keyboard app: link/channel switching, key scan and reports, battery report, event handler `kb_app_event_handler` (`0x1E1CFCA`) |
| `0x1E1E4AC` | `sys_tick_timer_isr` (7 KB) |
| `0x1E20000`–`0x1E21000` | BLE GATT callbacks, HID-over-GATT |
| `0x1E22000`–`0x1E2881B` | libraries (soft-float, crypto?), file system, update, low-power |
| `0x1E2586C`, `0x1E258E0`, `0x1E25C5C`, `0x1E26110` | task table, battery level table (file `0x257C0`), BLE report handles, vendor report descriptor |
