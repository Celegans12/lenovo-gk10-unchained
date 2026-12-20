# Status

Updated 2026-12-20. The single page to read for "where are we"; every fact below is owned by the linked page.

## On the keyboard
- **Installed firmware, verified by readback 2026-12-05** [device]: original app + 2 patches (29 bytes): battery
  write-back removed (2026-10-20) and the AE10 BLE diagnostic (2026-10-24). Everything below the VM settings is
  byte-identical to the 2026-10-24 image; the later battery work changed only settings. Hashes and write history:
  [device-and-access.md](device-and-access.md#installed-firmware-as-of-2026-10-24-0030-utc-verified-2026-12-05). Safety rules: [device-and-access.md](device-and-access.md#safety-rules).
- Last recorded host writes: the companion app (`companion/`) was used on 2026-10-24 01:06–01:23 for 33 lighting
  "apply" actions over USB (`06`/`07`), with no visible change ([device-and-access.md](device-and-access.md#modification-history)
  row 31). Next device access: the read-only readback on 2026-12-05 (row 32).

## Cases
- Battery: **working** (user report 2026-12-04: the level falls to ~10% and the keyboard dies, many times over).
  Both cases closed: [stuck at 90](cases/battery-stuck-at-90.md), [stays at 100](cases/battery-discharge.md); how the
  second one was fixed is undocumented.

## Analysis (all offline, original app)
- Decompile: full Ghidra project verified against JieLi's objdump, every function named (2026-12-05), mostly with real SDK
  names; counts and checks: [decompile.md](decompile.md) (counts from `STATS.md`). Instruction encodings and SLEIGH fixes:
  [jieli-isa.md](jieli-isa.md). SDK-based naming method: [re-approach.md](re-approach.md). Memory map and tasks:
  [firmware-map.md](firmware-map.md).
- Subsystems: [keyboard](subsystems/keyboard.md), [lighting/display](subsystems/lighting-display.md),
  [power/battery](subsystems/power-battery.md), [link and power state machines](subsystems/link-and-power.md),
  [USB/protocol](subsystems/usb-protocol.md), [system/Bluetooth](subsystems/system-runtime.md).
  Byte-level host protocol: [protocol-spec.md](protocol-spec.md). Built-in tables: [data-tables.md](data-tables.md).
- Boot chain and what a PC + cable can recover: [boot-and-recovery.md](boot-and-recovery.md). How to build a safe
  patch (image format, CRC compensation, anti-clone checks, free space, hooks): [patching-guide.md](patching-guide.md).
  Offline test bench for firmware functions: [emulation.md](emulation.md).
- Open questions 13–18 were answered statically on 2026-12-05 (anti-clone checks cover no code; `AA 55 CC 33` works
  over Bluetooth via AE41; `FE DC BA 98 24` is a carrier test; 2.4G access address; Just Works pairing; mode 14 has no
  renderer): [open-questions.md](open-questions.md). Ruled-out routes: [dead-ends.md](dead-ends.md).

## Possible next steps (user's choice)
- Mode-14 renderer patch: built and reviewed; its guarded two-block writer (SHA `ef300843…d839`) is built, reviewed (GO) and passes 28 offline simulator tests
  (`research/mode14-patch-20261205/writer/README.md`). Not installed. Since 2026-12-20 its pins are stale (the decoder
  and cipher module were rebuilt/edited after the October originals were lost), so it needs a new reviewed revision,
  then the user's go-ahead for that exact write ([log.md](log.md) 2026-12-20).
- Mods: [mod-ideas.md](mod-ideas.md) (knob media controls and a bounded `F0` handler are the smallest patches; hook
  bytes in [patching-guide.md](patching-guide.md)); test them on the [emulation.md](emulation.md) bench first.
- Configuration over plain Bluetooth works: remap Caps→Esc and back via AE41, confirmed on the device 2026-12-05
  ([protocol-spec.md](protocol-spec.md) §9a).
- Lighting command `07` works (static blue, red, then the wave restored over Bluetooth, 2026-12-05;
  [protocol-spec.md](protocol-spec.md) §9d).
- Tick rate measured: 750 Hz (read-only AE10 sampling, 2026-12-05; [link-and-power.md §0](subsystems/link-and-power.md#0-units-and-clocks)).
  Scan passes measured at 750/s too (one per tick, read-only knob-hold sampling), so long-presses of 2001 passes take 2.67 s.
  All four device checks proposed on 2026-12-05 are done.

History: [log.md](log.md) (dated record), [history-2026-10.md](history-2026-10.md) (October digest). Wiki rules:
[README.md](README.md).
