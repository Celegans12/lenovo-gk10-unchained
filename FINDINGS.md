# Findings

Everything we know about the Lenovo GK10 Lite 98, one area after another. Each bullet links the wiki page that owns the
fact (with addresses, evidence labels and sources). Addresses are runtime addresses (app file offset + `0x1E00120`).
Status as of 2026-12-20; the dated record is [wiki/log.md](wiki/log.md).

## Hardware and identity

- Lenovo 联想 GK10 Lite 三模版 98: membrane, 98 keys, rotary knob with push, 8 logical RGB slots, a small status display,
  physical switch `2.4GHz / OFF / BT`. Wired mode = switch at OFF, receiver unplugged, cable in ([device-and-access](wiki/device-and-access.md)).
- USB `1A2C:B001` "Shinetek / Gaming keyboard", bcdDevice `0x0022` (fw "0.34"); 3 HID interfaces (vendor `FF02` with 64-byte
  EP `0x84`/`0x04`, boot keyboard, composite). Receiver `1A2C:8FFF`, 4 HID interfaces.
- Chip marked "SF11" (Shinetek); the USB ROM answers as **JieLi BR23** (`4C4A:2342`, INQUIRY `BR23 / UBOOT1.00`).
  Bluetooth SIG listing 206115 names SF11 a Shinetek chip on a JieLi AC6xxx component. Exact die (AC6351B vs D) not proven.
- Flash: 512 KiB NOR, JEDEC `CD 70 13` (TsingTeng TH25D-40UB class), uniform 4 KiB erase `20h` plus a 512-byte erase `8Ah`.

## Firmware image

- Raw layout: header + top directory and JieLi's stock uboot at `0x0`; app area at raw `0x3000` (184,544 B) holding
  `app.bin` (183,340 B, CRC `68C1`) and `cfg_tool.bin`; VM settings log reserved `0x31000–0x6CFFF`; BTIF/EXIF; USERIF
  `0x6F000` (palettes, macros); `key_mac` at the end ([patching-guide §1](wiki/patching-guide.md)).
- The app area is enciphered per 32-byte block: XOR with a CRC-16-CCITT LFSR seeded `chip_key ^ (offset >> 2)`, chip key
  `8947`. The SFC decrypts on the fly; the app later opens an unencrypted window from the VM start (`0x31000`) upward.
- uboot checks metadata CRCs only, not the app payload; the app has no whole-image CRC on its startup path. Patches still
  keep `68C1` / `F2A7` by solving a few spare bits (CRC-16 is linear) ([patching-guide §1](wiki/patching-guide.md)).
- Built from JieLi's AC63 SDK with full LTO (JieLi clang 4.0.1): FreeRTOS from RAM, SDK BT controller and LE host stack,
  OEM keyboard app on top ([firmware-map](wiki/firmware-map.md), [re-approach](wiki/re-approach.md)).

## Decompile

- 1,375 functions, all named: 434 byte-exact SDK matches, 146 by compiled-code similarity, the rest from evidence in the
  code; 1,354 data labels; 690 SDK prototypes and 81 SDK global types applied ([decompile](wiki/decompile.md), [STATS](research/full-decompile-20261204/STATS.md)).
- Verified against JieLi's objdump: 55,492 of 55,493 instruction starts align, 4 display-only operand differences,
  7,802 of 7,802 branches agree in condition, registers and target.
- The public Ghidra JieLi module had encoding bugs (bit 12 ignored in ~60 rules, offsets, branch forms, halfword
  post-increment, `rep` loops); all fixed in `pi32v2_ins_gk10.sinc`. Parallel pairs `X # Y` read old register values;
  Ghidra runs Y first, which is wrong at 22 sites (documented, not fixed) ([jieli-isa](wiki/jieli-isa.md)).
- A Ghidra p-code emulator bench runs single firmware functions offline with corrections for those semantics; 45
  expectations pass ([emulation](wiki/emulation.md)).

## Keyboard input

- TIMER3 ISR at **750 Hz** (measured 750.00/s) posts one scan request per tick; the app task scans 8 rows × 20 columns,
  debounces, checks ghosting and builds reports. Measured **749.6 passes/s**: none dropped ([keyboard](wiki/subsystems/keyboard.md)).
- Debounce: press after 3/5/7 passes (command `0D` level 1/2/3 → 4.0/6.7/9.3 ms), release always 17 passes (22.7 ms).
- Three keymap banks (normal, Fn, a third unused one), macros up to 124 bytes, Fn shortcuts and the knob all go through one
  bitmap; long-presses (Fn+Esc factory reset, channel keys, knob mode) take 2,001 passes = 2.67 s. Full tables:
  [data-tables §1](wiki/data-tables.md).
- Knob: quadrature on PR0/PB2, button at matrix r6c17; media mode (volume, mute) or lighting mode (brightness, effect),
  toggled by a long press.

## Lighting and status display

- 14 effects (wave, spectrum, mirror wave, static, breathing, starlight, ripple, gradient, reactive, bouncing sweep, bar
  wave, mirror sweep, stacking, pattern) rendered in the tick ISR into a 24-byte frame, bit-banged on PB1
  ([lighting-display](wiki/subsystems/lighting-display.md)).
- **Mode 14** (Fn+Home, command `0B`) is a custom-palette mode with on-keyboard palette editing, but nothing copies the
  palette to the LEDs: it freezes the last frame. Our patch fixes that.
- Host frames `F0`/`F6` copy 54 bytes into 24-byte buffers and overrun into the USB descriptor callback table.
- The status display is driven by a 24-bit frame on PC7 with its own bit-timing state machine; it shows the battery
  number and indicator bits (caps, num, Win lock, channel, charging, low battery).

## Power, battery and links

- Battery: ADC on PC6, a 663-entry voltage → % table, smoothing ±1 per 36 averages; `bat_report_level` rounded to 10 % and
  wrote the result back (the 90 % bug; fixed on the device) ([power-battery](wiki/subsystems/power-battery.md)).
- State machines for the mode switch, BT1/BT2/BT3/2.4G channels, pairing and reconnect windows, idle → lights off →
  sleep → power-off, USB/charging interplay, all with tick counts ([link-and-power](wiki/subsystems/link-and-power.md)).
- The 2.4 GHz mode is an LE connection with a custom access address and 625 µs timing paths; the receiver relays
  `AA 55 CC 33` as ATT writes to AE41.

## Host protocol

- `AA 55 CC 33 <cmd> <payload>` on vendor HID (65-byte output reports), through the receiver, and over plain Bluetooth
  (Write Command to AE41, handle `0x004C`, intercepted in the LE controller). 20 commands, byte by byte, with their
  flash effects and risks: [protocol-spec](wiki/protocol-spec.md).
- Replies (`0E` status) exist only over USB and the receiver; Bluetooth is write-only.
- `FF EE DD CC` reboots into the mask ROM's USB download mode; `FE DC BA 98 24 <n>` starts a continuous RF carrier.
- RCSP (JieLi's app protocol on AE00) has auth and OTA but no settings command.

## Boot and recovery

- Mask ROM → uboot (byte-identical to JieLi's) → app. The ROM falls back to USB download if the header or uboot fails CRC;
  a bad app header ends in a UART upgrade wait instead ([boot-and-recovery](wiki/boot-and-recovery.md)).
- With a PC and a cable, the only way in is `FF EE DD CC` from a running app. A valid-header app that crashes before USB
  starts has no PC-cable recovery; a JieLi USB_KEY dongle plus a forced reset would close most of that gap.

## On the device

- Installed: the original app + the battery fix (6 bytes) + the AE10 diagnostic (23 bytes), verified by a full readback
  on 2026-12-05. 34 logged device actions, each with date and outcome ([device-and-access](wiki/device-and-access.md#modification-history)).
- Confirmed live on 2026-12-05: remap and lighting over Bluetooth, tick and scan rate, battery history in the settings log.

## Open

Physical LED slot order; the receiver firmware; why the owner saw ~10 s long-presses; whether TIMER3 runs through
tickless sleep. Full list: [open-questions](wiki/open-questions.md). Ruled out: [dead-ends](wiki/dead-ends.md).
