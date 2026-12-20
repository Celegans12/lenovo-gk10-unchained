# Keyboard input

Status: [static] from the 2026-12-04 decompile and `research/full-decompile-20261204/output/instructions.tsv`,
consistent with `research/firmware-mods-20261024/controls.md` and `knob-fn-notes.md` (those notes use file
offsets). Full key path traced 2026-12-05. `S` = state base `0x7560` (`r12` in `kb_process_keys`). Matrix pins,
keycode/bitmap tables, keymap slots, the **full built-in Fn/Mac shortcut list**, consumer usages and the per-key
layout live in [../data-tables.md](../data-tables.md) §1; this page owns the code path.

## Flow

`sys_tick_timer_isr` (`0x1E1E4AC`, TIMER3, IRQ 7) posts `CST` event 2 on every tick (`app_event_post` at the
end of the ISR body, decompile line ~49910) and decrements `g_macro_delay` (`0x7610`). The `app_core` task runs
`kb_app_event_handler` (`0x1E1CFCA`): event type 2 = one **scan pass** (knob decode, 8-row matrix scan with
debounce, ghost check, then `kb_process_keys` `0x1E1A420`, called at `0x1E1E1F4`). Event type 3 = vendor command
(see [usb-protocol.md](usb-protocol.md) and [../protocol-spec.md](../protocol-spec.md) §4).

Pass rate:
- Tick = one TIMER3 interrupt. Tick rate **750 Hz, measured 2026-12-05** [device]:
  [link-and-power.md §0](link-and-power.md#0-units-and-clocks), the single home of that statement (≈1–1.33 ms per tick).
- The tick ISR posts the scan event on every tick (no early return) [static], so a pass runs at most once per tick (≤750/s). Events go through the SDK event pool (`sys_event_notify` `0x1E0E4CC`, 256-byte
  cbuffer = 10 events); from the ISR a full pool drops the event, so a pass that takes longer than a tick lowers
  the pass rate [static]. **Measured 2026-12-05: 749.6 passes/s = one pass per tick, none dropped** [device, read-only:
  `g_knob_hold_counter` read via AE10 during two knob holds, Bluetooth, no typing; `research/scan-rate-20261205/`].
  So 2001 passes = 2.67 s. The owner's ~10 s (October) and Lenovo's 5 s do not match this [unexplained; heavy load
  was not tested].
- Consequence: every "N passes" below is a pass count; only `g_macro_delay` and the BLE pacing count real ticks.

## Scan

Per pass, in `kb_app_event_handler` case 2 (decompile lines ~46836–47185):

1. Debounce thresholds from `g_kb_debounce_level` (`0x7A3E`, settings +20, set by command `0D`, 1..3, default 1;
   computed at `0x1E1DC40`): `g_kb_debounce_press_thr` (`0x75B2`) = 2l−1 and `g_kb_debounce_latch_val` (`0x75B3`) =
   2l, the value written into the counter on a confirmed press (renamed 2026-12-05 from `..._release_thr` in
   `naming/overrides.tsv`: it is **not** a release threshold). Out-of-range level → 1 / 2.
   **Command `0D` therefore changes only the press delay** (3/5/7 passes for levels 1/2/3); the release always takes
   17 passes (see the algorithm below) [static, `kb_debounce_scan_row` `0x1E196F6`]. This page owns the `0D` semantics.
2. Counters snapshot: `memcpy(0x8360, 0x82C0, 160)` (for ghost rollback); press/idle counts and scan position zeroed.
3. **Rows** PB11, PB10, PB9, PB8, PB7, PB6, PB5, PB4 (rows 0..7): set the row pin to output low, a 100-iteration
   settle loop (`g_kb_scan_loop_idx` `0x7612`), read the 20 columns twice (`kb_matrix_read_columns` `0x1E194EE`,
   active low, PA0–PA9, PA12, PA13, PC0, PA14, PC1, PA15, PC2–PC5). If the two reads differ the whole row counts as
   released for this pass (glitch reject). Store the inverted mask in `g_kb_matrix_row_samples[row]` (`0x7A4C`,
   u32[8]), run `kb_debounce_scan_row` (`0x1E196F6`) for the row's 20 positions, set the row pin back to input.
4. **Ghost check**: for every pair of rows, if their pressed-column masks share 2 or more columns,
   `g_kb_ghost_detected` (`0x76F0`) = 1. `kb_process_keys` then restores all 160 counters from `0x8360` and returns
   at once: the whole pass is discarded, no reports, no knob/macro work. Bitmap bits already set by the debounce
   in that pass are **not** rolled back [static; effect untested].
5. Bluetooth mode only: if any key was released this pass (`g_kb_key_released` `0x7704`), every counter in
   `0x88..0x8F` is moved back by 7, spacing releases at least ~8 passes apart [static; purpose = keep BLE releases in
   separate notifications, hypothesis].
6. `g_kb_held_key_count` (`0x759A`) ≠ 0 resets the idle/sleep timer; then `kb_process_keys`.

**Debounce algorithm** (`kb_debounce_scan_row`, one 8-bit counter per scan position at `0x82C0`, position =
row×20 + column):

| Counter state | Sample pressed | Sample released |
|---|---|---|
| bit 7 set (idle `0x90`, or releasing `0x80..0x8F`) | counter = 0 (start of press count) | `< 0x8F`: +1; `== 0x8F`: clear the key's bitmap bit, counter = `0x90`, set `g_kb_key_released`; `>= 0x8F`: `g_kb_idle_key_count` +1 |
| bit 7 clear (`0..`) | `< thr`: +1; `== thr`: set the bitmap bit (via `0x1E26612` position→keycode, `0x1E26769` keycode→index), counter = thr+1; `>= thr`: `g_kb_held_key_count` +1 | counter = `0x80` (start of release count) |

So a press is reported on the (thr+2)-th consecutive pressed pass (levels 1/2/3 → 3/5/7 passes) and a release on
the 17th consecutive released pass, independent of the level. A pressed sample during the release count restarts
the press count while the key stays down (bounce-proof). Positions whose keycode has no bitmap index (0x00 in the
grid) are counted but never reported.

**Key bitmap** (`g_kb_matrix_bitmap` `0x78FD`, 17 bytes; packet byte 0 at `0x78FC` is the 2.4G header):
bit (index−1) where index = `g_kb_hid_to_matrix_idx[code]` (1-based). Bytes 0..13 (`0x78FD..0x790A`, indices
1..112) = keyboard keys incl. modifiers and Fn (`0xDF`, index 104 = `0x7909` bit 7); bytes 14..16
(`0x790B..0x790D`, indices 113..136) = consumer keys E8–FD. `0x790E` is unused (packet byte 18), `0x790F` = 2.4G
checksum. Physical keys, the knob and every firmware-made key all go through this bitmap.

## Processing order inside `kb_process_keys`

Entry snapshot: the 20 bytes `0x78FC..0x790F` are copied to the stack (`0x1E1A44C`) and **restored at exit**
(`0x1E1C9F2`). Everything the function injects (knob keys, macro keys, remap targets, Fn conversions) therefore
lasts one pass and must be re-injected every pass; the debounced physical state is never modified permanently.

| # | Address | Step |
|---|---|---|
| 1 | `0x1E1A424` | Ghost bail-out (see Scan step 4) |
| 2 | `0x1E1A46A` | Knob press/hold (below) |
| 3 | `0x1E1A504` | Knob rotation (below) |
| 4 | `0x1E1A57E` | Fn detection; latch toggle when policy = 1 (below) |
| 5 | `0x1E1A5C2–0x1E1AB6A` | Built-in Fn block, only while **physical** Fn is held: lighting keys, Fn+Esc hold, OS mode, Win lock, Fn+Home palette edit, connection keys (Fn+1/2/3, hold counters). Each consumes its key bit and uses an edge latch (`S+0x48..0x4C`), so these keys never reach the remap/report stages |
| 6 | `0x1E1AB6E` | Channel switch from `g_link_key_flags` (`0x75B0`): `bat_report_level(0)`, `hid_send_all_released`, new channel, 500-tick report hold-off |
| 7 | `0x1E1AF60` | New-press detection, only when `g_kb_held_key_count` or `g_kb_idle_key_count` rose since the last pass: bitmap bytes 0..13 expanded through `0x1E264EC` (index → code) into `g_kb_keys_cur` (`0x7FE8[112]`), compared with `g_kb_keys_prev` `0x8058`; each new press goes to the reactive-lighting queue (effects 6/8) and sets `g_macro_trigger_key` (`0x75A4`) |
| 8 | `0x1E1B06A` | Bank select and remap (below) |
| 9 | `0x1E1B118` | Macro-enabled keys masked: every key whose bit is set in the active bank's macro-enable map (record +41 or +58) is cleared from the bitmap |
| 10 | `0x1E1B260` | Macro trigger, then executor at `0x1E1B346` (below) |
| 11 | `0x1E1B46E` | Ro / Intl1 (`0x87`, `0x790A` bit 6) → consumer bit `0x790D` bit 1 = AL Calculator `0x192` |
| 12 | `0x1E1B488` | OS block: Windows (`g_kb_os_mode` 0) = Win lock filter + physical-Fn F-row/I/O/P/K/L conversions; Mac (2) = Alt/GUI swap, Mac F-row without Fn, Fn+I/O/P/K/L, F5 300-pass counter. Mode 1 has no block |
| 13 | `0x1E1BCCC` | Remap targets injected (`kb_set_key_bit(dst, 1)` for all 112 slots) |
| 14 | `0x1E1BCEA` | Change detection and transport send (see Reports) |
| 15 | `0x1E1C978` | Idle/sleep timer refresh (USB: idle counter set to threshold − 10000 unless charging and configured) |
| 16 | `0x1E1C9A8` | Remaps undone, bitmap copied to `0x7911` (prev), snapshot restored |

### Fn detection, latch, bank selection

- Physical Fn = `0x7909` bit 7 (`lb.s` + sign test). Policy `g_fn_toggle_policy` (`0x7A40`, settings +22,
  command `10`, default 0).
- Policy 1 (`0x1E1A594–0x1E1A5C0`): on each Fn press edge (`g_kb_edge_flags` `0x75A8` bit 3) `g_fn_latch`
  (`0x7599`) toggles; the decompile drops this store, the disassembly shows it. Command `10` and startup clear it.
- User bank = 2 if (policy 0 and Fn held) or (policy 1 and latch set), else 1 (`0x1E1B076–0x1E1B09A`; same rule
  for macros at `0x1E1B266–0x1E1B286`). Bank 3 is never chosen. Built-in shortcuts always test physical Fn.
- Remap loop (`0x1E1B0A8`, slots 0..111): for slot i with `keymap[base+i]` ≠ 0, where base = 0x5C (bank 1) or 0xE4
  (bank 2): source code = `g_kb_keyidx_to_hid[i]` (`0x1E26464`); if the source key's bit is set, clear it and store
  dst in `0x7F08[i]`, src in `0x7F78[i]` (both 0 otherwise). The target is set at step 13, so a target can be any
  code with a bitmap index, including consumer codes E8–FD (a key can be remapped to a media key). Consumer
  positions (indices 113+) cannot be remap sources.
- Precedence: step-5 built-ins (lighting, OS mode, connection, Fn+Esc) beat a bank-2 remap of the same key; a
  bank-2 remap of an F-key or I/O/P/K/L beats the step-12 conversion (its source bit is gone by then).
- The bank is re-evaluated every pass: releasing Fn while a bank-2-remapped key is held switches that key to its
  bank-1 meaning mid-press (host sees dst released, base key pressed) [static].

### Macros

- Storage: 124-byte records in USERIF pages (`macro_calc_slot_addr` `0x1E19E5C`, layout in
  [../data-tables.md](../data-tables.md) §1); enable bitmaps at keymap record +41/+58/+75 (17 B each, bit =
  bitmap index − 1). Upload: commands `00`/`01`/`02` ([../protocol-spec.md](../protocol-spec.md) §4).
- Record: `+0` bank (`&3`), `+1` trigger code, `+2` repeat count, `+3` event count (≤ 60), `+4..+123` events of 2
  bytes (code, action). Action bit 7 = release (else press), bits 5–6 = unit {10, 50, 100, 1000}, bits 0–4 =
  amount; delay = amount × unit **ticks** (≈ ms; max 31,000). Command `02` uses `+4` (the first event's code) as the
  enable flag (`g_macro_upload_enable` `0x80CC`): uploading a record whose first code is 0 disables the macro.
- Trigger (`0x1E1B260`): `g_macro_trigger_key` from step 7 (the last new press in index order this pass); bank as
  above; if its enable bit is set: clear its bit, `macro_calc_slot_addr`, `cfg_userif_page_read(page << 12)` (a
  4 KB flash read inside the pass), copy the 124 bytes to `g_macro_record` (`0x8144`), repeat = `+2`, events = `+3`,
  cursor = 4, delay 0, clear the 10 active slots. A new trigger restarts any running macro.
- Executor (`0x1E1B346`, once per pass): while `g_macro_delay` ≠ 0 re-inject all active slots. When it reaches 0 and
  events remain: take (code, action); press → put code in the first free of the **10 active-key slots**
  `g_macro_active_keys` (`0x7865`, ignored if all 10 are taken); release → zero the slot holding that code; load the
  delay; inject all slots; cursor += 2. When events and delay are both 0: if repeat ≥ 2, repeat −1 and restart from
  `+4` with cleared slots, else stop. Slots not released by the record are dropped when the macro ends (no longer
  injected). Consumer codes in a macro reach the consumer report because they go through the same bitmap.
- Quirks [static]: in lighting effects 6 and 8 the trigger is only recorded if the reactive-lighting queue (8
  entries) has a free slot, so macros can be missed while many keys are pressed; codes without a macro page group
  (data-tables §1) can't trigger; `g_macro_page` 15 (invalid) still reads page `0xF000`.

### Built-in shortcuts and Mac/Windows mode

Full list with actions: [../data-tables.md](../data-tables.md) §1 "Built-in shortcuts" and `kb_fn_shortcuts.csv`.
Execution: lighting/connection/OS keys at step 5 (edge-triggered, hold thresholds 2001 passes), F-row/navigation
conversions at step 12 (level-triggered each pass, `g_fn_frow_suppress` `0x760C` tracks converted keys).
OS mode `g_kb_os_mode` (`0x7588`, settings +13): 0 Windows (Fn+S), 2 Mac (Fn+A). Win lock `g_kb_win_lock`
(`0x7587`, Fn+LGUI, Windows only) clears LGUI (`0x7908` bit 6), RGUI and Application bits each pass.

### Knob

- Encoder: A = `PR0` (`rtc_port_pr_read(0)`, P33 register `0x8098` bit 0), B = PB2 (bit 2 of port B). Sampled four
  times at the start of every scan pass; all four must agree and differ from the last state. History
  `g_knob_quadrature_state` (`0x75B5`) = (old & 0xF) << 2 | AB: `0x07`/`0x38` → direction −1, `0x0B`/`0x34` → +1
  (`g_knob_direction` `0x75A9`); one event per half cycle (00→11 or 11→00). Each event also resets the idle timer.
- Button = matrix r6c17 (code EB, `0x790C` bit 1) [device, 2026-10-20]. While held its bit is cleared (never sent
  directly) and `g_knob_hold_counter` (`0x7614`) counts passes up to 2001. Release before 2001: media mode →
  inject EB (mute) for one pass (a tap sent on release); lighting mode → next effect 0..13 (`0x1E1C1FC`). Reaching
  2001 (`0x1E1A476`, `0x1E1A49C`): toggle `g_knob_media_mode` (`0x758A`) once per hold (edge bit 2 of `0x75A8`),
  copy to settings +15, post `FLA` 7 (save item 3), display hold-off 100; no click action.
- Rotation: media mode → inject EA (+1, volume up, `0x1E1A512`) or E9 (−1, volume down, `0x1E1A52A`) for 6 passes
  (`g_knob_pulse_count` `0x75AA`), then clear the direction; a detent arriving inside those 6 passes merges into the
  same press. Lighting mode → brightness ±1 within 0..4, `FLA` 5 save, display hold-off 50.
- Time: 2001 passes = 2.67 s (measured pass rate 750/s, 2026-12-05; see "Pass rate").
- Default: media mode (factory defaults); the owner switched to lighting mode on 2026-10-20 [device]; back in media mode
  on 2026-12-05 (AE10 read `0x758A` = 1, settings +15 = 1 in the readback) [device].

### Consumer keys

`hid_build_consumer_report` (`0x1E1A238`) turns bitmap bytes 14..16 into report `03 lo hi` at `0x7638`: one usage
only; when several bits are set the last test wins (priority: `0x790D` bits 7..0 over `0x790C` over `0x790B`).
Usage list: [../data-tables.md](../data-tables.md) §1. Sent only when the 3 bytes differ from `0x75DD..0x75DF`.

## Reports

**Send gate** (step 14, `0x1E1BCEA`): compare bitmap bytes `0x78FD..0x790D` with the previous pass (`0x7911`,
`g_kb_matrix_changed` `0x76F4`); unchanged → no report. While `g_bat_low_flag` (`0x76E8`, see
[power-battery.md](power-battery.md)) is set nothing is sent (all released was sent when it was set). Then the
20-byte packet is compared with `g_kb_24g_packet_prev` (`0x7924`) and copied there. So reports go out **only on
change**: there is no firmware key repeat (the host repeats) and no periodic resend. Then by `g_link_mode & 3`
(`0x7576`): 3 USB (`0x1E1BDA8`), 1 2.4G (`0x1E1C05C`), 2 Bluetooth (`0x1E1C0F4`).

### USB (mode 3)

- Skipped while `g_usb_set_feature` (`0x7658`) ≠ 0. If the bus is suspended (`link_usb_get_bus_state` = 1):
  `usb_request_remote_wakeup` (`0x1E1463C`) and `g_usb_remote_wakeup_sent` (`0x76E4`) = 1, no report. If EP1's TX
  FIFO is still busy (`usb_read_txcsr(1)` bit 0) the pass is skipped, and because the "previous" copies were
  already updated that change is not resent later [static; possible dropped report under fast typing].
- Report build: `kb_build_key_report` (`0x1E19FAC`) walks bitmap bytes 0..13 → `0x8240` (`[0]` modifiers via
  `0x1E25790`, keys from `[2]`, codes from `g_kb_bitmap_idx_to_hid` `0x1E25B84`); `kb_report_keep_key_order`
  (`0x1E1A078`) merges into `g_kb_report_ordered` (`0x81C0`, 128 B) so held keys keep their slot and new keys are
  appended.
- **EP1 `0x81`, boot keyboard, no report ID, 8 bytes**: `mods, 00, k1..k6` = `0x81C0[0..7]` copied to `0x7855`,
  sent with `usb_ep_intr_write(0, 1, 0x7855, 8)` when it differs from `0x785D`.
- If the host's first device-descriptor request asked for 8 bytes (`g_usb_host_desc8_first` `0x7650` = 1), only EP1
  is used (6KRO). Otherwise (wLength 64) also **EP3 `0x83`** (composite interface, 64-byte writes):
  - ID 1 (`0x7BB4`): `01 00 00` + `0x81C8..0x8204` = ordered keys 7..67, sent when it differs from `0x7BF4`;
  - ID 4 (`0x7C34`): `04 00 00` + `0x8205..` = ordered keys 68.. (bytes 61..63 zeroed), vs `0x7C74`;
  - ID 3 consumer: `03 lo hi`, 3 bytes, vs `0x75DD`. IDs 2 (system control) and 6 (vendor) are never sent.
  So USB is effectively full NKRO: 6 keys + modifiers in the boot report, the rest in ID 1/4 arrays.
- Release-all (`hid_usb_send_all_released` `0x1E19D64`): EP1 zeros, then EP3 `01`+zeros (64), `04`+zeros (64),
  `03 00 00`.

### 2.4G (mode 1)

- Requires `g_link_connecting_channel` (`0x7572`) = 0, `g_link_blink_period` (`0x75FC`) = 0 and a connection
  handle; notified only when `g_link_ble_secured` (`0x76B8`) bit 0 is set.
- Packet (`g_kb_24g_packet` `0x78FC`, 20 bytes), sent as an ATT notification on the HID report characteristic
  index 3 = handle `0x0032` (the dongle subscribes to it; it is not a standard HID report):

  | Byte | Content |
  |---|---|
  | 0 | header: base 0, `|0x05` when bitmap bytes 0..13 are non-zero, or once after they all clear (`g_kb_release_pending` `0x759F` bit 0); `|0x09` when consumer bytes are non-zero, or once after they clear (bit 1). Both → `0x0D` |
  | 1..17 | key bitmap bytes 0..16 (keyboard indices 1..112, consumer indices 113..136) |
  | 18 | `0x790E`, unused (0) |
  | 19 | checksum = sum of bytes 1..17, mod 256 (header and byte 18 excluded) |

  The dongle converts the bitmap to host reports; its tables are not in this firmware.
- Release-all: header `0x0D`, 19 zero bytes, same handle.
- Battery `0E` replies share this handle (20 bytes, `AA 55 CC 33 0E level x`; [../protocol-spec.md](../protocol-spec.md) §5).

### Bluetooth (mode 2)

- Same connecting/blink gate. Buffers `0x52F8/0x5300/0x5308/0x5310` zeroed, report built and ordered as for USB.
- **ID 1, handle `0x27`, 8 bytes**: `0x81C0[0..7]` (mods, 0, 6 keys). Those 6 keys are then removed from the
  bitmap (`kb_clear_key_bit`) and the remaining keys packed into bitmap reports:
  **ID 3, handle `0x32`, 8 bytes** (byte 0 = 0, bytes 1..7 = usages 0x00–0x37, bit n = usage n);
  **ID 4, handle `0x36`** (usages 0x30–0x67); **ID 5, handle `0x3A`** (0x68–0x9F). ID 4/5 are declared as 7-byte
  reports in the BLE report map but notified with 8 bytes (ID 5: `0x1E1C916`) [static; host tolerance untested].
- **ID 6, handle `0x3E`, 2 bytes**: consumer usage lo, hi (only if `g_link_ble_secured`).
- Each report is notified only when it differs from its last-sent copy (`0x52D4/0x52DC/0x52E4/0x52EC/0x52F4`), each
  through `hid_ble_notify_report` (`0x1E19BBE`, needs `g_link_report_holdoff` `0x7606` = 0) and followed by
  `hid_report_pacing_delay` (`0x1E1A3F0`): busy-wait 8 `usr_jiffies` (`usr_jiffies` += 2 per TIMER1 tick, SDK `delay_2ms`
  style, so ≈ 8 ms [static, unit medium]) while the user timer runs. A pass that changes all four keyboard reports
  can block for ~32 ms, during which further scan events pile up or are dropped.
- Release-all: zero all last-sent copies and notify 1, 3, 4, 5 (8 B) and 6 (2 B).
- `hid_send_all_released` (`0x1E19DA0`) is called before channel switches, on entering low battery and from Fn
  connection keys.

## Keymaps and macros

- Keymap record at RAM `0x8804` (header `12 34 56 78 66` written by factory defaults and checked at startup,
  decompile line ~41172), saved as syscfg item 5 (500 bytes). `kb_keymap_calc_index` `0x1E1CDE4` (bases 92/228/364,
  sentinel 500). Layout: [../data-tables.md](../data-tables.md) §1. Record bytes 5..40 (36 B) have no reader or
  writer besides whole-record copies [static, medium] and are persisted with item 5.
- Remap Caps Lock → Esc was demonstrated and restored on the device [device, 2026-10, see
  [../device-and-access.md](../device-and-access.md)].

## Fn layer

Physical Fn, or the Fn latch when policy = 1, selects bank 2 for user remaps and macros (see "Fn detection");
built-in shortcuts always use physical Fn. Fn policy byte at settings `+0x16`.

## How to build new input features

Constraints that apply to every design: the scan pass runs in the `app_core` task (not an ISR), but it can't take
long (the event pool drops passes); all key injection is per pass and undone at exit; patch state needs heap or a
proven-dead variable ([../patching-guide.md](../patching-guide.md) §3); hooks follow the methods in §4 of that guide.

- **Hook for a layer / tap-hold / chord engine**: patch the 4-byte `call 0x01E1A420` at `0x1E1E1F4` (in
  `kb_app_event_handler`) to a blob that (1) saves the 17 raw bitmap bytes `0x78FD..0x790D`, (2) rewrites the bitmap
  (resolve tap-hold, chords, layer → target codes, using its own timers counted in ticks, e.g. from `usr_jiffies`),
  (3) calls `kb_process_keys`, (4) restores the raw bytes. Step 4 is required: the debounce only clears a bit on a
  physical release edge, so an injected bit left in the bitmap would stick. Because `kb_process_keys` snapshots
  on entry, the blob's output is seen by remaps, macros, Fn shortcuts and all three transports, and change
  detection works unchanged. Tap-hold needs per-key state (press time, decided flag) and must release the same
  target it pressed even if the layer changed; the ghost bail-out also skips the blob's timing for that pass.
- **Third layer with existing storage**: bank 3 (record +364, macro map +75, macro pages 8–11) is already written by
  commands `04`/`02`. Selecting it needs two code changes: the bank base at `0x1E1B094` (`mov r0,#0xe4` /
  `mov r0,#0x5c`, then `sh r0,[r12+0xaa]`; `0x16C` doesn't fit the 2-byte form, so call a blob) and the macro bank
  at `0x1E1B266–0x1E1B286` (`r6` = 1 or 2 → allow 3). The selector (e.g. Fn+RAlt, or a latch) is new code.
- **More remap slots / bigger tables**: the loop covers 112 slots (`if (r5 != #0x70)` at `0x1E1B114`); slots
  112–135 of each 136-byte bank exist in the record but are unused, so consumer-key sources (knob, media keys)
  could be remapped by raising the limit to `0x88`: the slot→source table `0x1E26464` already holds the consumer
  codes there (slots 113–133 = F3 F4 F5 F6 F7 F8 F1 F0 EB E9 EA ED EC EE EF E8 F2 F9 FA FC FD; 112, 134, 135 = FF).
  Knob injection (steps 2–3) runs before step 8, so a raised limit would also let bank remaps retarget the knob
  codes E9/EA/EB (a configuration-only knob remap once the limit is patched) [static; untested]. Spare persisted bytes: record +5..+40 (36 B, item 5) for new
  per-key options (e.g. tap-hold bitmap + timeout). More macro space would need new USERIF pages (pages 12+; the
  palettes use `0xC000`); records are capped at 60 events by the 124-byte slot and `g_macro_cursor` (u8).
- **Knob media keys** (cross-checked with [../patching-guide.md](../patching-guide.md) §5, bytes confirmed in
  `instructions.tsv`): `0x1E1A4F2` `78 2b` (EB) → `78 2e` (EE, play/pause, sent on release); `0x1E1A512` `78 2a`
  (EA) → `78 2f` (EF next); `0x1E1A52A` `78 29` (E9) → `78 2d` (ED previous). Each turn becomes one 6-pass tap, so one
  detent = one track; detents within 6 passes merge. Hold threshold: both compares `0x1E1A476` and `0x1E1A49C`
  (`0x7D1`) must change together. Lighting mode is unaffected (other branch).
- **Per-key repeat, acceleration, or anything sent without a bitmap change** must also force a send: the gate at
  `0x1E1BCEA` drops passes whose bitmap equals the previous one.

## Open points

- Pass rate measured (750/s, 2026-12-05): a debounce pass is 1.33 ms, so press 3/5/7 passes = 4.0/6.7/9.3 ms, release 17 passes = 22.7 ms.
- Whether keys pressed during a ghost-discarded pass leave a phantom bit (Scan step 4); USB report loss when EP1 is
  busy; host handling of 8-byte BLE ID 4/5 notifications.
