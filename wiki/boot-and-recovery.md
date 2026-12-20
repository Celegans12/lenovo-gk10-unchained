# Boot chain and recovery

Status: [static] offline analysis of 2026-12-05 (no device access) on the exact mask-ROM dump, the uboot extracted from
the original flash dump and the QE-bypass RAM loader, plus [device] facts from October. Updated 2026-12-05.
This page owns: what each boot stage checks, the ROM/loader USB commands, and what can be recovered with a PC + cable.
How to build a patch: [patching-guide.md](patching-guide.md). Write procedures and safety rules:
[device-and-access.md](device-and-access.md#safety-rules).

**Bottom line.** A PC and a USB cable can recover the keyboard only while *either* the app still runs its USB
interrupt (so `FF EE DD CC` works) *or* the boot chain fails **before** uboot runs (bad flash header or uboot bank:
the ROM then falls back to USB download by itself). Everything in between (a valid-header app that crashes,
reset-loops or hangs with interrupts blocked, or an invalid app header) has no PC-and-cable route. It needs a
USB_KEY dongle on the same USB-C port (no case opening, but a real MCU reset is needed) or opening the case.

Sources (all paths from the project root):
- Fresh listings made today: `research/boot-chain-20261205/` (`extract.py` decrypts uboot from
  `firmware/GK10-Lite-98-original-read1.bin` and wraps ROM/uboot/loader in analysis ELFs; `rom.disasm.txt`,
  `uboot.disasm.txt`, `loader.disasm.txt` from JieLi objdump; hashes in `extract-manifest.json`).
- ROM `firmware/GK10-Lite-98-mask-rom-110000-1127FF.bin` (SHA-256 `98010231…0b8e6`), byte-identical over all
  10,240 B to JieLi's published `rom.lst` (`research/persistent-extraction-20261020/pi32-tooling/br23-rom.lst`) [static,
  `research/safe-flash-20261020/EXACT-TARGET-ROM-USB-RECOVERY-AUDIT.txt`], so the listing's symbol names apply.
- uboot body SHA-256 `7752b167…311d` = official BR23 `uboot.boot` (`research/safe-flash-20261020/bootloader-proof/`);
  annotated listing `research/persistent-extraction-20261020/fw-bootloader-source/br23-shipped-uboot.annotated.txt`.
- Loader: `research/persistent-extraction-20261020/br23-helper-side-effect-review/candidate.qe-bypass.decoded.analysis.bin`
  (official `br23loader.bin` with the QE setter stubbed, runs at `0x12000`).
- October audits this page consolidates (re-checked at the addresses below): `research/safe-flash-20261020/`
  `bootloader-proof/recovery-analysis.txt`, `bootloader-proof/ROM-PERSISTENT-CONFIG-AUDIT.txt`,
  `STOCK-BOOT-RECOVERY-INPUT-RECHECK.txt`, `rom-run-app-command-hunt/RESULT.txt`, `watchdog-trial-recovery/RESULT.txt`,
  `switch-hardware-reset/RESULT.txt`, `off-switch-power-model/RESULT.txt`, `photo-flash-recovery-map/RESULT.txt`,
  `helper-protocol-independent-audit.txt`, `FC0A-STATUS-SIDE-EFFECT-AUDIT.txt`.

## 1. Mask ROM (`0x110000`–`0x1127FF`, called by the app through stubs `0x21127A4`–`0x21127F4`)

Order of decisions on every reset [static, ROM addresses]:

1. `0x110000` → startup `0x110FB6` → `startup_init1` `0x110FF4`: reads P33 soft flags `0x31/0x32/0x33`
   (`0x111334`–`0x11134C`). `0x31` bit 7 / `0x32` bits 2–3 pick which SPI flash port(s) to try (zero = both, no
   "skip flash" value); `0x33` bit 0 skips the watchdog. Otherwise the ROM starts the watchdog at WDT_4S
   (`0x11136A`–`0x111386`; nominal, not measured). RAM marker `0x10804` lies outside the ROM's BSS clears.
2. `main` `0x111F58`, **USB_KEY window**: Timer3 captures D+ edges (`0x111FAE`), each edge shifts in bit 1 of USB
   I/O `0x1E5104` (`0x11201A`); `0x16EF` → state 1 (USB), `0x6B7C` → state 5 (treated as "flash", `0x1120C6`);
   timer overflow ends the window (`0x112006` → `0x11206C`). Window about 10 ms [notes, history §5]. Nothing else is
   sampled: no key matrix, knob, mode switch, CC line or USB request.
3. If no key: `nvram_boot_state` `0x1102E8` compares the 8 bytes at RAM `0x10804` with ROM tags `0x1102D6`
   (`"usb"`… → state 2) and `0x1102CE` (`"uart"`… → state 3) and **clears the marker** (`0x110320`): one-shot.
   Tag setter (single home for its names): the ROM call `nvram_set_boot_state` (SDK `maskrom_stubs.ld`, `0x1127F0`) is
   a `goto` stub, named `rom_nvram_set_boot_state` at its instruction-bus address `0x21127F0` in `names.tsv`; the body
   that writes the tag to `0x10804` is `rom_set_boot_magic` (`0x211032E`; mode 2 → "usb", 3 → "uart"). The app calls
   `rom_nvram_set_boot_state(2)` in `sys_reboot_to_usb_download` (`0x2000120`) [static]; uboot uses the same ROM call.
4. Dispatch (`0x11209C`–`0x1120C6`): state 1/2 → `check_usb_sof(3)` (result ignored) → `usb_slave_mode` `0x110632`
   (= "BR23/UBOOT1.00" disk, `4C4A:2342` [device, 2026-10-20]). State 3 → `uart_upgrade_init(0)` `0x1120C0`: blocks on PB05 UART
   DMA (`0x1114CE` loop, no watchdog feed in it). Anything else → flash boot.
5. Flash boot: for each enabled port (`0x1120FA`–`0x112122`) `Run_App` `0x111C1E` tries flash roots `0`, `0x1000`,
   `0x10000`, `0x80000`, `0x100000` (table `0x111070`): root record CRC (30 B, `0x111C38`), boot-bank header
   (`0x111C74`–`0x111C7E`), bank body CRC (`0x111CB4`–`0x111CC4`), then copies uboot to `0x4000` and calls it with
   r0 = flash context, r1 = bank offset, r2 = `0x2BEE0` (`0x111CE2`). If uboot ever returns, the ROM spins at
   `0x111CE4`. On this keyboard root `0` is valid (CRC `EFC1`); `0x1000`/`0x10000` fail CRC [static, today and
   `live-rom-20261020/rom-boot-candidate-root-headers.json`].
6. **Only if every load fails** (`0x112146`–`0x1121A2`): count USB SOF edges for a while, start async UART
   (`uart_upgrade_init(1)` `0x112194`), and if SOF is seen `check_usb_sof(0)` `0x11219E` → USB download. Without a
   host it feeds the watchdog and retries flash (`0x1120E6`). This is JieLi's documented "blank/invalid flash →
   plain USB cable" route; never tested on this keyboard.

What the ROM verifies: CRC16 of the root record, the uboot bank header and the uboot body. It never looks at
`isd_config`, `app_dir_head` or the app. No reset-cause, watchdog-count or "last boot failed" input exists
[static; same conclusion as the October audits].

### Native ROM USB commands (`usb_slave_mode`, dispatcher `0x1107C4`–`0x110884`) [static]

| Cmd | Handler | Effect |
|---|---|---|
| `FB06` | `0x1107DA` | write RAM (MengLi-encrypted 512-byte blocks, CRC16-checked, decrypted in place) |
| `FD07` | `0x11081A` | read RAM (encrypts the range in place, sends it, decrypts back; only safe on inactive RAM) |
| `FB08` | `0x1108E4` | call an address with r0 = arg block `0x11384` (ROM send/recv callbacks, hook slot `0x11380`); replies after it returns |
| SCSI `00 03 12 1A 1E 23 25 28 2F` | | minimal disk emulation |

The ROM itself **cannot erase or program flash**, has no reset or run-app command, and feeds the watchdog in its
loop (`0x110748`), so it stays in USB mode until power is lost or something resets it. A loaded program can
install an extra command hook at `0x11380` (called at `0x1107B0`); that is how the loader adds its commands.

## 2. uboot (`0x4000`, 8,152 B, header CRC `B796`, body CRC `EB3C`) [static, uboot addresses]

1. Startup `0x4000`–`0x4042` → `main` `0x5070`. Loads the `isd_config` record (`0x50F2`) and parses `SPI` `0x5106`,
   `UTRX` `0x518A`, `RESET` `0x519E`, `PSRAM` `0x51DC`, `VLVD` `0x51EE`, `PLL_SRC` `0x5216`. `RESET` configures the
   long-press reset pin (P33 `0x94`/`0xC0`, `0x5256`–`0x52DC`); this image has `PB01` time 0 = **disabled**
   (`0x528E` writes P33 `0x94` = 0). No key, pin, timer or USB-listening window exists anywhere in uboot.
2. **Chip key**: `efuse_read(1)` (`0x419A` → `0x4152`, P33 `0xB0`/`0xB1`/`0xB2`) at `0x5316`, stored in
   `boot_info+12` (`0x531E`). The selector `0x4D8A` first loads `0xFFFF` into both SFC decrypt-key registers
   (`0x1E4104`, `0x1F0304`) to read the top header and directory, then loads the chip key (`0x4E4C`–`0x4E52`) to read
   the encrypted app area. Decryption is done by the flash controller on the fly (per-32-byte stream seeded
   `key ^ (offset >> 2)`, see [patching-guide.md](patching-guide.md#encryption)). The `isd_config` key record at raw
   `0x2088` is the image's copy of the same key (`8947`); the eFuse value itself was never read from the device.
3. **Metadata checks** (`0x4D8A`, retried over up to 2 ports × 3 SPI modes `0x5322`–`0x536C` when configured):
   top header CRC over 30 B (`0x4DC6`); directory entries each CRC-checked while searching for `app_dir_head`
   (`0x4D38`; an optional `app_dir_head2` with a higher version wins, `0x4E3E`); `app_area_head` CRC over bytes 2..31
   (`0x4E72`, result `0x4E92`); stores the app base and entry (`0x1E00120`) in `boot_info`. **No app payload CRC is
   checked** (neither `F2A7` nor `68C1`).
4. **Failure** (`0x5392`–`0x5398`: app base cleared, error flag set): first a retained 80-byte OTA request at RAM
   `0x2FF88` (the app's update boot-parameter record, [subsystems/usb-protocol.md](subsystems/usb-protocol.md#rcsp-jieli-app-protocol-and-firmware-update)), then a flash scan of 126 slots (`capacity − n·0x1000 −
   0x100`, i.e. `0x7EF00` … `0x1F00`) for magic `5441` + CRC (`0x53BC`–`0x5414`). None exists in either dump. No
   record → `0x545E` state **3 (UART)** + `chip_reset` (`0x5460`/`0x5464`). So a broken app header ends in the
   ROM's blocking UART wait on PB05, never in USB.
5. **Launch**: SFC/XIP setup `0x596E`–`0x5A98`, call the entry at `0x5D04`. If the app returns: state 2 (USB) + reset
   (`0x5D0E`–`0x5D14`). A hang or a reset never returns there.
6. OTA-loader path (only with a valid OTA request): a loader whose header, length or CRC fails
   (`0x54AC`, `0x593A`, `0x5948`) with no app base → `0x5968` → USB state 2. A stored **type-0 request** with an
   invalid app header also reaches USB state 2 (October "maintenance gate" design,
   `research/safe-flash-20261020/rom-gate-fallback-alias/RESULT.txt`) [static, never written to the device].

## 3. App behaviour that decides recoverability [static, app runtime addresses]

- `FF EE DD CC` is handled **in the USB interrupt**: `usb_irq_entry` (IRQ 9, priority 3) → `usb_isr` → EP4 OUT
  callback slot `0x78E4` = `hid_vendor_rx_data` `0x1E140EE`, which first calls the installed rx hook (`0x7874`,
  `hid_vendor_jl_frame_rx`) and then checks `FF EE DD CC` → `sys_reboot_to_usb_download` `0x2000120` (IRQs off,
  `"usb"` tag at `0x10804`, soft reset). So entry still works while a *task* hangs, as long as interrupts run, USB is
  enumerated and the rx hook returns. It fails when the hang is inside an interrupt handler of equal or higher
  priority (e.g. IRQ 7 `sys_tick_timer_isr`, also priority 3), inside a critical section, or before USB init.
- **CPU exceptions** (IRQ 0/1, registered in `main`) go to RAM `0x1C42`, which calls `0x1E210F2` = `goto
  p33_soft_reset` (`0x200010A`): an immediate silent reset → the same app boots again. A crash on every boot is a
  **reset loop**.
- **Asserts** (`os_assert_halt` `0x20022E2`, `sys_panic_halt` `0x1E0E3BE`): interrupts off + endless loop; only the
  watchdog can end it.
- **Watchdog**: the app re-initialises it in `main` (app file `0x1049C`–`0x104B2`: close, `WDT_4S`, enable) and
  feeds it from the idle task (RAM `0x36A4`), the key-scan loop and flash loops (`wdt_clear` `0x1E16CB8`)
  [static, `watchdog-trial-recovery/RESULT.txt`]. Whether the BR23 watchdog resets or only interrupts in this
  mode is not proven (the app also has `wdt_isr` `0x1E21CC2`) [hypothesis: reset]. A watchdog reset reruns the same
  boot choice.
- Anti-clone failure (corrupted IRQ vectors, [patching-guide.md](patching-guide.md#2-anti-clone-checks)) looks like
  a random hang/reset ~8 s or ~80 s after boot.

## 4. RAM loader (`br23loader.bin`, QE-bypass copy, `0x12000`) [static, loader addresses]

Uploaded with `FB06` to `0x12000` and started with `FB08`; it installs MSC hook `0x12A52`. A Timer3 ISR (`0x1288A`)
resets the chip after ~3 s without a command (counter ≥ 3001, cleared by every command; [device, 2026-10-20 06:24] 957–1,031 Hz tick of this loader timer,
[device-and-access.md](device-and-access.md#modification-history) row 16),
so an abandoned session returns to normal boot. FB sub-table `0x12AC4`, FC sub-table `0x12B32` (`0x09`–`0x16`)
plus explicit compares; decoded today:

| Cmd | Handler | What it does | Writes flash? |
|---|---|---|---|
| `FB00` | `0x12AD2` | ioctl 201 → erase type 1 = **`D8h` 64 KiB block erase** | **yes** |
| `FB01` | `0x12CA6` | ioctl 200 → type 2 = **`20h` 4 KiB sector erase** (opcode = byte 2 of literal `0x8120D8C7` at `0x13E42`; the 2026-10-24 helper changed it to `8Ah` = 512 B) | **yes** |
| `FB02` | `0x12CDC` | ioctl 202, gated by the 32-bit address field (CDB bytes 2–5): `0xFD982B43` → **`C7h` chip erase**; `0xE3A5CE54` → `44h` security-register erase; `0xAFD3B653` → erase the last 4 KiB sector; anything else does nothing | **yes** (with magic) |
| `FB42` | `0x12C70` | ioctl 203 → type 3 = opcode `81h` (page erase on some NORs; unknown on CD7013) | probably |
| `FB04` | `0x12D0C` | page program ≤ 256 B per page; CDB CRC ignored; returns before the program finishes | **yes** |
| `FB06` | `0x12D6C` | RAM write (CRC-checked) | no (RAM) |
| `FD05` | `0x12BD2` | flash read (addr32BE, len16BE, 256-byte chunks); polls `05h` first | no |
| `FD07` | `0x12C2C` | RAM read via ROM `memcpy` (no 256-B bound) | no |
| `FC0B` / `FD0B` | `0x12B4E` | cached JEDEC ID | no |
| `FC0A` | `0x12DEE` | online device/ID; optional SPI reconfiguration (CDB byte 6 = `0x5F`); always runs ioctl 13, which **writes SR1/SR2** if protection bits are set (`FC0A-STATUS-SIDE-EFFECT-AUDIT.txt`) | status register (conditional) |
| `FC41` | `0x13144` | if CDB byte 2 ≠ 0: read-modify-**program** 8 bytes into the last flash page (`capacity − 192` = raw `0x7FF40`, the flash-tail config slot read by `sys_flash_tail_cfg_get`); then reads them back | **yes** (byte 2 ≠ 0) |
| `FC12` | `0x12F6C` | eFuse / chip-key burn (argument checked as 3300–5500, probably mV) | **eFuse, irreversible** |
| `FC0C` | `0x12E78` | optional callback, USB PHY off (`0x1E5100`), reset after a delay ≥ 100 | no |
| `FC09` | `0x12B58` | 2-byte key/CRC reply | no |
| `FC0E`, `FC13` | `0x12EEC`, `0x13026` | flash CRC16 over a range | no |
| `FC14` | `0x1309E` | buffer size (`0x8000`) | no |
| `FC16` | `0x130B0` | receives 512 B, compares a 16-byte signature, may reset (not analysed further) | unknown |
| `FC40`, `FC83`, `FC84`, `FCA0`, `FCA1` | `0x12BA2`, `0x13178`, `0x131A8`, `0x131C4`, `0x130F4` | info reads (FC84 = 16-byte flash UID via `4Bh`; FC83 = 8 bytes at `0x1E0200`); FCA1 loops on a setter (not analysed) | no (FCA1 unclear) |
| `FB03`, `FB05`, `FC0D`, `FC0F`–`FC11`, `FC15` | — | not implemented in this loader (`FC0D` "set flash command" exists in other JieLi loaders only) | — |

Our tools use only `FB06`, `FB08`, `FC0A`/`FC0B`, `FD05`, `FC0C`, and (in the two writes) `FB01`/`FB04`
([device-and-access.md](device-and-access.md#modification-history)). A bare `FB08` to `chip_reset` `0x1127F4`
also returns to normal boot [device 2026-10-20].

## 5. Recovery matrix

"PC + cable" = this laptop, ordinary USB-C cable, our tools. "Dongle" = a JieLi forced-upgrade tool (or equivalent
microcontroller) that clocks `0x16EF` onto D+/D− through the same USB-C port. "Case" = opening the keyboard.

| Failure | What still runs | PC + cable | Dongle (no opening) | Case open |
|---|---|---|---|---|
| **App crashes (exception) at boot**, before USB | ROM, uboot; app reset-loops via `p33_soft_reset` | **None** [static] | Likely: ROM samples the key on every loop iteration, so a continuously keying dongle should catch one [hypothesis] | Not needed if a dongle works |
| **App hangs at boot** (assert / IRQs off / IRQ handler loop), before USB | ROM, uboot | **None** [static] | Needs a real MCU reset to open the key window: watchdog (if reset mode) or power removal; OFF switch isolating the battery is unproven [hypothesis] | Disconnect battery (J1/J2 unidentified) to force a reset while the dongle keys |
| **App hangs after USB init**, task-level, interrupts alive | USB IRQ → `FF EE DD CC` | **Yes**, same as today [static; entry itself device-proven] | — | — |
| **App hangs after USB init** inside an IRQ handler (≥ prio 3) or critical section; or watchdog-reset loop | maybe a short USB window per reboot | Only if `FF EE DD CC` lands inside the window between enumeration and the hang; not demonstrated [hypothesis] | as above | as above |
| **App runs but breaks USB / the vendor path** (bad descriptor, rx hook, `hid_vendor_rx_data`) | app, Bluetooth, 2.4G | **None** over USB. Bluetooth/2.4G cannot trigger USB download (`FF EE DD CC` is USB-only); RCSP `E2`/`E3` OTA could in theory reflash over Bluetooth with JieLi's OTA loader and a matching host, never tested and risky [hypothesis] | Works if a reset can be forced (same as row 2) | same |
| **Corrupt `app_area_head` / app directory entry** (CRC fails), e.g. torn write in sector `0x3000` or `0x0060` entry | ROM, uboot | **None**: uboot → state 3 → blocking UART wait on PB05 [static]; likely a ~4 s watchdog reset loop through the same path [hypothesis] | Likely, ROM samples the key at each reset [hypothesis] | UART on PB05 (JieLi UART upgrade protocol; pad not identified) |
| **Corrupt app payload, valid headers** | ROM, uboot, broken app | Same as the crash/hang rows: depends on how far the app gets | | |
| **Corrupt uboot bank or flash root/top header** (raw `0x0000`–`0x2087`; CRC fails) | ROM | **Probably yes, automatically**: ROM load fails → SOF seen → USB download mode on its own; reflash with the loader [static, never tested]. Cable must be in a running PC when the ROM retries | Yes | — |
| **uboot that passes CRC but misbehaves** (only possible if we write our own) | ROM, then stuck | None | Yes, with a forced reset | Battery disconnect |
| **Wrong / corrupt VM settings** (range: [device-and-access.md](device-and-access.md#reading-and-writing-firmware-summary)) | ROM, uboot, app (VM is parsed after boot; `cfg_vm_init` `0x1E21112` checks area magics and rebuilds the index) | Usually yes: if the app still enumerates, use vendor commands or ROM mode to erase VM (`FB01` on the VM sectors; the app recreates an empty VM [hypothesis]). If a VM value crashes the app at boot it becomes row 1 [hypothesis] | as row 1 | as row 1 |
| **Interrupted erase/program** (power loss) | depends on which sector | App area: row 1/6 (a 512-B or 4-KiB hole of `FF` = invalid code). Sector `0x0`/uboot: row 8 (ROM USB) | | |
| **eFuse burn (`FC12`) or wrong SR1/SR2 protection bits** | ROM | Wrong chip key = app cannot be decrypted (permanent unless reflashed with the new key); protection bits block writes but the loader can clear them via `FC0A`/ioctl 13 [static] | — | — |

What the case opening would actually give: battery disconnect (a guaranteed reset, the one thing a dongle needs on a
battery device) and possibly the PB05 UART pad. The boot flash is most likely **inside** the SF11 package (SPI pins
PD0–PD3 are not bonded out on AC6351D LQFP48 [static, `photo-flash-recovery-map/RESULT.txt`]), so the
"short MISO" trick for external flash does not apply. No pad of the six-contact test row is identified; don't
bridge anything blind.

Proven vs inferred, in one place:
- **Proven on the device**: `FF EE DD CC` → ROM USB → loader reads/writes → `FC0C`/`FB08` reset back to the app
  (2026-10-20, 2026-10-24); returning from ROM mode by switch OFF + unplug (procedure and duration: [device-and-access.md](device-and-access.md#safety-rules)). ROM bytes =
  JieLi listing.
- **Proven statically**: everything in §1–§4 at the cited addresses; no ROM/uboot input reacts to keys, knob,
  switch, reset cause or boot failures; the app header failure path ends in UART; exceptions reset immediately.
- **Inferred, untested**: ROM USB fallback for a corrupt uboot/root on this unit; dongle catching a reset loop;
  watchdog in reset mode; OFF switch cutting battery power; VM rebuild after erase.

## 6. What this means for future patches

1. Keep the hook out of everything that runs before USB enumeration and out of interrupt handlers; prefer code that
   runs only on a user action. A fault in a task keeps `FF EE DD CC` alive; a fault in IRQ 7 or at boot does not.
2. Never touch raw `0x0000`–`0x30FF` (headers, uboot, `isd_config`, app header). A torn write there is either
   self-healing (sector 0/uboot → ROM USB, inferred) or fatal (app header → UART).
3. A cheap insurance option, not yet done: an **early-boot "safe-mode" hook** (first thing in `main`, before any
   patched code) that checks a held key and calls `sys_reboot_to_usb_download`. It only helps if that hook itself is
   right and runs before the faulty code; it adds a change to boot code, so it needs its own review.
4. The October type-0 OTA record (raw `0x2F00`, erased area, program-only) would turn an *invalid app header* into
   USB instead of UART. It doesn't cover valid-header hangs and was never written; see
   `research/safe-flash-20261020/rom-gate-fallback-alias/RESULT.txt` before considering it.
5. The real fix for the residual risk is hardware: a JieLi USB_KEY dongle (works through the USB-C port) plus a way
   to reset the MCU (battery disconnect). Getting one before a risky patch closes most rows of the matrix.
