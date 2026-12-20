# Firmware data tables

Status: [static], extracted 2026-12-05 from the original app `firmware/GK10-Lite-98-app.bin` (SHA-256 `68084a74…5d2d5275`)
by scripts that read the .bin (no device access). Addresses are runtime (file offset + `0x1E00120`). Code-site
evidence comes from the 2026-12-04 decompile; the scripts re-read every value from the .bin, and every decoded
instruction immediate is cross-checked against `output/instructions.tsv`.

**Files**: `research/full-decompile-20261204/tables/` — regenerate everything with `python run_all.py` (Python 3, stdlib only).

| Area | Script | Outputs |
|---|---|---|
| Keyboard | `extract_keyboard.py` | `kb_layout.csv` (one row per key), `kb_matrix.csv` (8×20 scan grid with pins), `kb_keycodes.csv`, `kb_keymap_slots.csv`, `kb_fn_shortcuts.csv`, `kb_consumer_keys.csv`, `kb_macro_slots.csv`, `kb_tables.json` (raw tables, knob, keymap record) |
| USB | `extract_usb.py` | `usb_descriptors.json`, `usb_strings.csv`, `hid_report_descriptors.txt` (all four report descriptors decoded item by item, incl. the BLE report map) |
| BLE | `extract_ble.py` | `ble_gatt_db.csv` (all 101 ATT entries with static values), `ble.json` (report refs, notify handles, PnP/HID info, conn params, advertising) |
| Battery / power | `extract_power.py` | `battery_level_table.csv` (663 rows), `battery_level_runs.csv`, `power_tables.json` |
| Lighting | `extract_lighting.py` | `lighting.json`, `rgb_key_zones.csv` |
| System | `extract_system.py` | `sys_tasks.csv`, `sys_irqs.csv`, `sys_syscfg_items.csv`, `system.json` (VM/USERIF layout, settings block) |

Shared helpers (`gk10common.py`): address conversion, pi32v2 immediate decoders (the `mov rN,#imm8` decoder was
checked against all 5,551 such instructions in the listing), HID usage names, a HID report-descriptor parser.

## 1. Keyboard

### Tables

| Table | Address (file) | Size | Format | Confidence |
|---|---|---|---|---|
| Scan position → keycode (`g_kb_matrix_pos_to_keycode`) | `0x1E26612` (`0x264F2`) | 160 | u8[8 rows][20 cols] | high |
| Keycode → bitmap index (`g_kb_hid_to_matrix_idx`) | `0x1E26769` (`0x26649`) | 256 | u8, 1-based bit in `g_kb_matrix_bitmap` `0x78FD` (17 bytes); 0 = unsupported | high |
| Bitmap index → report HID (`g_kb_bitmap_idx_to_hid`) | `0x1E25B84` (`0x25A64`) | 136 | u8; `kb_report_add_key` | high |
| Keymap slot → remap source key (`g_kb_keyidx_to_hid`) | `0x1E26464` (`0x26344`) | 136 | u8; slots 0..111 used by the remap loop `0x1E1B0A8` | high |
| Bitmap index → keycode (`g_rgb_bitmap_to_keycode_tbl`) | `0x1E264EC` | 136 | u8; new presses → macro trigger (all effects) and `g_rgb_keypress_queue` in effects 6/8 (`0x1E1AF80`, [subsystems/keyboard.md](subsystems/keyboard.md)) | high |
| Modifier bits | `0x1E25790` | 32 | u32[8] = 1,2,4…0x80 for E0..E7 | high |
| Keycode → LED zone (`g_rgb_key_zone_tbl`) | `0x1E26867` | 256 | u8 zone 1..9 (see §5) | medium (meaning) |

- **Matrix**: 8 rows driven low one at a time (PB11, PB10, PB9, PB8, PB7, PB6, PB5, PB4 = rows 0..7, sequence in
  `kb_app_event_handler`), 20 active-low column inputs (PA0–PA9, PA12, PA13, PC0, PA14, PC1, PA15, PC2, PC3, PC4,
  PC5 = columns 0..19, `kb_matrix_read_columns` `0x1E194EE`). Position = row×20 + column.
- The grid holds 130 distinct codes but also 23 **duplicate positions** (e.g. B, 5, 6, F3, 1, 3 appear in rows 1 and 2;
  F2 four times) plus JIS/ISO keys (Ro, Yen, Henkan, Muhenkan, Kana, NonUS `\`/#) and 17 dedicated consumer-key
  positions. It looks like a generic Shinetek table covering several layouts; which positions are wired on the GK10
  Lite 98 is unknown [hypothesis] (a physical key test would settle it).
- **Keycodes**: 0x04..0xE7 are HID keyboard usages; firmware-internal codes are 0xDF = Fn (bitmap `0x7909` bit 7) and
  0xE8..0xFD = consumer keys (table below). Knob turns/press inject E9/EA/EB through the same bitmap.

### Keymap record (syscfg item 5, RAM `0x8804`, 500 B)

`+0..4` header `12 34 56 78 66` (factory defaults `0x1E17F42`; rest zero = no remaps) · `+41/+58/+75` macro-enable
bitmaps for banks 1/2/3 (17 B) · `+92/+228/+364` remap banks 1/2/3, one byte per slot (`kb_keymap_slots.csv`; slot =
bitmap index − 1, value 0 = not remapped). `kb_process_keys` applies **only bank 1 (base 92) or bank 2 (base 228,
while Fn is held or the Fn latch is set)**: the only bases loaded at `0x1E1B094` are `0x5C`/`0xE4`, so bank 3 is
written by command 04 but never used [static, high].
Quirk: slot 98 (the Application key's slot) has remap source `0xDF` (Fn) instead of `0x65`, so a remap stored for
Application is triggered by Fn, not by Application [static; untested].

### Consumer keys (`hid_build_consumer_report` `0x1E1A238`; USB report ID 3, BLE report ID 6)

| Code | Usage | Code | Usage | Code | Usage |
|---|---|---|---|---|---|
| E8 | 0x0183 media player | EF | 0x00B5 next | F6 | 0x0227 AC Refresh |
| E9 | 0x00EA volume − | F0 | 0x018A email | F7 | 0x0221 AC Search |
| EA | 0x00E9 volume + | F1 | 0x0223 AC Home | F8 | 0x022A AC Bookmarks |
| EB | 0x00E2 mute | F2 | 0x0192 calculator | F9 | 0x0194 This PC |
| EC | 0x00B7 stop | F3 | 0x0224 AC Back | FA | 0x006F brightness + |
| ED | 0x00B6 previous | F4 | 0x0225 AC Forward | FC | 0x0070 brightness − |
| EE | 0x00CD play/pause | F5 | 0x0226 AC Stop | FD | 0x02A0 show all apps |

FB has no usage; bitmap bit 135 maps to 0x00CF (voice command) but no keycode points to it.

### Built-in shortcuts (`kb_fn_shortcuts.csv`, `kb_process_keys` `0x1E1A420`)

Hold thresholds are 2001 scan passes (compare sites `0x1E1A600`, `0x1E1ACDC`, `0x1E1AD4A`, `0x1E1AEA4`); built-in
shortcuts test the **physical** Fn key, not the configurable latch.

- **Fn + key, any OS**: Esc (hold) = factory reset (CST event 6 → `proto_cmd_08_factory_reset`) · Backspace = lights
  off/on · Enter = next effect 0..13 · `-`/`=` = effect direction 0/1 (not in effects 1, 4, 5, 9) · `\` = next colour
  0..7 · Up/Down = brightness ± (0..4) · Right/Left = speed ± (0..4, not effect 3) · Home = effect 14 (custom
  palette); Fn+Home again toggles palette-edit mode, in which Left/Right pick slot 0..7 and Up/Down cycle its colour;
  leaving saves the palette (FLA 9) · S = Windows mode (OS mode 0) · A = Mac mode (OS mode 2) · LGUI = Win-key lock
  (Windows mode only; filters both GUI keys and Application).
- **Connections**: BT mode: Fn+1 / Fn+2 = BT channel 1/2 on release, hold = new pairing on that channel; 2.4G mode:
  Fn+3 = dongle channel, hold = 2.4G pairing [static, medium]. No Fn+3 → BT3 path was found.
- **Windows mode, Fn + F-row**: F1 media player, F2 vol −, F3 vol +, F4 mute, F5 stop, F6 previous, F7 play/pause,
  F8 next, F9 email, F10 AC Home, F11 GUI+L, F12 This PC. Plain F-keys are F1–F12.
- **Mac mode, F-row without Fn**: F1 brightness −, F2 brightness +, F3 GUI+Alt+D, F4 GUI+Space, F5 GUI+Space
  (repeats after a 300-pass counter), F6 GUI+Shift+4, F7 previous, F8 play/pause, F9 next, F10 mute, F11 vol −,
  F12 vol +. Fn keeps F1–F12. Mac mode also swaps Alt/GUI.
- **Both modes**: Fn+I PrintScreen, Fn+O ScrollLock, Fn+P Pause, Fn+K Home, Fn+L End.

### Knob (`kb_tables.json` → `knob`)

Media mode (factory default): direction +1 → code EA = volume up (site `0x1E1A512`), −1 → code E9 = volume
down (`0x1E1A52A`), press → code EB = mute (`0x1E1A4F2`); each pulse is held 6 passes. Lighting mode: rotate = brightness ±
(0..4), press = next effect **0..13** (13 wraps to 0). Hold 2001 passes (`0x1E1A476`/`0x1E1A49C`) toggles the mode.

### Macro storage (`kb_macro_slots.csv`)

Transcribed from `macro_calc_slot_addr` `0x1E19E5C`: USERIF page = (bank−1)×4 + group, 124-byte slots; group 0 =
codes 0x04–0x23, 1 = 0x24–0x43, 2 = 0x44–0x63, 3 = 0x64/0x65, 0x85, 0x87–0x8B, 0x90/0x91, 0xDF–0xE7. Other codes
(incl. the consumer codes) cannot hold macros.

### Readable layout (`kb_layout.csv`)

One row per distinct keycode in the scan grid, in scan order. "also" lists duplicate grid positions. The Fn column
shows built-in functions (Win/Mac = OS mode; "Fn, BT" = only in Bluetooth mode). LED zone from `0x1E26867`.

| Key | Code | HID usage | Row | Col | Fn / built-in function | LED zone |
|---|---|---|---|---|---|---|
| Space | 2C | Kbd 0x2C | 0 | 0 |  | 3 |
| A | 04 | Kbd 0x04 | 0 | 1 | Fn: Mac mode | 2 |
| Tab | 2B | Kbd 0x2B | 0 | 2 |  | 1 |
| S | 16 | Kbd 0x16 | 0 | 3 | Fn: Windows mode | 2 |
| D | 07 | Kbd 0x07 | 0 | 4 |  | 2 |
| W | 1A | Kbd 0x1A | 0 | 5 |  | 2 |
| E | 08 | Kbd 0x08 | 0 | 6 |  | 2 |
| Q | 14 | Kbd 0x14 | 0 | 7 |  | 2 |
| B | 05 | Kbd 0x05 | 0 | 8 (also r1c8 r2c8) |  | 3 |
| V | 19 | Kbd 0x19 | 0 | 9 |  | 3 |
| R | 15 | Kbd 0x15 | 0 | 10 |  | 3 |
| T | 17 | Kbd 0x17 | 0 | 11 |  | 3 |
| Application | 65 | Kbd 0x65 | 0 | 12 |  | 5 |
| LCtrl | E0 | Kbd 0xE0 | 0 | 13 |  | 1 |
| LShift | E1 | Kbd 0xE1 | 0 | 14 |  | 1 |
| F | 09 | Kbd 0x09 | 0 | 15 |  | 3 |
| C | 06 | Kbd 0x06 | 0 | 16 |  | 2 |
| Z | 1D | Kbd 0x1D | 0 | 17 |  | 2 |
| X | 1B | Kbd 0x1B | 0 | 18 |  | 2 |
| CapsLock | 39 | Kbd 0x39 | 0 | 19 |  | 1 |
| I | 0C | Kbd 0x0C | 1 | 0 | Win Fn: PrintScreen; Mac Fn: PrintScreen | 4 |
| F4 | 3D | Kbd 0x3D | 1 | 1 | Win Fn: Mute; Mac: LGUI + Space | 3 |
| `` ` `` | 35 | Kbd 0x35 | 1 | 2 |  | 1 |
| - | 2D | Kbd 0x2D | 1 | 3 | Fn: direction 0 | 5 |
| = | 2E | Kbd 0x2E | 1 | 4 | Fn: direction 1 | 5 |
| Backspace | 2A | Kbd 0x2A | 1 | 5 | Fn: lights on/off | 6 |
| L | 0F | Kbd 0x0F | 1 | 6 | Win Fn: End; Mac Fn: End | 4 |
| J | 0D | Kbd 0x0D | 1 | 7 |  | 4 |
| 5 | 22 | Kbd 0x22 | 1 | 9 (also r2c9) |  | 3 |
| 6 | 23 | Kbd 0x23 | 1 | 10 (also r2c10) |  | 3 |
| F3 | 3C | Kbd 0x3C | 1 | 11 (also r2c11) | Win Fn: Volume Up; Mac: LGUI + LAlt + D | 2 |
| G | 0A | Kbd 0x0A | 1 | 12 |  | 3 |
| K | 0E | Kbd 0x0E | 1 | 13 | Win Fn: Home; Mac Fn: Home | 4 |
| U | 18 | Kbd 0x18 | 1 | 14 |  | 4 |
| F1 | 3A | Kbd 0x3A | 1 | 15 | Win Fn: Media player; Mac: Brightness Down | 2 |
| 3 | 20 | Kbd 0x20 | 1 | 16 (also r2c16) | Fn, 2.4G: 2.4G (hold: pair) | 2 |
| 1 | 1E | Kbd 0x1E | 1 | 17 (also r2c17) | Fn, BT: BT1 (hold: pair) | 1 |
| 2 | 1F | Kbd 0x1F | 1 | 18 | Fn, BT: BT2 (hold: pair) | 2 |
| Intl1 (Ro) | 87 | Kbd 0x87 | 2 | 0 (also r3c1) |  | 9 |
| O | 12 | Kbd 0x12 | 2 | 1 | Win Fn: ScrollLock; Mac Fn: ScrollLock | 4 |
| F7 | 40 | Kbd 0x40 | 2 | 2 | Win Fn: Play/Pause; Mac: Previous Track | 4 |
| F8 | 41 | Kbd 0x41 | 2 | 3 | Win Fn: Next Track; Mac: Play/Pause | 4 |
| F9 | 42 | Kbd 0x42 | 2 | 4 (also r3c4) | Win Fn: Email; Mac: Next Track | 5 |
| F11 | 44 | Kbd 0x44 | 2 | 5 | Win Fn: LGUI + L; Mac: Volume Down | 5 |
| F12 | 45 | Kbd 0x45 | 2 | 6 | Win Fn: This PC; Mac: Volume Up | 6 |
| F10 | 43 | Kbd 0x43 | 2 | 7 | Win Fn: AC Home; Mac: Mute | 5 |
| Up | 52 | Kbd 0x52 | 2 | 12 | Fn: brightness + (edit: colour) | 6 |
| P | 13 | Kbd 0x13 | 2 | 13 (also r3c13 r4c13 r5c13) | Win Fn: Pause; Mac Fn: Pause | 5 |
| F6 | 3F | Kbd 0x3F | 2 | 14 | Win Fn: Previous Track; Mac: LGUI + LShift + 4 | 4 |
| F5 | 3E | Kbd 0x3E | 2 | 15 | Win Fn: Stop; Mac: LGUI + Space (repeats) | 3 |
| (This PC) | F9 | Cons 0x0194 | 2 | 18 |  | 6 |
| LGUI | E3 | Kbd 0xE3 | 3 | 0 | Win Fn: Win lock | 1 |
| Y | 1C | Kbd 0x1C | 3 | 2 |  | 3 |
| 4 | 21 | Kbd 0x21 | 3 | 3 |  | 2 |
| PrintScreen | 46 | Kbd 0x46 | 3 | 5 |  | 6 |
| ScrollLock | 47 | Kbd 0x47 | 3 | 6 |  | 6 |
| Intl3 (Yen) | 89 | Kbd 0x89 | 3 | 7 |  |  |
| NumLock | 53 | Kbd 0x53 | 3 | 8 |  | 7 |
| KP / | 54 | Kbd 0x54 | 3 | 9 |  | 7 |
| KP * | 55 | Kbd 0x55 | 3 | 10 |  | 8 |
| KP - | 56 | Kbd 0x56 | 3 | 11 |  | 8 |
| Left | 50 | Kbd 0x50 | 3 | 12 | Fn: speed - (edit: prev slot) | 6 |
| F2 | 3B | Kbd 0x3B | 3 | 14 (also r4c14 r6c14 r7c14) | Win Fn: Volume Down; Mac: Brightness Up | 2 |
| (AC Back) | F3 | Cons 0x0224 | 3 | 15 |  | 6 |
| (Volume Up) | EA | Cons 0x00E9 | 3 | 16 |  | 6 |
| (Previous Track) | ED | Cons 0x00B6 | 3 | 17 |  | 6 |
| (Play/Pause) | EE | Cons 0x00CD | 3 | 18 |  | 6 |
| (AC Home) | F1 | Cons 0x0223 | 4 | 0 |  | 6 |
| NonUS `\` | 64 | Kbd 0x64 | 4 | 1 |  | 1 |
| End | 4D | Kbd 0x4D | 4 | 2 |  | 6 |
| [ | 2F | Kbd 0x2F | 4 | 3 |  | 5 |
| ] | 30 | Kbd 0x30 | 4 | 4 |  | 5 |
| Home | 4A | Kbd 0x4A | 4 | 5 | Fn: custom palette / edit | 6 |
| Pause | 48 | Kbd 0x48 | 4 | 6 |  | 7 |
| `\` | 31 | Kbd 0x31 | 4 | 7 | Fn: next colour | 6 |
| KP 7 | 5F | Kbd 0x5F | 4 | 8 |  | 7 |
| KP 8 | 60 | Kbd 0x60 | 4 | 9 |  | 7 |
| KP 9 | 61 | Kbd 0x61 | 4 | 10 |  | 8 |
| KP + | 57 | Kbd 0x57 | 4 | 11 |  | 8 |
| Down | 51 | Kbd 0x51 | 4 | 12 | Fn: brightness - (edit: colour) | 6 |
| Enter | 28 | Kbd 0x28 | 4 | 15 (also r5c14) | Fn: next effect | 6 |
| (Volume Down) | E9 | Cons 0x00EA | 4 | 16 |  | 6 |
| RAlt | E6 | Kbd 0xE6 | 4 | 17 |  | 5 |
| (Media player) | E8 | Cons 0x0183 | 4 | 18 |  | 6 |
| Intl5 (Muhenkan) | 8B | Kbd 0x8B | 5 | 0 (also r5c1) |  |  |
| 7 | 24 | Kbd 0x24 | 5 | 2 |  | 3 |
| 8 | 25 | Kbd 0x25 | 5 | 3 |  | 4 |
| 9 | 26 | Kbd 0x26 | 5 | 4 |  | 4 |
| Delete | 4C | Kbd 0x4C | 5 | 5 |  | 6 |
| PageUp | 4B | Kbd 0x4B | 5 | 6 |  | 6 |
| 0 | 27 | Kbd 0x27 | 5 | 7 |  | 4 |
| KP 4 | 5C | Kbd 0x5C | 5 | 8 |  | 7 |
| KP 5 | 5D | Kbd 0x5D | 5 | 9 |  | 7 |
| KP 6 | 5E | Kbd 0x5E | 5 | 10 |  | 8 |
| KP , | 85 | Kbd 0x85 | 5 | 11 |  |  |
| M | 10 | Kbd 0x10 | 5 | 12 |  | 4 |
| (AC Forward) | F4 | Cons 0x0225 | 5 | 15 |  | 6 |
| (AC Refresh) | F6 | Cons 0x0227 | 5 | 16 |  | 6 |
| (Next Track) | EF | Cons 0x00B5 | 5 | 17 (also r7c17) |  | 6 |
| RShift | E5 | Kbd 0xE5 | 5 | 18 |  | 6 |
| Intl4 (Henkan) | 8A | Kbd 0x8A | 6 | 0 (also r6c1) |  |  |
| ; | 33 | Kbd 0x33 | 6 | 2 (also r7c2) |  | 5 |
| Insert | 49 | Kbd 0x49 | 6 | 3 |  | 6 |
| ' | 34 | Kbd 0x34 | 6 | 4 |  | 5 |
| H | 0B | Kbd 0x0B | 6 | 5 |  | 3 |
| NonUS # | 32 | Kbd 0x32 | 6 | 6 |  |  |
| PageDown | 4E | Kbd 0x4E | 6 | 7 |  | 6 |
| KP 1 | 59 | Kbd 0x59 | 6 | 8 (also r7c8) |  | 7 |
| KP 2 | 5A | Kbd 0x5A | 6 | 9 |  | 7 |
| KP 3 | 5B | Kbd 0x5B | 6 | 10 |  | 8 |
| KP Enter | 58 | Kbd 0x58 | 6 | 11 (also r7c11) |  | 8 |
| LAlt | E2 | Kbd 0xE2 | 6 | 12 |  | 2 |
| Esc | 29 | Kbd 0x29 | 6 | 13 | Fn: hold: factory reset | 1 |
| (AC Stop) | F5 | Cons 0x0226 | 6 | 15 |  | 6 |
| RCtrl | E4 | Kbd 0xE4 | 6 | 16 |  | 6 |
| (Mute) | EB | Cons 0x00E2 | 6 | 17 (also r6c18) |  | 6 |
| Intl2 (Kana) | 88 | Kbd 0x88 | 7 | 0 |  |  |
| RGUI | E7 | Kbd 0xE7 | 7 | 1 |  | 6 |
| N | 11 | Kbd 0x11 | 7 | 3 |  | 3 |
| Fn (internal) | DF | none (Fn) | 7 | 4 |  | 5 |
| . | 37 | Kbd 0x37 | 7 | 5 |  | 4 |
| / | 38 | Kbd 0x38 | 7 | 6 |  | 5 |
| , | 36 | Kbd 0x36 | 7 | 7 |  | 4 |
| KP 0 | 62 | Kbd 0x62 | 7 | 9 |  | 7 |
| KP . | 63 | Kbd 0x63 | 7 | 10 |  | 8 |
| Right | 4F | Kbd 0x4F | 7 | 12 | Fn: speed + (edit: next slot) | 6 |
| (Email) | F0 | Cons 0x018A | 7 | 13 |  | 6 |
| (AC Search) | F7 | Cons 0x0221 | 7 | 15 |  | 6 |
| (AC Bookmarks) | F8 | Cons 0x022A | 7 | 16 |  | 6 |
| (Stop) | EC | Cons 0x00B7 | 7 | 18 |  | 6 |

## 2. USB (`usb_descriptors.json`, `hid_report_descriptors.txt`)

| Descriptor | Address | Size | Content | Confidence |
|---|---|---|---|---|
| Device | `0x1E25FB5` | 18 | USB 1.1, class 0, EP0 64 B, VID `1A2C` PID `B001` bcdDevice `0x0022`, iManufacturer 1, iProduct 2, **iSerialNumber 0**, 1 config | high |
| Configuration header | `0x1E257BC` | 9 | value 1, attributes `0xA0` (bus powered, remote wake-up), 100 mA; total length / interface count filled by `usb_build_config_desc` | high |
| Boot keyboard interface | `0x1E25C14` | 25 | HID subclass 1 / protocol 1, EP `0x81` IN interrupt 8 B, interval 1 | high |
| Composite interface | `0x1E25C2D` | 25 | HID subclass 0 / protocol 1, EP `0x83` IN 64 B, interval 1 | high |
| Vendor interface | `0x1E2608E` | 32 | HID, EP `0x84` IN + `0x04` OUT, 64 B, interval 1 | high |
| Report: boot keyboard | `0x1E2630A` | 65 | standard 8-byte boot report + 5 LED bits out | high |
| Report: composite | `0x1E26574` | 158 | ID 1 keyboard (mods + 62-byte key array, 63 B); ID 2 system control (power down/sleep/wake, 1 B); ID 3 consumer (16-bit usage ≤ 0x380); ID 4 = second keyboard like ID 1; ID 6 vendor page `FF01` usage `0x2F`, 3 B | high |
| Report: vendor | `0x1E26110` | 34 | page `FF02`, 64-byte input and 64-byte output (the `AA 55 CC 33` protocol) | high |
| String 1 | `0x1E261A2` | 40 | "Shinetek Technology" | high |
| String 2 | `0x1E260AE` | 32 | "Gaming keyboard" | high |
| String 0 / 3 | code `0x1E14DBE` / `0x1E14E26` | — | language `0x0409`; index 3 = 16 hex digits from RAM `0x7B3C` (not advertised: iSerialNumber is 0) | high |

HID descriptors inside the interface blocks carry report length 0; it is patched at runtime (0x41 / 0x9E / 0x22).

## 3. BLE (`ble_gatt_db.csv`, `ble.json`)

- **ATT database** `0x1E26967`–`0x1E26D7F` (1,049 B, 101 entries, JieLi/btstack `profile_data`: u16 size, u16 flags,
  u16 handle, UUID16, value); pointer stored at `0x1E0D890`. Services: GAP `0x01`–`0x07`; GATT `0x08` (Service
  Changed `0x0A`, CCCD `0x0B`); Device Information `0x0C`–`0x1E`; Battery `0x1F` (level `0x21`, notify, CCCD `0x22`);
  HID `0x23`–`0x49`; vendor `AE40` `0x4A`–`0x4F` (AE41 write `0x4C` = the `AA 55 CC 33` intercept, AE42 notify `0x4E`);
  JieLi `AE30` `0x50`–`0x5F` (AE01/AE02/AE03/AE04/AE05, AE10 `0x5F`); JieLi `AE00` `0x80`–`0x85` (RCSP).
- **HID service**: Protocol Mode `0x25`; reports `0x27` (ID 1 in), `0x2B` (ID 2 in), `0x2F` (ID 1 out, LEDs), `0x32`
  (ID 3 in), `0x36` (ID 4 in), `0x3A` (ID 5 in), `0x3E` (ID 6 in), each input with CCCD + Report Reference; Report Map
  `0x42`; Boot Mouse Input `0x44` (SDK template leftover); HID Information `0x47` = bcdHID 0x0111, country 0, flags 3;
  Control Point `0x49`.
- **Report map** `0x1E266B2`, 183 B (served by the read callback, length 0xB7): ID 1 boot-style keyboard (8 B in,
  LEDs out); ID 3 = 8 modifier bits + 56-bit key bitmap; ID 4 = bitmap of usages 0x30–0x67; ID 5 = bitmap 0x68–0x9F;
  ID 6 = consumer (16-bit). **There is no report ID 2 in the BLE map although a characteristic references it.**
- **Notify handle table** `0x1E25C5C`: u16[7], index 0 unused, 1..6 = `0x27, 0x2B, 0x32, 0x36, 0x3A, 0x3E`
  (`hid_ble_notify_report`; consumer goes out as index 6, 2 bytes).
- **Static values** served by `ble_att_read_callback`: manufacturer "SHINETEK", model "hid_keyboard", serial "000000"
  (`0x1E25E0C`), HW/FW/SW revision "0.0.1" (`0x1E25DFA`), System ID 8 × 0 (`0x1E25E36`), PnP ID `0x1E25E13` = source 2
  (USB), VID `1A2C`, PID `B001`, version `0x0022`; preferred connection parameters (`0x07`) = first tuple of
  `0x1E26040`. Connection-parameter table `0x1E26040`: (min, max, latency, timeout) = (6, 9, 100, 300),
  (12, 12, 30, 300), (6, 12, 30, 400) in 1.25 ms / 10 ms units.
- **Name / appearance**: `.data` defaults "JL_BT(BLE)" (RAM `0x4322`) and `0x03C0` (`0x4342`); at runtime appearance is
  set to `0x03C1` (keyboard) and `link_switch_channel` builds the names "Lenovo GK10 Lite" (BT) / "wireless".
- **Advertising** (built in code by `link_ble_build_adv_data` `0x1E18B88`, not a table): `02 01 06` flags,
  `03 03 12 18` (HID service), `03 19 C1 03` (appearance), then `09` complete local name if it fits (else in the scan
  response); interval `0x3C` or `0x20` × 0.625 ms.

## 4. Battery and power (`power_tables.json`, `battery_level_table.csv`)

| Table / constant | Address | Format | Values | Confidence |
|---|---|---|---|---|
| Battery level table | `0x1E258E0` (file `0x257C0`) | u8[663] percent | 10: idx 0–65, 20: 66–125, 30: 126–185, 40: 186–245, 50: 246–311, 60: 312–381, 70: 382–451, 80: 452–521, 90: 522–591, 100: 592–662 | high |
| Lookup | code `0x1E1D532`–`0x1E1D5D0` | — | avg = sum(100 samples)/100 + 40; avg < 2084 → table[0] (avg ≤ 999 → 71 % + critical flag); else index = sum/100 − 2044, clamped to 661 above 0xABA | high |
| Charge-full voltage | `0x1E25770` | u16[16] mV | 3869, 3907, 3946, 3985, 4026, 4068, 4122, 4157, 4202, 4249, 4295, 4350, 4398, 4452, 4509, 4567 | high |
| Idle threshold per sleep level | `0x1E25F64` | u32[4] | 120000, 843000, 1800000, 360000000 | high (unit medium) |
| Sleep timer per sleep level | `0x1E25F74` | u32[4] ms | 15, 30, 60 min, 100 h; levels outside 1..4 → 120000 / 900000 | high |
| ADC calibration | `adc_get_voltage` `0x1E12E68` | doubles in code | mV = raw × (1168 ± trim × 3.2) / vbg_raw, trim = bits 4..8 of `boot_info.trim_value`, sign bit 9 | high |
| Low-battery flag | `0x1E1D76A` / `0x1E1D688` | compare immediates | set at ≤ 2025, cleared at ≥ 2158 (sample units) | high |
| Full-hold counter | `0x1E1D220` / `0x1E1D224`, `0x1E1CF96` | compare immediates | "full" after 1300 updates at 100 %; plug-in at 100 % resets it to 1235 | high |

## 5. Lighting (`lighting.json`, `rgb_key_zones.csv`)

- **Effect dispatch** `0x1E1E82E`: s16[14] → modes 0..13 at `0x1E1E84A`, `…9A4`, `…9D6`, `…A36`, `…A62`, `…AAE`,
  `…B3C`, `…C88`, `…E56`, `…F88`, `0x1E1F1C6`, `…23C`, `…41C`, `…466`. Mode 14 (Fn+Home / command 0B) falls through to
  the output tail: no renderer; nothing copies the palette into the frame, so the last frame stays frozen
  ([subsystems/lighting-display.md](subsystems/lighting-display.md), 2026-12-05).
- **Effect tables**: effect 5 random tables `0x1E2639C` and `0x1E26400` (101 B each, values 1..17, used ×, &7 as slot);
  effects 6 and 8 use the key → zone table; effect 12 uses 37-step slot bitmasks `0x1E26158` (fill) / `0x1E2617D`
  (reverse) chosen by direction; effect 13 uses 11-step bitmasks `0x1E25EA9` / `0x1E25EB4` (`18 24 42 81 99 A5 C3 DB E7
  FF 00`). Bit n = slot n.
- **8 slots**: frame `0x7964` (8 × RGB, sent G,R,B); palette `0x794C` (8 × RGB). The **key → zone** table `0x1E26867`
  gives zone 1 for the left edge (Esc, `` ` ``, 1, Tab, Caps, LShift, LCtrl, LGUI), 2–5 across the main block, 6 for
  Enter/Backspace/nav/arrows/right modifiers/consumer keys, 7–8 for the numpad, 9 only for Ro. Effects 6/8 light frame
  slot index 8 − zone (0-based; zone 1 → slot 7, zone 8 → slot 0). So the 8 slots are most likely columns of the
  board, slot 0 at the numpad end [hypothesis, medium].
- **Default palettes** (`rgb_build_default_palettes` `0x1E18102`): table 1 `0x1E2628C` (21 triples: R, G, B, Y, M, C, W
  repeated) and table 2 `0x1E262CB` (R R R G G G B B B …); only the first 8 triples of each are copied. USERIF page
  `0xC000` holds, per profile p at (p−1)×0x60, four 24-byte palettes (+0x00 table 1, +0x18 table 2, +0x30 and +0x48
  table 1); only +0x00 is loaded as the active palette.
- **Colour index**: 0 red, 1 green, 2 blue, 3 R+G, 4 R+B, 5 G+B, 6 white, 7 multicolour (code, not a table).
- **Per-profile settings** (syscfg item 2, RAM `0x8610`): +0x04 colour, +0x40 brightness, +0x7C speed, +0xB8
  direction, each [3 profiles][20 modes]; saved mode per profile at `0x7A2C`/`0x7A2D`/`0x7A2E` (pointer table
  `0x1E25B78`). **Factory defaults** (`0x1E17F42`): colour 7, brightness 4, speed 2, direction 0 written to 56 of 60
  entries per table (profile 3 modes 16–19 stay 0); live state profile 1, effect 0, lights on, knob media mode.

## 6. System (`sys_tasks.csv`, `sys_irqs.csv`, `sys_syscfg_items.csv`, `system.json`)

- **Task table** `0x1E2586C` (12-byte `struct task_info`; stack in words): app_core 1/640/128, sys_event 7/256/0,
  btctrler 4/512/256, btencry 1/512/128, btstack 3/768/256, systimer 7/128/0, update 1/512/0, rcsp_task 2/640/0
  (priority/stack/queue). Identical to the SDK `apps/hid/app_main.c` table plus rcsp_task.
- **IRQs** (`request_irq` sites): 0/1 exceptions, 3 OS tick, 5 TIMER1 (`timer1_isr`), 7 TIMER3 (`sys_tick_timer_isr`,
  prio 3), 8 USB SOF, 9 USB control (`usb_irq_entry`), 10 wake-up (`wakeup_irq_handler`), 23 SARADC (`adc_isr`, prio 0),
  38 BLE RX, 39 BLE event, 45 SBC, 60 SOFT0 (context switch). 38/39 are registered twice (BT init and the
  `FE DC BA 98 24` test path).
- **syscfg / VM items** (`syscfg_read` / `syscfg_write` call sites): 1 bond record (14 B), 2 lighting table (500), 3 settings
  (32), 4 battery level (1), 5 keymap (500), 6–8 per-channel peer data (6), 9–12 per-channel records (7), 13–16
  per-channel addresses (6), 28 channel state (4), `0x1E/0x22/0x2B + link base` per-link address / peer / channel,
  `0x5D` RF trim (29), `0x66` MAC (6), `0x6D` BLE local info / SMP seed (34), `0x6E` crystal offset (6), `0x75` bond
  index (14), `0x76`–`0x7F` bond records (59 each), `0x259` RF power and `0x25F` LRC config (read-only, from the bin
  config). SDK names from `syscfg_id.h` are in the CSV.
- **Settings block** (item 3, RAM `0x7A2A`): +0 channel, +1 profile, +2..4 saved effect mode per profile, +12 Win lock,
  +13 OS mode, +14 lights off, +15 knob mode, +19 link mode, +20 debounce, +21 sleep level, +22 Fn policy.
- **VM**: records = CRC16 + id + length<<4 header + data, ids < 0x80, index `0x84B8`; area magics `0x55AAAA55`
  (active), `0xDDEEBB77` / `0xDDEEAA55` (defrag stages); defrag at 80 % full; flash ranges (reserved / in use):
  [device-and-access.md](device-and-access.md#reading-and-writing-firmware-summary).
- **USERIF** file (`mnt/sdfile/app/USERIF`): pages `0x0000`–`0xB000` macros (bank × group, see §1), `0xC000`
  palettes; RAM buffers `0x5318` (read) / `0x6318` (write).

## Corrections and open points

- Knob lighting mode and Fn+Enter cycle effects **0–13**, not 0–12 (fixed in [subsystems/keyboard.md](subsystems/keyboard.md)).
- Mode 14 is reachable from the keyboard (Fn+Home) and has a palette-edit sub-mode: it is the intended custom-palette
  mode ([open-questions.md](open-questions.md) 18 updated).
- Keymap bank 3 is never applied by the key processor (refines [subsystems/keyboard.md](subsystems/keyboard.md)).
- Open: which of the 160 grid positions exist on this model; physical order of the 8 LED slots; ~~the effect-14 render path~~ (none: frame frozen, 2026-12-05); whether BT channel 3 has a key.
