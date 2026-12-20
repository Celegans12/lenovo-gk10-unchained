<div align="center">

# Lenovo GK10 Lite 98: reverse engineering

**A tri-mode membrane keyboard on a JieLi Bluetooth chip, fully decompiled: every function named, its host protocol mapped,
two firmware fixes running on the real keyboard, and a custom lighting mode built and reviewed.**

![SoC](https://img.shields.io/badge/SoC-JieLi%20BR23%20(pi32v2)-informational)
![flash](https://img.shields.io/badge/flash-512%20KiB%20NOR%2C%20encrypted-informational)
![firmware](https://img.shields.io/badge/app-183%2C340%20B%20%C2%B7%20v0.34-blue)
![coverage](https://img.shields.io/badge/functions-1%2C375%2F1%2C375%20named-brightgreen)
![decode](https://img.shields.io/badge/decode%20check-55%2C492%2F55%2C493%20%C2%B7%207%2C802%2F7%2C802%20branches-brightgreen)
![patches](https://img.shields.io/badge/patches-2%20installed%2C%201%20built-yellow)
![bluetooth](https://img.shields.io/badge/config%20over%20Bluetooth-works-brightgreen)
![visibility](https://img.shields.io/badge/repo-private-red)

[Findings](FINDINGS.md) · [Wiki](wiki/README.md) · [Status](wiki/status.md) · [Protocol](wiki/protocol-spec.md) ·
[Firmware map](wiki/firmware-map.md) · [Patching guide](wiki/patching-guide.md) · [Mods](wiki/mod-ideas.md) ·
[Decompile](wiki/decompile.md) · [Safety](SAFETY.md) · [Glossary](GLOSSARY.md) · [Log](wiki/log.md)

</div>

---

## At a glance

| | |
|---|---|
| **Keyboard** | Lenovo 联想 GK10 Lite 三模版 98 (Aurora GK10 Lite, tri-mode, 98 keys, membrane, rotary knob, 8-zone RGB, small status display). USB `1A2C:B001` ("Shinetek"), 2.4 GHz receiver `1A2C:8FFF`, Bluetooth LE "Lenovo GK10 Lite" |
| **Chip** | Marked "SF11" (Shinetek), silicon **JieLi BR23** (AC635N/AC6351 class), JieLi **pi32v2** CPU. 512 KiB TsingTeng-class SPI NOR (JEDEC `CD 70 13`), 24 MHz crystal |
| **Firmware** | JieLi AC63 SDK (FreeRTOS, BT controller, LE host stack) + Lenovo/Shinetek keyboard app, built with full LTO (JieLi clang 4.0.1). `app.bin` 183,340 B at XIP base `0x1E00120`, stored encrypted (SFC cipher, chip key `8947`) |
| **Decompile** | Ghidra 12.1.4 with a fixed JieLi SLEIGH module: 1,375 functions, **all named** (580 matched to SDK code, 434 byte-exact), 1,354 data labels, 690 SDK prototypes, checked instruction by instruction against JieLi's own objdump |
| **Host protocol** | `AA 55 CC 33 <cmd> …` on a vendor HID interface; the same bytes reach the keyboard over the 2.4 GHz receiver **and over plain Bluetooth** (a write to characteristic AE41 is intercepted inside the radio controller). 20 commands documented byte by byte |
| **On the keyboard** | Original app + 2 patches (29 bytes): the battery-gauge fix and a read-only Bluetooth diagnostic. Verified by a full readback on 2026-12-05 |
| **Measured** | Tick 750.00 Hz, scan 749.6 passes/s (one per tick), long-press = 2.67 s, key-press debounce 4.0 / 6.7 / 9.3 ms, release 22.7 ms |
| **State** | Reverse engineering complete for the app layer; a mode-14 custom-palette renderer is built, emulated and reviewed but **not installed**. No PC-and-cable recovery exists if a patched app crashes before USB starts |

## Contents

- [Goals](#goals)
- [The keyboard in one picture](#the-keyboard-in-one-picture)
- [Headline findings](#headline-findings)
- [What we measured on the keyboard](#what-we-measured-on-the-keyboard)
- [Mods](#mods)
- [How to read this repo](#how-to-read-this-repo)
- [Reproducing the firmware side](#reproducing-the-firmware-side)
- [What's not in this repo](#whats-not-in-this-repo)
- [Roadmap](#roadmap)
- [Safety](#safety)
- [Credits](#credits)

## Goals

1. **Fix the battery gauge**, which stuck at 90 % and then at 100 % in wireless use. *Done, working.*
2. **Understand the whole firmware**: boot chain, flash format, every subsystem, the host protocol. *Done.*
3. **Configure the keyboard without the vendor app**, over USB, the receiver and Bluetooth. *Done.*
4. **Add features** that the hardware can do but the firmware doesn't: custom palette lighting, better knob use,
   streaming RGB. *First patch built.*

## The keyboard in one picture

```mermaid
flowchart LR
  PC["PC / phone"] -- "USB HID<br/>vendor IF0: AA 55 CC 33 …" --> APP
  PC -- "2.4 GHz receiver 8FFF<br/>(an LE link underneath)" --> CTL
  PC -- "Bluetooth LE<br/>HID-over-GATT + AE41 write" --> CTL
  subgraph SoC["JieLi BR23 (pi32v2)"]
    ROM["mask ROM<br/>USB download mode"] --> UB["uboot<br/>(official JieLi)"] --> APP
    CTL["LE controller<br/>AE41 intercept"] -- "same command path as USB" --> APP["keyboard app<br/>FreeRTOS tasks"]
    ISR["TIMER3 ISR, 750 Hz<br/>scan request · RGB effects · display bits"] --> APP
  end
  F[("SPI NOR 512 KiB<br/>0x00000 header + uboot<br/>0x03000 app area (encrypted)<br/>0x31000 VM settings log<br/>0x6F000 USERIF palettes/macros")] -- "XIP, decrypted on the fly" --> SoC
  APP --> M["8×20 key matrix · knob"]
  APP --> L["8 RGB slots (PB1)"]
  APP --> D["status display (PC7 frames)"]
```

- **One chip does everything.** The mask ROM boots JieLi's stock uboot, which jumps to the app. The app runs the key
  matrix, the knob, RGB effects, the status display, battery sampling and the Bluetooth/2.4 GHz link.
- **The flash is encrypted per 32-byte block** with a CRC-16 keystream seeded by the chip key; every file and header
  carries a CRC-16/XMODEM. [patching-guide.md §1](wiki/patching-guide.md) has the exact format and a recipe that keeps
  every CRC.
- **One USB command opens the door**: `FF EE DD CC` on the vendor interface reboots into the mask ROM's USB download
  mode, where a RAM helper reads (and can write) the flash. That route needs a running app; see [Safety](#safety).

## Headline findings

| Area | Finding | Source |
|---|---|---|
| **Battery stuck at 90 %** | Both the charge (+1) and drain (−1) updates call a routine that rounds the level and *writes it back*; at 90 % either direction rounds back to 90. A 6-byte, program-only patch removed the write-back (2026-10-20) | [case](wiki/cases/battery-stuck-at-90.md) |
| **Battery now works** | The keyboard's own settings log keeps one entry per 1 % step: 100 → 13, charge, 100 → 10, charge. No later firmware change was needed (readback 2026-12-05) | [case](wiki/cases/battery-discharge.md) |
| **Config over Bluetooth** | A Write Command to AE41 (ATT handle `0x004C`) is caught in the LE *controller*, below the host stack, and fed to the same command path as USB. Caps→Esc remap and lighting command `07` both work over plain Bluetooth, silently (no reply in BT mode) | [protocol §9a](wiki/protocol-spec.md) |
| **Host protocol** | 20 vendor commands: remap (`04`), macros, profile (`06`), lighting (`07`), mode 14 (`0B`), debounce (`0D`), status (`0E`), factory reset (`08`), RGB frames (`F0`/`F6`), RF carrier test (`FE DC BA 98 24`), USB ROM entry (`FF EE DD CC`) | [protocol-spec](wiki/protocol-spec.md) |
| **Mode 14 is unfinished** | Fn+Home selects a "custom palette" mode with on-keyboard palette editing, but no code ever draws the palette: the LEDs freeze on the last effect frame | [lighting](wiki/subsystems/lighting-display.md) |
| **Firmware bugs** | `F0`/`F6` copy 54 bytes into a 24-byte frame and overrun into the USB descriptor callback table; the Lenovo app's "5 min" sleep preset sends a value the firmware ignores | [lighting](wiki/subsystems/lighting-display.md), [protocol](wiki/protocol-spec.md) |
| **Timing** | The "1 kHz-looking" constants run on a 750 Hz tick, so 120,000 ticks = 160 s, not 2 min; long-presses are 2,001 scan passes = 2.67 s | [link-and-power §0](wiki/subsystems/link-and-power.md) |
| **Anti-clone checks** | Two routines check a chip-key block and the flash UID, but neither hashes code: patches don't trip them | [patching-guide §2](wiki/patching-guide.md) |
| **Recovery limits** | The PC can reach USB download mode only while the app's USB interrupt runs, or if the boot chain fails *before* uboot. A valid-header app that crashes early has no PC-and-cable route | [boot-and-recovery](wiki/boot-and-recovery.md) |
| **Ghidra module bugs** | The public JieLi SLEIGH module ignored bit 12 in ~60 rules, mis-decoded branches, offsets and `rep` loops; fixed and verified on every instruction; 22 parallel-pair sites still decompile in the wrong order (documented) | [jieli-isa](wiki/jieli-isa.md) |

Everything we know, one subsystem after another, is in **[FINDINGS.md](FINDINGS.md)**.

## What we measured on the keyboard

Every device action is listed with its date and outcome in
[device-and-access.md](wiki/device-and-access.md#modification-history). The 2026-12-05 session:

| Test | Method | Result |
|---|---|---|
| Installed firmware | Two full 512 KiB reads over the USB ROM, read-only | Identical to the 2026-10-24 image below the settings area; only lighting settings changed |
| Remap over Bluetooth | `AA 55 CC 33 04 01 39 29`, then `…39 39`, to AE41 | Caps Lock acted as Esc, then normal again |
| Lighting over Bluetooth | `07` static blue → red → wave restore | All three visible; the wave came back as before |
| Tick rate | AE10 diagnostic: idle counter read 30× over 123 s | **750.00 ticks/s** (October reads: 749.2) |
| Scan rate | AE10: knob-hold counter during two holds | **749.6 passes/s**, one per tick, none dropped |

## Mods

| Patch | Bytes | State | What it does |
|---|---|---|---|
| Battery write-back fix | 6 | **Installed** 2026-10-20 | Removes the rounding write-back that froze the level at 90 % |
| AE10 diagnostic | 23 | **Installed** 2026-10-24 | Bluetooth characteristic AE10 returns 384 bytes of live state RAM (`0x7570–0x76EF`), read-only |
| Mode-14 renderer | 40 (2 × 512 B erase) | Built, emulated, reviewed, **not installed** | Draws the 8-slot custom palette in mode 14 ([patch](research/mode14-patch-20261205/README.md)) |
| Knob media keys | 3 one-byte edits | Designed | Play/pause, next, previous on the knob |
| Bounded `F0`/`F6` | 1–2 + CRC fix | Designed | Fix the RGB-frame overrun before any streaming |

Every patch keeps the app CRC `68C1` and area CRC `F2A7` (CRC-16 is linear, so a few spare bits are solved for). Ideas
and their feasibility: [mod-ideas.md](wiki/mod-ideas.md). Exact hook bytes: [patching-guide.md §5](wiki/patching-guide.md).

## How to read this repo

| Path | What |
|---|---|
| [`wiki/`](wiki/README.md) | The project's memory: [status](wiki/status.md), [firmware map](wiki/firmware-map.md), subsystems ([keyboard](wiki/subsystems/keyboard.md), [lighting/display](wiki/subsystems/lighting-display.md), [power/battery](wiki/subsystems/power-battery.md), [link and power states](wiki/subsystems/link-and-power.md), [USB/protocol](wiki/subsystems/usb-protocol.md), [system/Bluetooth](wiki/subsystems/system-runtime.md)), [protocol spec](wiki/protocol-spec.md), [data tables](wiki/data-tables.md), [boot and recovery](wiki/boot-and-recovery.md), [patching guide](wiki/patching-guide.md), [ISA notes](wiki/jieli-isa.md), [emulation](wiki/emulation.md), [open questions](wiki/open-questions.md), [dead ends](wiki/dead-ends.md), dated [log](wiki/log.md) |
| `research/full-decompile-20261204/` | The decompile pipeline: headless Ghidra import and scripts, the fixed SLEIGH module, function/data names (`naming/*.tsv`), SDK matching (`sdkmatch/`), SDK rebuild scripts, decode verification (`sleigh-work/`), the p-code emulator bench (`emu/`), table extractors (`tables/`), [STATS.md](research/full-decompile-20261204/STATS.md) |
| `research/mode14-patch-20261205/` | The mode-14 renderer: C + asm source, builder, emulator tests, the guarded two-block writer and its 28 offline tests |
| `research/persistent-extraction-20261020/` | Flash decoder (`inspect_raw_dump.py`), RAM-helper regeneration from JieLi's official loader, USB ROM boot entry |
| `research/readback-20261205/` | The read-only flash acquisition script used on 2026-12-05 |
| `research/bt-remap-20261205/`, `research/scan-rate-20261205/` | Bluetooth configuration and AE10 measurement tools |
| `research/battery-discharge-20261024/`, `research/safe-flash-20261020/` (parts) | AE10 diagnostic source, write helper sources, Bluetooth readers |
| [`companion/`](companion/README.md) | A small Windows app (Tk) for remaps, macros, lighting and Bluetooth telemetry over USB or the receiver |

Evidence labels used everywhere: **[device]** seen on the keyboard (dated), **[static]** read from the firmware,
**[notes]** from older notes, **[hypothesis]** not proven.

## Reproducing the firmware side

You need your own flash dump (see [What's not in this repo](#whats-not-in-this-repo)), Python 3, and for the decompile
Ghidra 12.1.4 with JDK 21+ and JieLi's pi32v2 toolchain.

```powershell
# decode a raw 512 KiB dump into app.bin, cfg_tool.bin and a manifest (checks every CRC, finds the chip key)
python research\persistent-extraction-20261020\flash-decrypt-audit\inspect_raw_dump.py firmware\dump.bin --out firmware
# rebuild the RAM helper the readback uploads, from JieLi's official br23loader.bin (jl-uboot-tool / AC63 SDK)
python research\persistent-extraction-20261020\br23-helper-side-effect-review\regenerate_helper.py br23loader.bin
# full Ghidra project + named decompile into research\full-decompile-20261204\output (about a minute)
.\research\full-decompile-20261204\run-ghidra.ps1
# offline test bench (Ghidra p-code emulator, 45 expectations)
.\research\full-decompile-20261204\emu\run-emu.ps1 tests\battery.txt tests\libc.txt tests\functions.txt tests\semantics.txt tests\scan.txt
```

`run-ghidra.ps1` expects `tools\ghidra-12.1.4\`, `tools\jdk-25\` and the patched JieLi module copied into Ghidra's
`Processors\JieLi` folder ([decompile.md](wiki/decompile.md) lists the checks to rerun after any SLEIGH change).

## What's not in this repo

- **Firmware and anything derived 1:1 from it**: raw dumps, `app.bin`, the mask ROM, decompiled C, disassembly
  listings, patched images and patch plans (they contain firmware bytes). The scripts regenerate all of them from your
  own dump.
- **Vendor material**: the JieLi AC63 SDK and its libraries, JieLi's toolchain, Ghidra and the JDK. Links are in
  [re-approach.md](wiki/re-approach.md).
- **This unit's identity**: label serial, Bluetooth address and receiver serial live in `local/device.json` (ignored);
  [`local/device.example.json`](local/device.example.json) shows the fields the tools read.
- **Raw device journals and photos** from the live sessions (they carry the identifiers above and flash contents).

## Roadmap

- Install the mode-14 renderer: the writer needs one more reviewed revision (its pins still point at the lost October
  decoder), then the owner's go-ahead for that exact write.
- Knob media keys and a bounded `F0` handler, then PC-reactive lighting over the fixed frame path.
- A hardware safety net before anything riskier: a JieLi USB_KEY dongle plus a way to reset the chip (see
  [boot-and-recovery §6](wiki/boot-and-recovery.md)).
- Open questions: physical LED slot order, the 2.4 GHz receiver's firmware (never read), the owner's ~10 s long-press
  observation vs the measured 2.67 s ([open-questions.md](wiki/open-questions.md)).

## Safety

Read **[SAFETY.md](SAFETY.md)** before touching a keyboard. In short: any write needs the owner's explicit go-ahead for
that exact write; take two equal full reads before and after; never interrupt an erase; and a patched app that dies
before USB starts can't be recovered with a PC and a cable.

## Credits

[kagaimiq/ghidra-jieli](https://github.com/kagaimiq/ghidra-jieli) and the
[Quarkslab fork](https://github.com/quarkslab/ghidra-jieli) (the pi32v2 processor module we fixed, Apache-2.0);
[kagaimiq/jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool) (USB ROM protocol, MIT);
JieLi's public AC63 SDK and toolchain; [Ghidra](https://github.com/NationalSecurityAgency/ghidra);
[llvmlite](https://github.com/numba/llvmlite); [bleak](https://github.com/hbldh/bleak) and the Windows WinRT bindings.
Lenovo, JieLi and Shinetek are trademarks of their owners; this project isn't affiliated with them.
