# History: October 2026 sessions (detailed digest)

> Snapshot up to 2026-10-24. Later (undocumented) work fixed the battery; see [status.md](status.md).

Digest of what the October sessions established, written 2026-12-04 from the notes
only (no device access). Paths are relative to the project root.
Times are UTC unless marked "local" (the notes' local time is Europe/Amsterdam, UTC+2
in October; a "2026-10-19 22:xx UTC" receipt is 2026-10-20 local).

Confidence labels used below:
- **DEVICE**: demonstrated on this keyboard (receipt, readback or owner observation).
- **STATIC**: established from bytes/disassembly/vendor files, not exercised on device.
- **HYPOTHESIS**: plausible, not established.

Cross-references: the 2026-12-04 Ghidra decompile is in
`research/full-decompile-20261204/README.md` (load address `0x1E00120`, 1,332 functions,
`bat_report_level` at `0x1E19BF8` = app offset `0x19AD8`). The battery-at-90% root cause is
`research/battery-debug-20261020/ROOT-CAUSE.md` (that file still says "the keyboard itself has
not been modified"; that sentence predates the 2026-10-20 18:10 UTC write and is stale).

**Big picture of the notes:** the top-level notes (`keyboard-research.md`,
`extraction-status.txt`, `usb-only-findings.txt`) and `research/persistent-extraction-20261020/RESULT.txt`,
`research/no-adapter-20261020/RESULT.txt` all say "no firmware dump exists". They are
**superseded**: on 2026-10-20 ~00:41 UTC a sibling-firmware HID command (`FF EE DD CC`) put the
keyboard into JieLi BR23 USB ROM, and two identical 512 KiB dumps were taken. The keyboard was
then flashed twice: a 6-byte battery patch (2026-10-20) and a 23-byte BLE diagnostic (2026-10-24).

---

## 1. Device identity

**Established**
- Lenovo 联想极光键盘 GK10 Lite 三模版 98 (Aurora GK10 Lite, tri-mode, 98 keys, membrane),
  label made 2026-03, serial number on the label (kept in `local/device.json`, not in git). Its serial prefix identifies the Lenovo black GK10 Lite 98
  SKU (item.lenovo.com.cn/product/1053488). DEVICE (label) / STATIC (store page).
- USB IDs: keyboard `1A2C:B001`, bcdDevice `0x0022` (fw "0.34"), strings "Shinetek Technology" /
  "Gaming keyboard", no serial index. Dongle `1A2C:8FFF`, bcdDevice `0x0006`, "2.4 Wireless Device",
  serial `<receiver serial, in local/device.json>` (only returned when ≥34-byte string buffer is requested; a 2-byte
  request returns `02 03`). DEVICE.
- Physical switch: `2.4GHz / OFF / BT`. **Wired mode = switch at OFF, receiver unplugged, cable
  reconnected** (Fn+4 does not select wired). DEVICE (2026-10-19, `research/photos/wired-off-mode/findings.txt`).
- B001 normal USB layout: one configuration, 91 bytes, 3 HID interfaces; IF0 vendor FF02/0002 with
  IN `0x84`/OUT `0x04` 64-byte interrupt endpoints; IF1 boot keyboard IN `0x81`; IF2 IN `0x83`.
  No MSC/DFU interface; FeatureReportByteLength = 0 on all collections; GET_INPUT_REPORT returns
  nothing; MSFT OS string-EE read returns ordinary product string. DEVICE.
- Dongle: one 116-byte configuration, 4 HID interfaces, USB 1.10, EP0 64. DEVICE.
- Bluetooth: LE name "Lenovo GK10 Lite", MAC `<in local/device.json>`, ManufacturerId `0x05D6` (JieLi),
  LMP subversion `0x0772`. GATT 180A: SHINETEK / hid_keyboard / HW-FW-SW 0.0.1, PnP 1A2C:B001 v0022;
  Serial 2A25 = "000000", System ID 2A23 = 8 zero bytes (SDK defaults). Vendor services AE00
  (RCSP: AE01 write-no-rsp, AE02 notify; decl. handles 129/131), AE30 (incl. AE10), AE40 (AE41/AE42). DEVICE.
- Bluetooth SIG listing 206115 names **SF11** as a Shinetek BT chip; QDID233464 references JieLi
  component QDID172488 (AC6XXX/AC7XXX/AC8XXX). STATIC (primary regulatory source).
- PCB: U1 48-lead QFP, 24.000 MHz crystal nearby, marking "SF11 001" (upper, partly legible) /
  "BP2K262-D4". U2 marked `CD6301BA / 326` (no datasheet match). Six-contact test row, unlabelled.
  Two connectors J1 (red/black/blue), J2 (red/black/yellow), destinations unknown. DEVICE (photos,
  `research/photos/*.png`, `research/chip-identification-20261019/RESULT.txt`).
- **Silicon family = JieLi BR23** (AC635N/AC6351-class): the USB ROM enumerates as `4C4A:2342`,
  SCSI INQUIRY `BR23` / `UBOOT1.00` / `1.00`. Among the AC63 SDK datasheets only AC6351B/D are LQFP48;
  exact die (B vs D, external vs in-package flash) is **not** proven. DEVICE (family) / HYPOTHESIS (exact part).
- Flash: JEDEC `CD 70 13`, 512 KiB. JieLi's ID table maps it to TsingTeng **TH25D-40UB**; the local
  TH25D-40UB PDF matches all 72 documented SFDP bytes but prints RDID `CD 60 13`. SFDP: 512 KiB,
  uniform 4 KiB erase `20h`, a 512-byte erase type `8Ah` (`09 8A`), program buffer ≥64 bytes. PDF:
  256-byte page, `02h` program, tPP max 1.7 ms, `05h`/`35h` status reads, `06h` WREN. DEVICE (ID, SFDP)
  / STATIC (PDF mapping).
- Owner: no Lenovo account; only a PC + USB cable (no USB_KEY adapter, no programmer); prefers not
  to open the case before a failed flash; chose software-only work over multimeter (2026-10-24).

Sources: `keyboard-research.md`, `usb-only-findings.txt`, `research/photos/wired-off-mode/findings.txt`,
`research/no-adapter-20261020/RESULT.txt`, `research/chip-identification-20261019/RESULT.txt`,
`research/persistent-extraction-20261020/RESULT.txt`, `firmware/README.md`,
`research/safe-flash-20261020/CURRENT-STATUS.md` ("What is established").

## 2. Vendor HID protocol (AA 55 CC 33) and official software

**Established**
- Vendor channel = MI_00 FF02/0002; 65-byte output report `00` + 64 bytes starting `AA 55 CC 33`,
  command at payload byte 4. DEVICE.
- `0E` status reply: `AA 55 CC 33 0E <batt%> <link 1=2.4G, 3=USB> <chg> <vid/pid 4B> <fw 2B>`.
  Dongle replied `…0E 5A 01 00 00 00 00 00…` (paired VID/PID 0000:0000 → web app's "productType 101"
  UI fallback, not a chip identity). Wired B001 at OFF replied `…0E 5A 03 00…`. DEVICE (2026-10-19).
- Remap: `06 01` (prepare/profile select; has a lighting side-effect, not a programming unlock), then
  `04 01 <orig> <new>`; restore = map to itself. No acknowledgement. **CapsLock→Esc (`04 01 39 29`)
  verified by owner through the dongle on 2026-10-19, restored with `04 01 39 39`.** DEVICE. Helper `gk10.ps1`.
- Macro: chunked `<chunk 0..2> <54 bytes>`; firmware stores **124 bytes** per macro (4-byte header,
  60 events ≈ 30 taps); third chunk carries only 16 bytes. STATIC (firmware-mods 2026-10-24).
- `07` onboard lighting: mode 0..12, brightness/speed 0..4, colour 0..7; handler app `0x1D960`. Live
  sends returned OK but **owner saw no change** (3 runs). STATIC + DEVICE (inconclusive).
- `F0` RGB frame: 54 bytes copied to RAM `0x7964` by handler at app `0x13F9A..0x13FBE`. Visible on
  device (see §9). Only the first 24 bytes are the 8-slot colour buffer; the rest **overwrites six USB
  descriptor callback pointers** and adjacent state. `F6` has a similar long copy. STATIC (2026-10-24).
- `0C` sleep / `0D` key-response (debounce threshold pairs, not polling rate) **are implemented** in
  `UsbDevice.dll` (correction of keyboard-research.md's "no-op" claim). Firmware `0C` accepts 1..4;
  the UI path produces 0..3 (static mismatch, untested). STATIC.
- `12 F0..F5` (in Shinetek Ronin/DM100 web apps) = live RGB-state read, not a flash read; never sent.
- **`FF EE DD CC` + 60 zero bytes** (report ID 00): software USB-ROM entry. Found statically in two
  official Shinetek SF09 apps (`SF09-116`, `SF09-120`): dispatcher → RAM helper at `0x120` →
  ROM `nvram_set_boot_state(2)` + PWR_CON reset, no flash/VM writes. **Works on the GK10** (§3). STATIC+DEVICE.
- Lenovo Aurora 1.2.6 (Inno Setup, SHA-256 `d9b290ee…07df`, signed Lenovo Beijing): `devices.txt`
  maps B001 = "GK10 Lite 98L", 8FFF = "GK10 98W"; firmware API
  `GET https://aurora.lenovo.com/api/v1/app/open/getUpgrade?vid=1A2C&pid=B001` returns
  `{"status":1,"msg":"未找到升级信息"}` for B001/8FFF. Native service provider
  `GK10_LITE_98Provider.dll` FirmwareUpdate returns -1; all 13 GK10 sibling providers stub it.
  Aurora 1.1.26.1's historical firmware service needs auth (401). STATIC.
- Shinetek WebHID configurator (evofoxapp.shinetek-ic.net) hard-codes 1A2C:8FFF FF02/2; no
  firmware-update code. STATIC.

Sources: `keyboard-research.md`, `usb-only-findings.txt`, `research/usb-followup/driver/findings.txt`,
`research/persistent-extraction-20261020/sf09-app-command-audit/RESULT.txt`,
`research/persistent-extraction-20261020/aa55cc33-updater-binary-hunt/RESULT.txt`,
`research/firmware-mods-20261024/FINDINGS.md`, `companion/DEVELOPMENT.md`.

## 3. Boot entry and firmware extraction (2026-10-20)

**Established (DEVICE)**
- One 65-byte `00 FF EE DD CC 00…` write to B001 MI_00 made the keyboard re-enumerate as
  `USB\VID_4C4A&PID_2342` "USB Mass Storage Device" within ~2 s; disk
  `USBSTOR\DISK&VEN_BR23&PROD_UBOOT1.00&REV_1.00`. Receipts: 00:41:50, 00:52:20, 00:56:05 UTC
  (`research/persistent-extraction-20261020/sf09-software-entry/boot-entry-receipt*.json`).
- Transport: Windows `IOCTL_SCSI_PASS_THROUGH_DIRECT` on the exact BR23 disk (no WinUSB/Zadig,
  no vendor updater). Protocol from kagaimiq/jl-uboot-tool `adb3f188…` and official
  `isd_download.exe` 4.2.66 (SHA-256 `54acb059…`): `FB06` RAM upload (MengLi-encrypted 512-byte
  blocks, CRC16-CCITT init 0), `FD07` RAM read (in-place transform; only for just-uploaded inactive RAM),
  `FB08` jump, then helper commands `FC0A` (online device / ID), `FC0B`, `FC14`, `FD05` flash read
  (addr32BE, len16BE, 256-byte chunks), `FC0C` reset.
- RAM helper: official BR23 `br23loader.bin` (11,264 B, SHA-256 `7384429e…6ddf`, identical to
  fw-AC63_BT_SDK `94b46e39`) **patched** to bypass its QE status-register setter at `0x138FE`
  (`7A04`→`8000` rts): `candidate.qe-bypass.encrypted.bin` SHA-256 `9b93bd58…413ea`, upload `0x12000`.
  Stock helper is rejected because it can issue WREN+WRSR at startup.
- First acquisition (`gk10-original-20261020.*`, ~00:52 UTC) stopped after helper launch because the
  script misparsed FC0B as a full JEDEC ID; files are empty and not backups. v2 script
  (SHA-256 `7047ea1e…3d6c`) succeeded ~00:56 UTC.
- **Original dumps:** `firmware/GK10-Lite-98-original-read1.bin` and `…read2.bin`, 524,288 bytes each,
  identical, SHA-256 `3c67cbd96d02e8654e98d55d6b3cb7a913b87b9e73e78be2087be675441897b9`.
- Decoded: `GK10-Lite-98-app.bin` 183,340 B SHA-256 `68084a74…5d2d5275` (app CRC16 `68C1`, area CRC
  `F2A7`), `cfg_tool.bin` 916 B SHA-256 `21334cce…f1ec8`. App area at raw `0x3000` (12,288), app region
  184,544 B, chip key `8947` (CRC-checked isd_config record), SFC re-encryption reproduces the raw region
  exactly (`firmware/decode-manifest.json`). XIP VMA = app-file offset + `0x01E00120`.
- Installed uboot = byte-identical to the official BR23 `uboot.boot` (`research/safe-flash-20261020/bootloader-proof/`).
- Mask ROM `0x110000..0x1127FF` (10,240 B) read twice, SHA-256 `98010231…0b8e6`
  (`firmware/GK10-Lite-98-mask-rom-110000-1127FF.bin`), 02:56 UTC (first try 02:49 stopped:
  `Get-FileHash` missing in the guarded PowerShell; no retry in that run).
- SFDP 256 B read twice, SHA-256 `f4128349…127d` (`firmware/GK10-Lite-98-CD7013-SFDP.bin`), 03:04 UTC.
- After each session one `FC0C` reset returned the normal `1A2C:B001` identity; owner confirmed typing
  after ROM/SFDP sessions. FC0C usually returns **WinError 121** (device disconnects before ack).

**Static only:** an earlier BLE route (custom OTA loader reader, 736-byte inert BLE reader patch,
5,056-byte inert USB HID reader, 16-byte BLE→USB-ROM bridge ELF) was built offline and never sent;
superseded by `FF EE DD CC`. Raw-flash decryptor `flash-decrypt-audit/inspect_raw_dump.py` validated
on four official samples before the GK10 dump existed.

Sources: `firmware/README.md`, `research/persistent-extraction-20261020/br23-live-read-plan/RESULT.txt`,
`…/br23-dump/INSTRUCTIONS.txt`, `…/br23-dump/gk10-original-20261020-v2.receipt.json`,
`…/br23-helper-side-effect-review/RESULT.txt`, `research/updater-readback-20261020.txt`,
`research/safe-flash-20261020/live-rom-20261020/`, `…/live-sfdp-20261020/`.

## 4. Battery-at-90% analysis and patch candidates (2026-10-20)

**Established**
- Symptom: display, `0E` status and BLE Battery Level all reported 90 for the keyboard's whole life,
  including until shutdown. Uncached BLE 2A19 read 2026-10-20 16:26:29 UTC = `0x5A`. DEVICE.
- Cause: the report routine (app `0x19AD8`) rounds the level held in RAM byte `0x4340` and **writes it
  back** (store at app `0x19B3A` / XIP `0x01E19C5A`). Both the `+1` charge step (app `0x1D524`) and
  `-1` discharge step (app `0x1E102`) round back to 90: 90→91→90 and 90→89→90. Battery table at app
  `0x257C0` (663 entries, levels 10..100). STATIC; independently re-audited several times.
- Retained RAM capture (03:30 UTC) while wired: stored 90, ADC-table target 100, report guard 0. DEVICE.
- Candidates (all in `firmware/`):

| Folder | Change | Status |
|---|---|---|
| `battery-fix-candidate-20261020/` | `+1`→`+10` at app `0x1D525` (`18 81`→`18 8A`), needs CRC/erase | **Superseded, charging-only; never flash** |
| `battery-fix-bidirectional-20261020/` | write-back `98 40`→`00 00` nop; raw SHA `f7e8a745…fb6b`; sectors `0x1C000`+`0x3000` need erase | Superseded (two-sector erase) |
| `battery-fix-program-only-20261020/` = `battery-fix-48byte-program-only-20261020/` | store→load, 4 bits cleared in raw `0x1CC2B..0x1CC5A` (`72→70`,`5D→59`,`FE→F6`,`F8→78`), CRCs preserved; raw SHA `6d9e1f1d…f8fa` (both folders contain the same image) | Offline only; preferred mid-10-20 but **not used** |
| `battery-fix-32byte-program-only-20261020/` | store→load, 6 bytes / 10 bits cleared in raw `0x1CC40..0x1CC5F` (one aligned 32-byte span, inside one 64-byte window), CRCs `68C1`/`F2A7` preserved; raw SHA `d294df8e…d293`, app SHA `26a58178…c273` | **This is the one flashed** (§6) |

- Limitations recorded for the flashed variant: removes the reporting clamp (reports unrounded stored
  value, incl. exceptional values outside 10..100); 1022 of 1024 partial-bit states mismatch CRCs (uboot
  does not check payload CRCs, only 30-byte metadata CRCs). STATIC.
- Downstream: BLE Battery Level handler and the PC7 display sender both read the same `0x4340` byte;
  display receives a 24-bit numeric/status word over PC7 (receiver unidentified). STATIC.

Note `firmware/README.md` still says the 32-byte candidate has "no live writer enabled" — stale.

Sources: `firmware/README.md`, `firmware/battery-fix-*/README.md|READ-ME-OFFLINE-ONLY.txt|manifest.json`,
`research/battery-debug-20261020/ROOT-CAUSE.md`, `research/safe-flash-20261020/CURRENT-STATUS.md`,
`…/battery-90-root-cause-recheck/RESULT.md`, `…/battery-patch-countercheck-offline/RESULT.md`.

## 5. Recovery / flash-safety research (2026-10-20)

**Established**
- Uboot validates metadata header CRCs, not app payload CRCs. A valid-header app that hangs cannot
  reach `FF EE DD CC`; invalid metadata leads to a **UART** recovery wait, not USB. No persistent OTA
  rescue record exists in the image. Dual-bank is disabled; enabling it gives no trial-boot rollback. STATIC.
- BR23 hardware USB_KEY entry needs a `0x16EF` pattern clocked D+/D- within ~10 ms; ordinary PC USB
  (Intel `8086:43ED` xHCI, test modes, port cycle) cannot generate it. STATIC.
- Stock app repoints P33 reset/wake selector from PB3 to matrix row PB11; switch-reset not armed. STATIC.
- OFF/cable "cold reset witness" (13:03 UTC): from native ROM, owner unplug, 55.7 s absence, normal HID
  returned first. Shows return from that ROM state only. DEVICE.
- Knob push = matrix row 6 / col 17 = PB5-PC3 (three retained-RAM captures 03:46–03:47 UTC). DEVICE.
- SR1 = `0x00` (03:49) and SR2 = `0x00` (04:12) via fixed read-only probes; SPI0 route 0, CON `0x1029`,
  PD0–PD3. DEVICE.
- Helper inactivity timer = TIMER3/IRQ7 (base `0x1E0700`), resets after 3001–3100 ticks; serviced tick
  rate 957–1,031 Hz (06:24). DEVICE (conditional).
- Paired-IRQ capture (16:16 UTC): ICFG `0x01090700→0x01090500→0x01090700`, nesting 0→1→0, IPMASK 0. DEVICE.
- Port: Intel Type-C root hub port 10, ganged power, no per-port VBUS control. DEVICE (read-only query).
- Large staged design (O→R→G→B→F maintenance gate, type-0 record at `0x2F00`, RAM launchers, sector
  rollback, OTA shim, v3/v4 no-NOR rehearsals, WDT/P33 probes) was built **offline only**, all
  hardlocked; not used. The "Later route correction" chose a direct single-PP route instead.
- `FC0A` can conditionally change flash status/protection bits even with the QE bypass; `FC0B` is
  cached-ID only. STATIC (`FC0A-STATUS-SIDE-EFFECT-AUDIT.txt`).
- **No demonstrated PC-and-cable recovery from a hung or collaterally damaged application.** Never
  closed; restated in every later note.

Sources: `research/safe-flash-20261020/CURRENT-STATUS.md`, `README.md`, `RESCUE-RECORD-LIMIT.md`,
`DUAL-BANK-GO-NO-GO.txt`, `PERSISTENT-USB-RECOVERY-DESIGN.md`, `WINDOWS-USB-POWER-RECOVERY.txt`,
`research/boot-entry-20261019/RESULT-AND-NEXT-STEP.txt`, `research/persistent-extraction-20261020/RESULT.txt`.

## 6. Battery patch install (2026-10-20) — see §11 for the full write log

**Established (DEVICE)**
- Three matched no-NOR rehearsals: root1 17:07 UTC stopped before helper launch (config slot parser byte
  `E8`→`05`); root2 17:25 stopped at `0x31000` (FF vs old VM header); root3 17:43 passed — four full reads
  all SHA-256 `756fde26…1510`; only VM `0x31000..0x34FFF` differs from the 10-19 backup (A erased, B
  holds a CRC-coherent record log: normal settings rotation). Protected prefix `[0,0x31000)` matched.
- Owner-authorized direct32 write 18:10:46 UTC: one Page Program, no erase. Pre ×2 `756fde26…1510`,
  post ×2 `17e71650…bdfced`; exactly six bytes changed, all 1→0:
  `0x1CC43 77→60, 0x1CC49 FE→F4, 0x1CC4E 33→23, 0x1CC4F F3→F1, 0x1CC55 A9→A8, 0x1CC5A F8→78`.
  Receipt `PATCH_BYTES_VERIFIED_RESET_ELIGIBLE`; `policy_failed=true` only because FC0C timed out
  (WinError 121). Owner confirmed wired typing.
- Effect: display 90 → **91%** (owner, USB connected, switch OFF); later `0E` replies 94, 95, 96, then
  `0x64` (100%) during the lighting tests (~18:32–18:58 UTC). Charging progression demonstrated.

Sources: `research/safe-flash-20261020/direct32-writer-active-host-offline/POST-FLASH-RESULT.md`,
`…/CURRENT-STATUS.md` (sections "Matched direct32…", "Fresh-config…", "Matched32 fresh-baseline…").

## 7. Battery discharge follow-up and BLE diagnostic (2026-10-24)

**Established**
- Owner: after charging to 100%, ~50 h cable-free BT use with RGB on; keyboard and Windows stayed at 100%.
  Uncached 2A19 read 2026-10-23 22:42:03 UTC = `64` (100). OFF→BT restart did not help. DEVICE.
  **The direct32 patch is therefore an incomplete gauge repair.**
- Static mechanisms (gauge reads ADC channel 11 / **PC6**, calibrated cache, not a fresh conversion):
  a calibrated result ≤999 sets charge-direction byte RAM `0x76D8`=1 and sampling never clears it
  (charger-unplug event 5 does); with direction≠0 and stored 100 the upward-only selector can't decrement.
  Alternative: stale/high cache or calibration/sensor/wiring fault. Target 100 when 100-sample average ≥2636
  (next band 90). STATIC; mechanism **not** reproduced live.
- Retained USB snapshots (394 B ×2 each): Capture01 23:00 UTC (switch accidentally went OFF; fresh wired
  startup: state 100 / target 0 / count 31); attempt02 (no device command); Capture03 23:07 UTC (BT, USB
  attached for minutes: state 100, target 100, latest 2733, PC6 raw 770, ref 338, trim 168,
  `floor(770*1200/338)=2733`, direction 1); attempt04 (no device command). Conclusion: USB attachment
  masks the wireless state; early-plug repeats abandoned. DEVICE.
- AE10 diagnostic: the existing AE30/AE10 dynamic read characteristic (handle `5F`, app body
  `0x2071C..0x20731`, 22 bytes) was rewritten to return **384 bytes from RAM `0x7570..0x76EF`** (target
  `0x7578`, sample count `0x758B`, reference `0x75E0`, latest `0x76C8`, sum `0x76CC`, init `0x76D0`,
  low `0x76D4`, direction `0x76D8`, latch `0x76DC`, holdoffs). Two-byte tail `B954` at app
  `0x20732..0x20733` keeps CRCs `68C1`/`F2A7`. The 24-byte prototype (`diagnostic-ae10-offline/`,
  RAM `0x76C8..0x76DF`) was superseded by the wide version. STATIC + DEVICE.
- Install used the SFDP 512-byte erase `8A` on `[0x23800,0x23A00)` (avoids the OEM USB callback at
  `0x23250` inside the 4 KiB sector) plus two 256-byte programs (§11). DEVICE.
- Post-install cable-free reads (local 02:25:58 / 02:27:09 / 02:29:34 = 00:25–00:29 UTC): target 100,
  latest 2669/2658/2669 (>2636), reference 338/339/338, direction 0, init 1, low 0, latch 0, smoothing 0,
  all guards 0; 2A19 = 100 at 00:26:18 and 00:29:43. Pipeline is active; stuck direction=1 not
  reproduced. Reads are fragmented/non-atomic; do not combine count and sum. DEVICE.
- "No further repair patch is justified yet." Next useful step: read AE10 after a long uninterrupted
  wireless period, before plugging USB or restarting.

Sources: `research/battery-discharge-20261024/CASE-STATUS.md`, `WIRELESS-OBSERVATIONS.md`,
`discharge-gates-audit.md`, `sensor-audit.md`, `retained-snapshot/CAPTURE-0{1..4}-NOTE.md`,
`diagnostic-ae10-offline/README.md`, `diagnostic-ae10-wide-offline/README.md`,
`diagnostic-ae10-wide-offline/install-host-offline/LIVE-INSTALL-01-REVIEW.md`.

## 8. What is installed on the keyboard now (as of last note, 2026-10-24 ~00:30 UTC)

- Full raw flash SHA-256 **`5854b448e09fc21b1c0cf485f740a21e31d323663fee88d0ecc357be724c1416`**
  (two equal post-install reads, `…/live-install512-20261024-01/post{1,2}.bin.partial`).
- Application SHA-256 **`0d6661315d36cb812f412eafb549f9fb98fae947f6412480431cccf4fdcf04d5`**,
  183,340 B, app CRC `68C1`, area CRC `F2A7`; directory-header CRCs `8825`/`4EC7` unchanged.
- Differs from the original app at exactly **29 byte positions** = 6 battery-patch bytes + 23 AE10
  diagnostic bytes (`research/firmware-mods-20261024/FINDINGS.md`, `current-installed/manifest.json`).
- VM settings: active bank `0x33000`, 53 records, end offset `0x15ED` (pre-install baseline
  `1f64eb94…a8ba` differs from the 10-20 post-patch image only in VM).
- Last owner-confirmed physical state: USB unplugged, switch BT, typing normally, display 100.
  Both one-use install claims consumed. No later device note exists until 2026-12-04 (the decompile
  session did not touch the device).

## 9. Lighting (2026-10-20, local ~20:32–20:58 = 18:32–18:58 UTC)

- `07 03 01 01 00 00` (dim red) then `07 00 03 02 00 07` (rainbow restore), three runs: writes OK,
  **no visible change**. DEVICE (negative/inconclusive).
- `gk10-volatile-rgb-frame-test.ps1`: 136 `F0` frames (18 subdued red "pixels" = 54 bytes) in 15 s then
  rainbow restore: owner saw red/stopped lighting then rainbow. DEVICE.
- `gk10-comet-lighting.ps1`: 181 `F0` frames, cyan/purple streak; **owner confirmed visible movement**.
  DEVICE. These are volatile; nothing persistent written (beyond the `07` setting commands).
- Later correction (2026-10-24): the renderer has **8 logical RGB slots** (24 bytes), not 18 zones;
  the 54-byte `F0` copy overruns into USB descriptor callback pointers, so the historical 54-byte
  scripts should not be re-run. STATIC.

Sources: `research/lighting-probe-20261020/RESULT.md`, `research/firmware-mods-20261024/FINDINGS.md`, `lighting.md`.

## 10. Other investigations (briefly)

- **Bluetooth RCSP (2026-10-19/20, ~22:10–23:30 UTC 10-19):** owner paired; standalone `jl_auth_2.0.0.js`
  auth with SDK default key succeeded; opcode03 info: protocol `0x20`, single-bank + separate loader
  required (`00 01`), SDK category 01, sizes 128/540, attribute19 = 00, project code/UBOOT version
  omitted. One authenticated `E4` EXIT_UPDATE_MODE: silent, RCSP still answered. One 16-byte
  `AA55CC33 0E` frame on AE40: no reply; CCC restored. `E1` deliberately **not** sent (it sets
  `rcsp_update_status=1`). DEVICE. (`research/no-adapter-20261020/RESULT.txt`,
  `research/gk10-ble-entry-20261020/RESULT.txt`, `research/persistent-extraction-20261020/gk10-e4-live-fingerprint.txt`)
- **JL dongle-info query on B001** (00:04 UTC 10-20): timed out; OEM status answered before and after. DEVICE.
- **Knob:** ~10 s hold switches knob from volume to colour control (documented 5 s Office/Gaming
  toggle); no USB change, not a boot gesture. DEVICE.
- **Ajazz/Semico sibling (2026-10-19):** AK820 MAX PLUS XY V1.0.4.6 (zip SHA-256 `e34304dd…9715`);
  updater `700N(0X3B4F)defineV9_20230316.exe` (SHA-256 `728f97e5…dedd2`) embeds 32 KiB `BIN/115`
  (SHA-256 `d9b3ef8c…0fa6`, saved as `evidence/vendor/AJAZZ-REFERENCE-ONLY-not-GK10.bin`); entry
  Feature report `07 EE DD 00…`, streams `0x1000..0x5F00` 7 bytes/report, upload-only. Image is a China
  Resources Semico 16-bit-word MCU (VID 1A2C PID 7F08, "SEMICO"), CS45M93-family hypothesis
  (12K×16 program, low-speed USB); not MSP430. **Applies to the Ajazz sibling only, not the GK10.** STATIC.
  (`research/semico/protocol-findings.md`, `research/isa/FINDINGS.md`, `research/usb-followup/bootrom/FINDINGS.md`,
  `research/usb-followup/oem/oem-usb-readback-findings.md`)
- **REA 6.7.0** installed locally under `tools\rea` (`--ignore-scripts`, no global setup); only PE
  inventory of the Ajazz updater; Ghidra was not available then (it is in `tools/ghidra-12.1.4` by
  2026-12-04). (`research/rea-assess/assessment.txt`)
- **PID collision:** OneXPlayer also uses 1A2C:B001 (FF01, different packets); irrelevant. STATIC.
- **Firmware-mod ideas (2026-10-24, `research/firmware-mods-20261024/FINDINGS.md`):**

| Idea | Confidence |
|---|---|
| Remap/macro editor on existing protocol | Bank-1 remap DEVICE; macros/Fn bank STATIC |
| Fn layer via existing 2nd keymap/macro bank (Fn or configurable latch); 3rd stored bank exists, selection unknown | STATIC |
| Knob: rotate = prev/next track, click = play/pause; tunable hold (scan iterations, needs calibration) | STATIC, "strong localized patch candidate" |
| Custom standalone RGB effects via existing timer + 8-slot producer + 14-branch effect dispatcher | STATIC; needs bounded 24-byte F0 handler first |
| PC-reactive lighting | Concept DEVICE (wired comet); needs safe transport + slot map |
| Status lighting, wireless power profiles, numeric display overrides (24-bit word over PC7) | HYPOTHESIS/STATIC |
| Diagnostic dashboard on AE10 | Foundation DEVICE (installed) |
| Tap/hold/chords; BLE configuration channel | Larger projects; no existing path |

- **Companion app** (`companion/`, 2026-10-24): native Tk/ttk Windows app (`Launch.cmd`, `Demo.cmd`),
  runtime `research/no-adapter-20261020/ble-tools/.venv` + hidapi 0.15.0. Reads AE10/2A19 telemetry
  (requires BT + unplugged confirmations), keeps history/logs, builds normal/Fn remaps, macros (≤60
  events), `07` lighting, `0C`/`0D`, Fn latch; sends only after explicit Apply, reports
  "sent_unacknowledged". Deliberately excludes RGB streaming, firmware flashing, resets, bootloader
  entry, raw commands, BLE configuration. 8FFF requires recorded GK10 serial. 77 offline/GUI tests passed;
  one live read-only BT observation saved; **no hardware settings applied during development**.
  (`companion/README.md`, `companion/DEVELOPMENT.md`, `companion/qa/validation-20261024.json`)

---

## 11. Device-modification history (every write to the keyboard, in order)

Volatile = RAM/USB-mode only; Persistent = touches flash (array or VM settings).

| # | When (UTC) | What | Persist? | Verification / outcome |
|---|---|---|---|---|
| 1 | 2026-10-19 (local evening) | Status `0E` queries via dongle/B001 (repeated throughout later sessions) | No | Replies recorded |
| 2 | 2026-10-19 | Via dongle 8FFF: `06 01`, `04 01 39 29` (Caps→Esc), then `04 01 39 39` restore | VM settings (onboard remap) | Owner confirmed Caps acted as Esc; restored. No ack |
| 3 | 2026-10-19 ~22:10–23:30 | BLE: pairing (owner), CCC enable/disable on AE02/AE42, RCSP auth, opcode03 ×3, `E4` ×1, AE40 16-byte status frame | No (pairing/session state only) | Responses saved; notifications restored |
| 4 | 2026-10-20 00:04 | JL dongle-info HID request to B001 | No | Timed out |
| 5 | 2026-10-20 (local) | Owner knob hold ~10 s | Mode setting | Knob now colours instead of volume |
| 6 | 2026-10-20 00:41:50, 00:52:20, 00:56:05 | `FF EE DD CC` entry ×3; INQUIRY; QE-bypass helper upload to RAM `0x12000` + `FB08`; `FC0A/FC0B`; `FD05` reads; `FC0C` reset | Volatile (helper startup may touch status only via FC0A; QE setter bypassed) | 00:52 attempt stopped (parser bug, empty files); 00:56 two equal 512 KiB reads `3c67cbd9…97b9`; normal B001 returned |
| 7 | 2026-10-20 02:49 / 02:56 | Mask-ROM read session (first stopped on Get-FileHash) | Volatile | ROM ×2 `98010231…`; typing confirmed |
| 8 | 2026-10-20 03:04 | SFDP read | Volatile | ×2 equal; typing confirmed |
| 9 | 2026-10-20 03:24 | dry32 RAM-only rehearsal (8,394 commands, 4 full reads) | Volatile, no NOR write | All reads = original; typing confirmed |
| 10 | 2026-10-20 03:30 | Retained-battery RAM capture | Volatile | stored 90 / target 100 / guard 0 |
| 11 | 2026-10-20 03:46–03:47 | Knob retained-key captures ×3 | Volatile | PB5-PC3 identified |
| 12 | 2026-10-20 03:49 / 04:12 | SR1 / SR2 read probes | Volatile | both `0x00` |
| 13 | 2026-10-20 05:18 | Inert SPI48 RAM exercise | Volatile | 288 commands; one RAM counter byte `0x18A8C` 00→01 |
| 14 | 2026-10-20 05:34 / 05:40 | TIMER3 calibration (stopped pre-launch), bare `FB08` reset to `0x1127F4` | Volatile | Normal enumeration; typing confirmed |
| 15 | 2026-10-20 06:12 | Physical SPI48 read (SR1/SR2 + 48-byte window ×2) | Volatile | All status 0; window = original |
| 16 | 2026-10-20 06:24 | Normalized TIMER3 observation | Volatile | 957–1,031 Hz |
| 17 | 2026-10-20 13:03 / 13:08 | OFF/cable cold-reset witness; returning-context probe (stopped at SP `0x10FF0` ≠ USP `0x10FC4`) | Volatile | Normal HID returned; typing confirmed |
| 18 | 2026-10-20 16:16 | Paired-IRQ RAM probe (16 commands) | Volatile | ICFG/IPMASK recorded |
| 19 | 2026-10-20 16:26 | BLE 2A19 read | No | 90 |
| 20 | 2026-10-20 17:07 / 17:25 / 17:43 | Matched direct32 no-NOR rehearsals root1/root2/root3 (incl. two volatile 512-byte RAM config-normalization writes in root2/root3) | Volatile | root1/2 stopped safely; root3 passed, image `756fde26…1510` ×4 |
| 21 | **2026-10-20 18:10:46** | **Direct32 NOR Page Program, raw `0x1CC40..0x1CC5F`, 6 bytes / 10 bits 1→0** | **Persistent (flash)** | Pre ×2 `756fde26…`, post ×2 `17e71650…`; exactly 6 intended bytes; reset WinError 121; typing confirmed; display 91% |
| 22 | 2026-10-20 ~18:32–18:39 | `07` lighting setting ×3 runs (red trial + rainbow restore) | Likely VM/lighting setting | No visible change |
| 23 | 2026-10-20 ~18:56–18:58 | `F0` frames ×136 and ×181 + `07` rainbow restore | Volatile frames (+ restore setting) | Visible red, then moving comet; rainbow back |
| 24 | 2026-10-23 22:42 | BLE 2A19 read | No | 100 |
| 25 | 2026-10-23 23:00 / 23:07 | Retained USB snapshots Capture01/03 (boot entry, helper, RAM reads, reset); attempts 02/04 sent no device command | Volatile | 394 B ×2 equal each |
| 26 | 2026-10-24 00:07 | Read-only rehearsal attempt01 | none | Waited out; zero device commands; claim consumed |
| 27 | 2026-10-24 ~00:15 | Read-only rehearsal attempt02: 4,365 pre-reset commands incl. 2 RAM normalization writes; 2 full reads + SR1/SR2 | Volatile | Reads `1f64eb94…a8ba` ×2; SR 00; reset WinError 121; typing confirmed |
| 28 | **2026-10-24 00:24:09–00:24:37** | **AE10 diagnostic install: `FB01` erase 512 B @ `0x23800` (opcode 8A), `FB04` 256 B @ `0x23800` and `0x23900`** | **Persistent (flash)** | Baseline ×2 `1f64eb94…`; erased image `58166dd0…` (only 512 B FF); post ×2 `5854b448…`; 23 bytes changed in `[0x2383D,0x23854)`; 12 status reads 00; 10,571 commands replayed independently; reset WinError 121; owner confirmed BT typing, display 100 |
| 29 | 2026-10-24 00:25–00:29 | AE10 384-byte reads ×3, 2A19 ×2 | No | Diagnostic working |
| 30 | 2026-10-24 | Companion validation: one live read-only BT observation | No | Saved |

Not ever done: dongle firmware access or writes; any write with a vendor updater; OTA/`E1`/`E3`;
`FC0D`/`FC12`; status-register writes; full-sector or chip erase; any write of the bidirectional,
`+10`, or four-bit/48-byte images.

**Current installed state:** see §8 (raw `5854b448…1416`, app `0d666131…04d5`).

## 12. Safety rules and procedures the sessions followed / established

Preservation and identity
- Keep `firmware/GK10-Lite-98-original-read{1,2}.bin` unchanged; they are the only pristine backup.
- Every live session takes **two complete, equal reads** before and after; writers preserve the
  **current** VM suffix rather than writing a historical whole-image hash (VM rotates normally).
- Bind every session to exact identities: B001 `HID\VID_1A2C&PID_B001&MI_00\7&2AC276E5&0&0000`,
  boot `USB\VID_4C4A&PID_2342\5&9D65A2E&0&10`, disk `\\.\D:`/PhysicalDrive2, INQUIRY BR23/UBOOT1.00.
  Never send vendor CDBs to other disks; never use WinUSB/Zadig or driver replacement.

Guarded sessions
- Hash-pinned source; `LIVE_*`/write flags literally false in the frozen copy; a separate one-flag
  enabled derivative is independently diffed before use; **durable one-use claim**, never reused or
  deleted even if zero commands were sent; journal + receipt for every command.
- Owner-present typed READY challenge; owner confirms switch position, cable state and typing after.
- No automatic retry, no automatic rollback; an indeterminate transfer stops the sequence permanently.
- Single `FC0C` reset at the end; WinError 121 is recorded as uncertain, not retried; recovery from a
  ROM stop = owner unplugs ≥60 s (OFF/cable), replugs, confirms typing.

USB-ROM/helper allowlist
- Use only the QE-bypass helper `9b93bd58…413ea`; the stock helper may write SR1/SR2.
- `FD07` only on the just-uploaded inactive RAM range (it transforms RAM in place).
- Never send `FC0D` (flash command table), `FC12` (chip-key burn), `FB00/FB01/FB02` (erase), `FB04`
  (program) outside a reviewed, owner-approved transaction; prefer `FC0B` over `FC0A`.
- Don't run the full jl-uboot-tool CLI (auto upload/jump/info).

Never do
- Never flash the AK820/Ajazz image or run the Royuan/AK820/AK870/700N updaters
  (`evidence/vendor/ajazz-700N-updater.DO-NOT-RUN.exe`); don't transplant sibling commands blindly.
- Never send the superseded `battery-fix-candidate` image; never send sparse AND-mask files to an updater.
- Never rerun the consumed direct32 writer or install script.
- Never send an OTA loader / `E1` / `E3` just to probe (staging/VM defrag erases before rejection).
- Don't short U2 or unidentified pads; no programmer "unlock" (may erase).
- Don't re-run the 54-byte `F0` frame scripts (RAM overlap into USB descriptor callbacks).
- Don't execute `research/safe-flash-20261020/ROM-MARKER-TEST.md` as written.
- Don't label ADC/accessor units as pack volts; don't average fragmented AE10 count/sum.
- Don't send unknown opcodes or sweeps; unknown/update packets are not "read-only" because the goal is a backup.
- Any new flash write needs fresh explicit owner approval naming the exact operation (previous
  approvals are per-operation: the 32-byte approval did not cover the 512-byte erase).

Sources: `research/persistent-extraction-20261020/br23-live-read-plan/RESULT.txt`, `…/br23-dump/INSTRUCTIONS.txt`,
`research/safe-flash-20261020/CURRENT-STATUS.md`, `README.md`, `POST-FLASH-RESULT.md`,
`research/battery-discharge-20261024/CASE-STATUS.md`, `keyboard-research.md`, `extraction-status.txt`.

## 13. Dead ends and superseded hypotheses

| Hypothesis / route | Fate | Superseded by |
|---|---|---|
| GK10 MCU is a Semico 16-bit-word part (from Ajazz image) | Wrong for GK10; Ajazz-only | JieLi BR23 ROM identity (§3) |
| AK820 Feature-report `07 EE DD` entry; sinowealth-kb-tool | No Feature reports on GK10 | `FF EE DD CC` |
| Fn+4 selects wired; cable B001 "silent" | Mode-dependent | OFF switch + cable (`0E…03`) |
| "No firmware dump exists" (extraction-status, usb-only, persistent-extraction RESULT, no-adapter RESULT, keyboard-research header) | Stale | `firmware/README.md` (10-20 dumps) |
| Lenovo Aurora API / Microsoft Update / Lenovo product pages / Aurora 1.1.26.1 auth API | No firmware | — |
| External USB_KEY adapter / USBUpdater 4.0 purchase | Not needed | Software entry |
| BLE RCSP / OTA-loader reader / BLE→USB-ROM bridge; `E4`, AE40, JL dongle-info probes | No entry found | Software entry |
| U2 as external boot flash / MISO-suppression entry | Unsupported (PD pins not on LQFP48) | — |
| MSP430 ISA for sibling | Rejected | — |
| `SetUsbSleepTimer`/`SetUsbKeyResponseTimer` are no-ops | Wrong | Implemented `0C`/`0D` |
| Battery reports a hard-coded constant / ADC unimplemented | Wrong | Rounding write-back bug |
| `+10` battery candidate; bidirectional two-sector nop | Superseded | Program-only store→load |
| Four-bit 48-byte program-only candidate (preferred for a while) | Not used (crosses 64-byte boundary) | 32-byte six-byte candidate |
| Staged O→R→G→B→F maintenance gate, OTA shim, sector rollback | Built offline, unused | Direct32 risk-accepted route |
| "Patch fixes battery" | Partial: charging only shown | 2026-10-24 discharge failure |
| Stuck charge-direction=1 as discharge cause | Not reproduced in post-install reads | Open |
| 18 independent RGB zones | Wrong | 8 logical slots |
| Early-plug USB retained snapshots to see wireless state | Abandoned (USB masks state in ≤202 IRQ passes) | AE10 BLE export |
| Knob long-press as boot/recovery gesture | No | Office/Gaming toggle |

## 14. Open questions (unresolved as of the last note)

1. Why the gauge stays at 100 over ~50 h wireless: stale/high PC6 cache, divider/wiring/calibration,
   intermittent direction latch, or real? Needs AE10 reads after long uninterrupted wireless use.
2. Real battery-pack voltage mapping (divider, reference) — unknown; ADC units ≠ volts.
3. Display receiver on PC7 (24-bit word) — identity and accepted values unknown; unrounded values
   (patch removed clamp) not tested on the display.
4. **PC-and-cable recovery from a hung/damaged app** — none demonstrated; also no qualified hard reset
   (OFF-switch battery isolation unproven; J1/J2 battery lead unidentified).
5. NOR repeat-program / interrupted-program behaviour of CD7013 (TH25D-40UB mapping conditional; RDID
   mismatch with PDF).
6. Why `FC0C` reset always returns WinError 121 (benign so far).
7. Exact silicon (AC6351B vs D vs OEM variant) and whether flash is in-package.
8. Fn bank 2 runtime behaviour; 3rd stored bank selection; `0C` value range mismatch (1..4 vs 0..3).
9. Physical order of the 8 RGB slots; safe bounded `F0` handler; why `07` produced no visible change.
10. BLE configuration channel (AE10 is read-only diagnostic).
11. Dongle 8FFF firmware (v0.6) never read; dongle protocol beyond `0E` status.
12. Effect of the patch's removed reporting clamp on an exceptional restored value (e.g. 255).

## 15. Contradictions found between notes

- Top-level notes vs `firmware/README.md`: "no dump" vs two verified dumps — the latter is later and correct.
- `firmware/README.md` / `research/safe-flash-20261020/README.md` / `ROOT-CAUSE.md` say "no flash write";
  `CURRENT-STATUS.md` + `POST-FLASH-RESULT.md` (later) record the 2026-10-20 write. Prefer the latter.
- `CURRENT-STATUS.md` "What is established" still calls the 32-byte candidate "never installed" and lists
  the four-bit 48-byte option as preferred; its head and the "Later route correction" section record
  that the 32-byte candidate was installed.
- `battery-fix-program-only-20261020` and `battery-fix-48byte-program-only-20261020` contain the same
  target image (`6d9e1f1d…`); they are one candidate, not two.
- Lighting RESULT "18 RGB positions" vs firmware-mods "8 logical RGB slots" — later note wins.
- `keyboard-research.md` 0C/0D "no-op" vs `usb-only-findings.txt` / firmware-mods "implemented".
- `keyboard-research.md` treats the Semico chip as this keyboard's family; later notes restrict it to the
  Ajazz sibling.


Note: §8, §11 and §12 are maintained in [device-and-access.md](device-and-access.md), §13 in [dead-ends.md](dead-ends.md) and §14 in [open-questions.md](open-questions.md); the copies here are the 2026-12-04 snapshot.
