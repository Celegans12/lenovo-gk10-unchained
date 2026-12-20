# Mod ideas

Status: feasibility notes, nothing beyond the battery fixes and AE10 diagnostic is implemented. Updated 2026-12-05.
Main source: `research/firmware-mods-20261024/FINDINGS.md` (2026-10-24), plus 2026-12-04 decompile.

Constraints for any firmware mod: [patching-guide.md](patching-guide.md) (image format, checksums, anti-clone checks,
free space, hook points) and the flashing procedure in [device-and-access.md](device-and-access.md).

| Idea | What it needs | Confidence |
|---|---|---|
| Better remap/macro editor (PC side) | existing vendor commands; enforce 124-byte macro limit and balanced releases | high, no firmware change; normal-bank remap demonstrated |
| Custom Fn layer | bank 2 already exists; tooling to write it | medium: bank 2 needs a device test |
| Knob: track skip on rotate, play/pause on click | small patch at the knob injection sites in `kb_process_keys`; calibrate hold time in scan iterations | high (localised patch) |
| Standalone RGB effects (comet, breathing…) that run over Bluetooth | add a case to the 14-way effect switch in `sys_tick_timer_isr`, or reuse mode 14 | medium; slot→key mapping unknown |
| PC-reactive lighting | a bounded 24-byte F0 handler first (current one overruns, see lighting page), then a companion | medium |
| Status lighting (caps/num, connection, battery warnings) | hooks in key/status/event paths | medium |
| Wireless power profiles (dim RGB on battery, lights off before sleep) | mode-dependent defaults; separate lighting-idle and sleep timers exist | medium; savings need measurement |
| Diagnostic dashboard | the installed AE10 export + a host decoder | high, no new flash |
| Temporary number on the display (layer/brightness) | override the outgoing display word, not `g_battery_level` | conditional on receiver behaviour |
| Tap/hold, chords, more layers | a new input engine | large project |
| Configuration over Bluetooth | **already in the firmware**: writes to characteristic AE41 (handle 0x4C) go into the same command path as USB ([protocol-spec.md](protocol-spec.md)); Bluetooth gives no reply | [device, 2026-12-05]: Caps→Esc and back over Bluetooth worked; a PC/phone tool can configure it wirelessly |

Not supported by any evidence: per-key RGB, bitmap/text display, higher polling rates, 1 kHz Bluetooth.

## Updates 2026-12-05 (from the decompile; see [patching-guide.md](patching-guide.md) for exact bytes)

- **Knob media keys**: 3 one-byte edits (play/pause, next, previous); 2 need no erase, 1 needs a 512-byte erase
  (raw block `0x1D400`). Smallest real firmware mod available.
- **Bounded F6 / F0 handlers** (fix the overrun before any streaming): F6 needs no erase; F0 needs a 512-byte erase of raw `0x17000`.
- **Mode-14 renderer patch built** (2026-12-05, offline, reviewed, not installed): `research/mode14-patch-20261205/`; guarded two-block writer ready (offline-tested, not run): `research/mode14-patch-20261205/writer/`.
- **Custom palette effect already exists**: mode 14 (Fn+Home, or command 0B), with on-keyboard palette editing
  (Fn+Home again, arrows) — check this before writing a custom-colour mod ([subsystems/lighting-display.md](subsystems/lighting-display.md)).
- **Room for new code**: 3,616 bytes of erased flash right after the app (runtime `0x1E2D0E0`) can be programmed
  without an erase; CRC can be kept with the no-erase pad method. JieLi's clang can compile and link C against
  firmware addresses (proof in the patching guide).
- **Sleep presets**: the Lenovo UI's "5 min" sends a value the firmware ignores; a host tool can send 1..4 directly.
- Built-in combos worth knowing: Fn+Esc held ≈ 2001 scan passes = factory reset; Fn+1/2 = BT1/BT2, Fn+3 = 2.4G
  ([data-tables.md](data-tables.md)).
