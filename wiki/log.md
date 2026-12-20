# Log

Append-only, newest at the bottom. One block per session/day: what was done, found, decided, corrected.
Earlier sessions (2026-10-19 … 2026-10-24) are summarised from their notes; see the linked folders.

## 2026-10-19 — identification and protocol
Keyboard identified as Lenovo Aurora GK10 Lite 98 (`1A2C:B001`, dongle `1A2C:8FFF`), Shinetek/JieLi platform.
Vendor protocol (`AA 55 CC 33`, HID FF02, 64-byte reports) and remap/macro commands decoded from Lenovo Aurora
1.2.6. Lenovo publishes no firmware. Notes: `keyboard-research.md`, `research/chip-identification-20261019/`,
`research/boot-entry-20261019/`, `research/isa/`.

## 2026-10-20 — firmware read, battery root cause, fix
`FF EE DD CC` (from Shinetek SF09 apps) put the keyboard into the BR23 USB ROM; two identical 512 KiB dumps taken
(00:56 UTC), mask ROM and SFDP captured. Battery stuck at 90% root-caused (`research/battery-debug-20261020/ROOT-CAUSE.md`).
Rehearsals, then **flash write #1** at 18:10 UTC: 32-byte program-only battery fix (display 91% after). Lighting `07`
(no visible change) and `F0` streaming (visible comet). See [cases/battery-stuck-at-90.md](cases/battery-stuck-at-90.md),
[device-and-access.md](device-and-access.md#modification-history).

## 2026-10-24 — battery discharge investigation, mod survey
Gauge stuck at 100 after ~50 h wireless (seen 10-23). Retained USB snapshots; **flash write #2** at 00:24 UTC: AE10 BLE
diagnostic (512-byte erase + 2 programs, 23 bytes); first reads OK. Feature/mod survey of controls, lighting, display,
power; companion app built (`companion/`). Sources: `research/battery-discharge-20261024/`, `research/firmware-mods-20261024/`.
See [cases/battery-discharge.md](cases/battery-discharge.md).

## 2026-12-04 — full decompile, ISA fixes, naming, this wiki
- User confirmed the battery percentage fix works on the keyboard [device].
- Full Ghidra decompile at the real runtime base with a memory map from the startup code
  (`research/full-decompile-20261204/`). 110 → 1,332 functions.
- Fixed Ghidra's JieLi pi32v2 module in three passes (missing instructions, wrong offsets/signs, swapped
  `and`/`not`, branch conditions, bit-12 overlaps). Verified against JieLi's objdump: alignment 51,189/51,190,
  branches 7,236/7,236. Details: [jieli-isa.md](jieli-isa.md), [decompile.md](decompile.md).
- Correction: an earlier check compared only registers/constants and missed swapped `and`/`not`; added
  `opcheck.py` and `brcheck.py`.
- Naming pass 1: 573 names (356 functions) by five subsystem agents, merged via `naming/merge_names.py`.
- Naming pass 2 (remaining 908 functions, six agents by address range) started. New static findings:
  anti-clone checks (`sys_chipkey_auth_check`, `sys_flash_uid_auth_check`), vendor HID header `FF EE DD CC`
  reboots into ROM USB download mode, RCSP OTA update path, 2.4G access-address scheme, debug UART remnant,
  paged task stacks. Recorded in the subsystem pages.
- Side effect: running `python` triggered the Python install manager to self-update and install Python 3.15.2.
- Naming pass 2 done: 1,208 / 1,332 functions named (96% of bytes). More static findings: btstack host stack,
  legacy-only pairing with fixed passkey 123456, ANCS (iPhone) probe, LE radio test mode via vendor HID, RCSP E1-style
  auth, SBC codec leftovers, `sys_cpu_reset` confirmed as a real PMU reset used as panic action.
- Wiki created from this session plus a digest of the October notes (`history-2026-10.md`). Corrections made while
  writing it: several October notes still say "no dump"/"no write" (stale); `FF EE DD CC` was used on device, not just
  found statically; the battery fix is display-path only (discharge case open).
- 2026-12-04: added correction banners to stale October notes (firmware/README.md, safe-flash README, ROOT-CAUSE.md, extraction-status.txt, usb-only-findings.txt, persistent-extraction and no-adapter RESULT.txt, lighting-probe RESULT.md).

## 2026-12-04 (later) — battery status corrected
- User: after the 2026-10-24 notes, more work fixed the battery; they've watched it drop to ~10% and die many times [device].
- Searched for a record: no project files after 2026-10-24; Codex keyboard sessions end 2026-10-24 03:15 local; Codex
  logs only cover 2026-11-23/24; older Claude transcript is 2026-10-19 only; temp folders from 2026-10-27/28 are empty.
- Wiki updated: both battery cases closed; installed-firmware hashes marked "last recorded", readback needed before writes.
- Checked Windows for battery history: none kept for BLE devices (current property only: 100 on 2026-12-04); PnP logs show
  daily Bluetooth drop-outs and USB sessions but can't distinguish a dead battery from sleep. Found 33 companion-app
  lighting writes on 2026-10-24 01:06–01:23 UTC missing from the modification history; added as #31.
- Researched JieLi RE resources: Quarkslab's ghidra-jieli fork + FID-based SDK naming; JieLi AC63 SDK ships unstripped(?)
  BR23 libs (`btctrler.a`, `btstack.a`, `system.a`, …), `maskrom_stubs.ld`, `sdk_ld.c` and BR23 register headers. Plan in
  [re-approach.md](re-approach.md).
- Downloaded JieLi AC63 SDK BR23 files (v2.4.0 + v2.3.0, user OK). Libraries are clang-4.0.1 LLVM bitcode, versions
  don't match the firmware exactly (20240331 / 20241231 vs 20241025). Applied 602 SDK register names, two new register
  blocks (`0x1F0000`, `0x100000`) and ROM symbols; corrected two ROM names. See [re-approach.md](re-approach.md).

## 2026-12-05 — SDK names from compiled bitcode
- Option A: installed llvmlite (venv) to read the SDK bitcode; IR matching ~83% precise, low coverage → cross-check only.
- Option B: downloaded JieLi's Linux toolchain (20260730.1, clang 4.0.1, run under WSL), compiled all 9 libraries × 2 SDK
  versions with the firmware's LTO options. Byte-exact matches for 177 functions, compiled-code similarity for 161 more;
  315 agent-guessed names replaced by real SDK names. 1,267 / 1,355 functions named. Details: [re-approach.md](re-approach.md).
- Full-LTO reproduction of the SDK link (JieLi ld + LLVMgold, Makefile plugin options, `-u` roots): +103 exact matches.
  425 SDK names (279 exact), 1,279 / 1,359 functions named.
- Built the SDK's standard-keyboard app for the AC6351D keyboard board with JieLi's toolchain (full sdk.elf with DWARF):
  +162 exact matches (580 SDK-named functions, 434 exact); the OEM app layer turned out to be mostly custom (~6 of 177 app
  functions resemble the SDK app). Added pi32v2 DWARF register map + cspec fix; applied 625 SDK prototypes, 110 SDK global
  names and 56 global types. User offered IDA/Binary Ninja/angr: none support pi32v2, so stayed with Ghidra.

## 2026-12-05 — Host protocol specification
- Wrote [protocol-spec.md](protocol-spec.md) from the decompile (offline, no device access). Findings: the BLE intercept
  checks ATT handle `0x004C` (AE41), not a length, so `AA 55 CC 33` commands work over 2.4G and Bluetooth (no reply in BT
  mode, which explains the silent October AE41 probe); `FE DC BA 98 24 <0..39>` starts a continuous-carrier RF test, `…24 99`
  resets; vendor RX/TX are both enabled only by SET_IDLE on IF0; JL (`4A 4C`) frames carry RCSP over USB HID (update type
  `0x5A0C`); `0C`: UI "5 min" (0) is ignored, 15/30 min map correctly, level 4 unreachable from the Lenovo UI; no firmware
  gate explains the October `07` result; `03`/`05` read into RAM with no reply; F6 overruns too. Corrected
  [subsystems/usb-protocol.md](subsystems/usb-protocol.md) and [subsystems/power-battery.md](subsystems/power-battery.md);
  updated [open-questions.md](open-questions.md) 8, 9, 14, 15.

## 2026-12-05 — Patching guide
- Wrote [patching-guide.md](patching-guide.md) (offline, no device access). Verified: area CRC `F2A7` follows automatically
  from an unchanged `app.bin` CRC (CRC16/XMODEM is linear); brute-forcing the AE10 tail reproduces `B9 54`; the battery
  fix used constant choices, not separate compensation bytes. New recipe: 1→0-only CRC compensation in the 40-byte `FF`
  pad at the end of `app.bin` (raw `0x2FD24`), tested on both dumps. Free flash: 3,616 B erased after the app area (raw
  `0x300E0–0x30EFF`); no statically free RAM (heap 0 `0xB180–0x2BEFF`, heap 1 `0x2D200–0x2FF7F`). Compiled and linked a
  C proof with JieLi clang at `0x1E2D100`; 4-byte call reach ±4 MiB (all 4,266 calls/gotos verified).
- Correction: the anti-clone checks are weaker than [subsystems/system-runtime.md](subsystems/system-runtime.md) said.
  `_mkey_check` passes at once because `puk` (`0x440C`) holds the sentinel `0xF36C3698`; `otp_api_verify` compares a
  fresh flash-UID read with the driver's cached UID, and its security-register path runs only for TRNG values 0/`0xFFFF`.
  Neither reads code. Fixed system-runtime.md; open question 13 answered statically.

## 2026-12-05 — Firmware data tables
- Wrote [data-tables.md](data-tables.md) and extraction scripts + CSV/JSON in `research/full-decompile-20261204/tables/`
  (offline, read the .bin; `python run_all.py`). Covers matrix (8 rows PB11–PB4 × 20 columns) ↔ keycode ↔ bitmap ↔
  report tables, keymap slots, consumer keys E8–FD, built-in Fn/Mac shortcuts, knob, macro slots, USB descriptors and
  all HID report descriptors, the 101-entry BLE ATT database, battery/charge/sleep tables, ADC constants, lighting
  tables/palettes/defaults, task table, IRQs, syscfg items.
- Findings: the scan table is generic (23 duplicate positions, JIS keys); keymap bank 3 is never applied; slot 98
  (Application) has remap source Fn; the BLE report map has no report ID 2 although a characteristic references it;
  Fn+Home selects mode 14 and a palette-edit mode; Fn+Esc hold = factory reset.
- Corrections: knob/Fn+Enter cycle effects 0–13, not 0–12 ([subsystems/keyboard.md](subsystems/keyboard.md)); mode 14 is
  the custom-palette mode ([subsystems/lighting-display.md](subsystems/lighting-display.md), open question 18).

## 2026-12-05 — Key path from matrix to host
- Traced scan → debounce → ghost check → `kb_process_keys` → USB/2.4G/BLE reports offline (decompile +
  `instructions.tsv`) and rewrote [subsystems/keyboard.md](subsystems/keyboard.md): debounce algorithm (press after thr+2
  passes, release after a fixed 17), ghost rule (≥2 shared columns between rows discards the pass), 16-step processing
  order, Fn latch toggle (missed by the decompile, present in disassembly `0x1E1A5AE`), remap/macro/executor details,
  per-transport report formats (USB EP1 6KRO + EP3 ID1/ID4 overflow arrays, 2.4G 20-byte bitmap packet with checksum,
  BLE IDs 1/3/4/5/6) and a "how to build" section (hook at `0x1E1E1F4`, bank 3, slot limit, spare record bytes 5..40).
- New findings: reports are change-only (no firmware repeat); every injected key lasts one pass (bitmap snapshot/restore);
  Ro → Calculator; macro trigger lost in effects 6/8 when the lighting queue is full; built-in Fn lighting keys beat
  bank-2 remaps but bank-2 remaps beat the Fn F-row; BLE ID 4/5 notified with 8 bytes vs 7 in the map.
- Naming: 14 rows added to `naming/overrides.tsv` (debounce latch value, held/idle counts, bitmap→keycode table,
  remap arrays, bitmap prev, debounce snapshot, EP1 current report, packet pad). data-tables.md row for `0x1E264EC`
  corrected. Open question 20 added (real pass rate; knob hold ~10 s observed vs 2001 passes).

## 2026-12-05 — Lighting and status display fully traced
- Rewrote [subsystems/lighting-display.md](subsystems/lighting-display.md) from the ISR instructions (offline, no device):
  all 14 effects with algorithms, parameters, state and timing; LED output path (8 G-R-B pixels on PB1, one-wire
  WS2812-style, every 2 ticks, 5 brightness shifts); F0 hold; bits 16/18 gating; full PC7 frame (bits 0–18, MSB first,
  sync 10 low + 24 × 4-tick PWM bits + 10 high = 116 ticks); and a "how to add a custom effect" section.
- Findings: TIMER3 runs at **750 Hz** (÷4 prescaler, not 3 kHz); effect step = 2 × (5 − speed) ticks; **mode 14 has no
  renderer** (palette never reaches the frame, last frame freezes; answers open question 18); boot always uses profile 1;
  RGB output stops below 21 % battery; effects 9/11 write one slot past `g_rgb_slot_fade` (into `0x52D4`, BLE report
  cache, or `0x52C2`); zone 1 lights slot 7, so slot 0 is probably the numpad end.
- Corrections: [subsystems/power-battery.md](subsystems/power-battery.md) pairing/reconnect timeouts were swapped
  (pairing 60000, reconnect 120000 ticks); [data-tables.md](data-tables.md) §5 slot formula and mode 14; 11 naming
  overrides (palette-edit flag/slot, mode 5/12 tables, `g_rgb_key_zone_tbl`, `g_rgb_limit_flash_count`, fade evidence).

## 2026-12-05 — Connection and power state machines
- Wrote [subsystems/link-and-power.md](subsystems/link-and-power.md) (offline, static only): mode switch (PR1/PB3,
  151 ticks), the two channel numberings (UI 1–4 vs link 0–8), `link_switch_channel`, BLE/2.4G event flow, advertising
  (37.5 ms ADV_IND, flags-only on reconnect), security (NoInputNoOutput → legacy Just Works; passkey 123456 unreachable),
  bond/VM items, 2.4G side (advertising access address `0xD6260000`, 625 µs timing paths, 20-byte packets on handle
  `0x0032`), sleep levels (lights-off ticks vs power-off ms), RAM power-off routine `0x2001620` (disassembled from the
  objdump), wake sources = the 8 matrix rows PB4–PB11, USB/charger interplay, gauge timing.
- Findings: BT3 never saves its peer record (VM `0xB`); `CON` 6/7 and `CMM` 4 handlers and the directed-adv retry are
  dead code; no power-off in USB mode; charge-full event ignored; low battery stops all key reports; the keyboard never
  requests a connection-parameter update. Answered open questions 16 and 17.
- Corrections: [subsystems/power-battery.md](subsystems/power-battery.md) low-battery counts (101 / 51 samples, reports
  suppressed), smoothing wording, RAM routine address `0x2001620`, mode 1/2 confidence; [subsystems/system-runtime.md](subsystems/system-runtime.md)
  2.4G access address. `naming/overrides.tsv`: corrected `g_link_blink_period`; new `pwr_soft_poweroff_prepare`
  `0x1E21CDC` and `pwr_soft_poweroff_ram` `0x2001620` (missing function starts, need seeds), `g_pwr_poweroff_retry`,
  `g_pwr_wakeup_param`, `pwr_wakeup_param_tbl`, `g_ble_sm_config_data`, two `_thunk` renames.

## 2026-12-05 — Offline emulation test bench
- Built `research/full-decompile-20261204/emu/` (`GK10Emu.java`, `GK10EmuScan.java`, `run-emu.ps1`, `tests/`): runs
  named functions of the original app in Ghidra's `PcodeEmulator` (read-only project), with stubs, MMIO logging, a CRC
  peripheral model and raw-vs-fixed comparison. 45/45 expectations pass: `bat_report_level`, ROM memset/memcpy, software
  and hardware CRC16 vs Python, key bitmap setters, FreeRTOS lists, `kb_debounce_scan_row`. See [emulation.md](emulation.md).
- SLEIGH semantic bugs found (decode was right, meaning wrong): parallel pairs run Y before X (24 pairs where X reads
  Y's destination, e.g. `jiffies_half_msec` 0x2001DAC, `kb_process_keys` 0x1E1C746, so their decompile is wrong too);
  if-blocks count a parallel pair as two slots (ROM memset 0x2110126 loops forever); `rep N, rX` cannot be emulated
  and `rep #N,#K` loops once in the emulator. The bench implements correct semantics; the module is unchanged.
- Correction: `bat_report_level` rounds **up** to the next 10 % (55 → 60), not down; only 81–99 → 90 is the bug
  (fixed in [cases/battery-stuck-at-90.md](cases/battery-stuck-at-90.md)).

- Overnight 2026-12-05 (user asleep, full autonomy for offline work; no device access): named/typed 388 more globals
  (1,344 data labels, ~500 unnamed uses left, mostly artifacts); decode checks extended to RAM-resident code (55,492
  instructions aligned, 7,802 branches OK) which found and fixed the halfword post-increment family; emulator bench
  (45/45) found parallel-pair semantics (documented, 22 hazard sites), `rep rX` (fixed), an if-block slot rule
  (documented). New pages: protocol-spec, patching-guide, data-tables, link-and-power, emulation; keyboard and
  lighting-display rewritten. 1,317 / 1,375 functions named.

## 2026-12-05 — boot chain and recovery (offline, no device access)
New page [boot-and-recovery.md](boot-and-recovery.md). Fresh JieLi-objdump listings of the mask ROM, the uboot
decrypted from the original dump and the QE-bypass loader (`research/boot-chain-20261205/`) confirm the October audits:
ROM picks USB only from the `0x16EF` D+ key or the one-shot `"usb"` RAM tag, and falls back to USB by itself only when
the root/uboot bank fails CRC; uboot checks metadata CRCs only and sends a bad app header to the ROM's blocking UART
wait. New [static]: CPU exceptions in the app go straight to `p33_soft_reset` (crash at boot = reset loop);
`FF EE DD CC` is handled inside the USB interrupt (a task-level hang keeps it working); the chip key comes from eFuse
word 1 into the SFC key registers `0x1E4104`/`0x1F0304`; full loader command map (`FB02` chip erase behind magic
`0xFD982B43`, `FC41` programs the flash-tail page, `FC12` burns eFuse, `FC0D` not implemented in this loader).
Open question 4 narrowed, not closed.

## 2026-12-05 — Wiki consistency cleanup (offline, no device access)

- Fixed the 42 items of an independent review against the code and `research/full-decompile-20261204/STATS.md`:
  counts now live only in [decompile.md](decompile.md) (from `STATS.md`: 1,375 functions, 2 unnamed; verification
  55,492/1 aligned, 7,802/7,802 branches, 4 display-only crosscheck lines); `rep N, rX` marked fixed; parallel hazards
  = 22 sites in flash/RAM code (24 incl. ROM copies, home [jieli-isa.md](jieli-isa.md)); stale names updated from
  `naming/worklists/rename-map.tsv`; tick-rate home = [link-and-power.md](subsystems/link-and-power.md) §0 (957–1,031 Hz
  was the RAM loader's timer, not the app); VM range home = [device-and-access.md](device-and-access.md); update
  boot-parameter record settled from the decompile (0x70 B at `0x2FF88`, CRC over 78 B from `0x2FF8A`, home
  [usb-protocol.md](subsystems/usb-protocol.md)); `0D` semantics settled in [keyboard.md](subsystems/keyboard.md)
  (press 3/5/7 passes, release always 17); status.md rewritten; dates added to [device] claims; link check clean.

- 2026-12-05: last two unnamed functions identified from SDK btctrler.a bitcode (analog_ble.c / RF_ble.c, with DWARF member names): `0x1E02D6A` = `ble_agc_normal_set` (exact: `agc_set`@+0x1D8 = RSSI2@+0x13C >>8 &63) [static], `0x1E03540` = `__set_conn_dead_times` [static, medium]; `btctl_ll_set_tx_power` renamed `ble_txpwr_normal_set` (sel=0 specialisation; `pwr_set`@+0x1D7). Rebuilt: 1,375/1,375 functions named (STATS.md).

- 2026-12-05 11:09–11:14 UTC [device, read-only, owner present]: installed-firmware readback over the USB ROM (wired, port
  `…&0&5`, ROM disk PhysicalDrive1). Two equal 512 KiB reads `6c0400dc…831e`. Below `0x31000` byte-identical to the
  2026-10-24 image: the later battery fix changed no firmware. VM: rotated to bank `0x31000`; item 2 lighting table and
  item 3 profile byte (1→2) changed; item 4 battery history 100→13→100→10→100. Two stopped attempts first (missed disk-2
  pin; PowerShell BOM on the review token), no writes. Pages: device-and-access (row 32), cases/battery-discharge, status.

- 2026-12-05 11:19–11:21 UTC [device, owner-approved, owner present]: configuration over plain Bluetooth confirmed. Two
  AE41 Write Commands from this PC (`research/bt-remap-20261205/bt_remap.py`): `04 01 39 29` made Caps act as Esc, `04 01
  39 39` restored it; owner checked both in Notepad. Closes open question 14. Pages: protocol-spec §9a, open-questions,
  device-and-access (row 33), status, mod-ideas.

- 2026-12-05 11:22–11:23 UTC [device, owner-approved, owner watching]: command `07` confirmed over Bluetooth. Static
  blue → static red (restores mode 3's saved colour/speed) → rainbow wave restored with profile 1's pre-test values from the
  readback; owner saw each. October's "no change" was not a firmware gate. Pages: protocol-spec (`07` row, §9d),
  open-questions 9, device-and-access (row 34), status.

- 2026-12-05 11:25–11:27 UTC [device, read-only]: app tick rate measured at 750.00 ticks/s (AE10 `g_pwr_idle_counter`
  ×30 over 123 s, keyboard idle on Bluetooth; October AE10 reads give 749.2/s). Static: the tick ISR posts the scan event
  every tick, so passes ≤750/s; pass rate itself still open. Pages: link-and-power §0, keyboard, open-questions 20,
  status. Evidence `research/scan-rate-20261205/`.

- 2026-12-05 11:32 UTC [device, read-only, owner present]: scan-pass rate measured from `g_knob_hold_counter` via AE10
  during two short knob holds (media mode; Mute/unmute only): 749.6 passes/s = one per tick, none dropped. 2001-pass
  long-presses = 2.67 s; debounce press 3/5/7 passes = 4.0/6.7/9.3 ms, release 22.7 ms. Open question 20 resolved.
  Knob is in media mode now (was lighting mode on 2026-10-20). Pages: keyboard, open-questions, status.

- 2026-12-05 [static + emulator, offline]: mode-14 renderer patch built from the morning readback
  (`research/mode14-patch-20261205/`): 38-byte blob in app.bin's FF pad, hook at `0x1E1E812`, CRCs kept, 40 raw bytes in
  two 512-B erase blocks (0x21800, 0x2FC00). Emulator tests pass; independent review PASS. Tail placement rejected:
  XIP decryption past `0x300E0` unproven. Not installed; the two-block writer is not built yet.

- 2026-12-05 [offline, no device access]: guarded writer for the mode-14 pad patch
  (`research/mode14-patch-20261205/writer/`, SHA `7d241826…2629`). Transport/identity from the 2026-12-05 acquire; status/8A
  helper, cipher, config normalization (run-time decision, as 2026-10-24) and SR1/SR2 rules from the October install, AST-checked
  against their pinned sources; reproduces October's 22 upload blocks and its 2 normalization writes byte for byte. FC0B only
  (no FC0A, as October), no FC0C. 15 simulated-NOR tests pass. Not run. Pages: status, mod-ideas.

- 2026-12-05 [offline, no device access]: mode-14 writer revision 2 after an independent review (PASS with
  conditions): `research/mode14-patch-20261205/writer/` SHA `2f5e9a24…1c7b`. After any erase, a non-transport refusal
  enters HOLD (read-only keepalive, up to 30 min) with one optional salvage triggered by `<output>/SALVAGE` (program only
  blank erased blocks with plan pages; never erase); transport failures always stop. Exclusive open (share 0, no
  fallback); October `coherent_vm` recorded as evidence; baseline write moved off the command thread. October live
  journal: largest no-command gap 19 ms (before FB01, incl. baseline fsyncs). 27 simulated tests pass. Not run.
- 2026-12-05 [offline]: mode-14 writer revision 3 = SHA `ef300843…d839` (final for approval). Salvage now per 256-B page
  (keep pages equal to plan, program all-FF pages, refuse on anything else); journal fsync outside the lock; Ctrl-C after
  an erase goes to HOLD and is ignored during HOLD. Re-review of rev 2 + these items: GO, no blocking issue. 28 simulated
  tests pass. Not run on the device.
- 2026-12-20 [offline]: found `research/persistent-extraction-20261020/` (decoder, read helper, boot-entry script) and
  `tools/` (Ghidra, JDK, JieLi toolchain) gone from disk, deleted some time after 2026-12-05 (not in the Recycle Bin,
  not on D:/F:). Rebuilt offline and verified: `flash-decrypt-audit/inspect_raw_dump.py` (new code, same interface;
  decodes the original dump to app `68084a74…` and the readback to `0d666131…`, round-trips exactly, and reproduces the
  mode-14 plan `04cb6a6f…` byte for byte); `br23-helper-side-effect-review/regenerate_helper.py` regenerates the
  QE-bypass helper from JieLi's official `br23loader.bin` (decoded `841d46c3…`, upload `9b93bd58…`, both matching the
  October pins); `sf09-software-entry/probe-boot.ps1` restored from its text. Device identifiers moved to
  `local/device.json` (not in git); the AE10 and battery BLE readers now read the address from there (companion pins
  updated, 77 tests pass). Consequence: the mode-14 writer's pins (old decoder, cipher module) no longer match; it needs
  a new reviewed revision before any install. Made the project a git repo (allowlist `.gitignore`, homepage
  `README.md`, `FINDINGS.md`, `SAFETY.md`, `GLOSSARY.md`, MIT + CC BY-SA, Apache NOTICE for the JieLi module).
- 2026-12-20: repo published to GitHub as `Celegans12/lenovo-gk10-unchained` (private), branch `main`.
