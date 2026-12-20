# Device and access

Status: facts from the October sessions (digest of their notes, re-checked against each other on 2026-12-04),
plus 2026-12-04 static findings. Updated 2026-12-05. Detailed October history: [history-2026-10.md](history-2026-10.md).

**Before touching the device:** read "Safety rules" below. Any write needs the user's explicit go-ahead
naming that exact operation.

## Identity and hardware

**Established**
- Lenovo 联想极光键盘 GK10 Lite 三模版 98 (Aurora GK10 Lite, tri-mode, 98 keys, membrane),
  label made 2026-03, serial number on the label (kept in `local/device.json`, not in git). Its serial prefix identifies the Lenovo black GK10 Lite 98
  SKU (item.lenovo.com.cn/product/1053488). DEVICE (label) / STATIC (store page).
- USB IDs: keyboard `1A2C:B001`, bcdDevice `0x0022` (fw "0.34"), strings "Shinetek Technology" /
  "Gaming keyboard", no serial index. Dongle `1A2C:8FFF`, bcdDevice `0x0006`, "2.4 Wireless Device",
  serial `<receiver serial, in local/device.json>` (only returned when ≥34-byte string buffer is requested; a 2-byte
  request returns `02 03`). DEVICE (by 2026-10-19, pre-extraction USB sessions).
- Physical switch: `2.4GHz / OFF / BT`. **Wired mode = switch at OFF, receiver unplugged, cable
  reconnected** (Fn+4 does not select wired). DEVICE (2026-10-19, `research/photos/wired-off-mode/findings.txt`).
- B001 normal USB layout: one configuration, 91 bytes, 3 HID interfaces; IF0 vendor FF02/0002 with
  IN `0x84`/OUT `0x04` 64-byte interrupt endpoints; IF1 boot keyboard IN `0x81`; IF2 IN `0x83`.
  No MSC/DFU interface; FeatureReportByteLength = 0 on all collections; GET_INPUT_REPORT returns
  nothing; MSFT OS string-EE read returns ordinary product string. DEVICE (by 2026-10-19).
- Dongle: one 116-byte configuration, 4 HID interfaces, USB 1.10, EP0 64. DEVICE (by 2026-10-19).
- Bluetooth: LE name "Lenovo GK10 Lite", MAC `<in local/device.json>`, ManufacturerId `0x05D6` (JieLi),
  LMP subversion `0x0772`. GATT 180A: SHINETEK / hid_keyboard / HW-FW-SW 0.0.1, PnP 1A2C:B001 v0022;
  Serial 2A25 = "000000", System ID 2A23 = 8 zero bytes (SDK defaults). Vendor services AE00
  (RCSP: AE01 write-no-rsp, AE02 notify; decl. handles 129/131), AE30 (incl. AE10), AE40 (AE41/AE42). DEVICE
  (2026-10-19 BLE session, modification-history row 3).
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

## Reading and writing firmware (summary)

- Software entry to the BR23 USB ROM: one 65-byte HID output report `00 FF EE DD CC 00…` to B001 MI_00
  [device, 2026-10-20]. In the firmware this is `hid_vendor_rx_data` → `sys_reboot_to_usb_download`
  (RAM code `0x2000120`), which writes the ROM boot magic "usb" and soft-resets [static, 2026-12-04].
- In ROM mode: SCSI pass-through to the BR23 disk; upload the **QE-bypass helper** (`9b93bd58…413ea`) to RAM
  `0x12000`, jump, read flash with `FD05`, reset with `FC0C` (usually returns WinError 121; benign so far).
  Details and scripts: §3 of [history-2026-10.md](history-2026-10.md).
- Flash layout: 512 KiB TsingTeng-class NOR (JEDEC `CD 70 13`); uboot (identical to official BR23 `uboot.boot`),
  app area at raw `0x3000` (184,544 B, encrypted with chip key `8947`, decoder
  `research/persistent-extraction-20261020/flash-decrypt-audit/inspect_raw_dump.py`). **VM** (single home): reserved
  `0x31000`–`0x6CFFF` (240 KiB, app directory); banks in use `0x31000`–`0x34FFF` (normal rotation) [both dumps].
  Full raw layout: [patching-guide.md](patching-guide.md#flash-layout-512-kib-static-both-dumps). Uboot checks metadata CRCs, not app payload CRCs.
- Pristine backups: `firmware/GK10-Lite-98-original-read(1, 2).bin` (SHA-256 `3c67cbd9…97b9`) — never modify.
- **No proven PC-and-cable recovery** if a patched app hangs before it can accept `FF EE DD CC`
  (see [open-questions.md](open-questions.md); what does and doesn't work per failure kind:
  [boot-and-recovery.md](boot-and-recovery.md)).
- Anti-clone checks in the app (chip key block, flash UID) would break a transplanted image: see
  [subsystems/system-runtime.md](subsystems/system-runtime.md).

## Installed firmware (as of 2026-10-24 ~00:30 UTC; verified 2026-12-05)

> **Verified 2026-12-05 by readback** [device]: the flash below the VM (`0x00000`–`0x30FFF`: uboot, app, battery patch,
> AE10 diagnostic) is byte-identical to the 2026-10-24 image, so the app is still `0d666131…04d5`. Only the VM settings
> changed (normal rotation, lighting settings). The later battery fix changed no firmware code.
> Readback `6c0400dc…831e` ×2: [`research/readback-20261205/README.md`](../research/readback-20261205/README.md).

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

## Modification history

Recorded writes only. Writes made during the later battery fix (after 2026-10-24) are not recorded; the 2026-12-05 readback shows they touched only VM settings.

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
| 31 | 2026-10-24 01:06–01:23 | User via the companion app (USB): 33 lighting "apply" actions, each 2 host writes (`06`/`07`: profile 2, modes/colours/brightness) | Likely VM/lighting setting | App logged "host writes completed, acceptance unverified"; user saw no visible change (`companion/data/live/activity.json`) |
| — | 2026-10-24 → 2026-12-05 | Unrecorded later work (battery fix) | per readback: VM only | 2026-12-05 readback: no change below `0x31000`; VM item 2 (lighting) and item 3 byte 1 (profile 1→2) differ |
| 32 | 2026-12-05 11:09–11:13:46 | Read-only readback: `FF EE DD CC` ×2, helper upload + `FB08` ×2, `FC0A/FC0B`, `FD05` reads; owner unplugged ≥60 s between helper sessions and after (no `FC0C`) | Volatile | Two equal 512 KiB reads `6c0400dc…831e`; first attempt stopped before opening the device, second at the review token; normal `B001` back and owner confirmed typing ([README](../research/readback-20261205/README.md)) |
| 33 | 2026-12-05 11:19:47 / 11:20:24 | Bluetooth (plain LE, paired PC, switch BT, no cable): AE41 Write Command `AA 55 CC 33 04 01 39 29` then `…04 01 39 39` (20 B each) | VM settings (item 5 keymap, 2 writes each) | Owner confirmed Caps acted as Esc, then normal again (`research/bt-remap-20261205/`) |
| 34 | 2026-12-05 11:22:43 / 11:22:53 / 11:22:59 | Bluetooth AE41 Write Commands: `07 03 04 04 00 02` (static blue), `07 03 04 04 00 00` (static red), `07 00 04 02 00 07` (wave restore), profile 1 | VM settings (items 3 + 2 each) | Owner saw blue, red, then the original rainbow wave (`research/bt-remap-20261205/`) |

Not ever done: dongle firmware access or writes; any write with a vendor updater; OTA/`E1`/`E3`;
`FC0D`/`FC12`; status-register writes; full-sector or chip erase; any write of the bidirectional,
`+10`, or four-bit/48-byte images.

**Current installed state:** see [Installed firmware](#installed-firmware-as-of-2026-10-24-0030-utc-verified-2026-12-05) (raw `5854b448…1416`,
app `0d666131…04d5`).

## Safety rules

Preservation and identity
- Keep `firmware/GK10-Lite-98-original-read{1,2}.bin` unchanged; they are the only pristine backup.
- Every live session takes **two complete, equal reads** before and after; writers preserve the
  **current** VM suffix rather than writing a historical whole-image hash (VM rotates normally).
- Bind every session to exact identities: B001 `HID\VID_1A2C&PID_B001&MI_00\7&2AC276E5&0&0000`,
  boot `USB\VID_4C4A&PID_2342\5&9D65A2E&0&10`, disk `\\.\D:`/PhysicalDrive2, INQUIRY BR23/UBOOT1.00 (October, port `…&0&10`).
  On 2026-12-05 (port `…&0&5`, one internal disk) the ROM disk was PhysicalDrive1 with disk PnP `6&234B13D3&0`. These
  identities depend on the port and the disk count, so re-read them after boot entry and change only the pins. Pipe the
  review token from Git Bash: PowerShell prepends a BOM and the script refuses.
  Never send vendor CDBs to other disks; never use WinUSB/Zadig or driver replacement.

Guarded sessions
- Hash-pinned source; `LIVE_*`/write flags literally false in the frozen copy; a separate one-flag
  enabled derivative is independently diffed before use; **durable one-use claim**, never reused or
  deleted even if zero commands were sent; journal + receipt for every command.
- Owner-present typed READY challenge; owner confirms switch position, cable state and typing after.
- No automatic retry, no automatic rollback; an indeterminate transfer stops the sequence permanently.
- Single `FC0C` reset at the end; WinError 121 is recorded as uncertain, not retried; recovery from a
  ROM stop = owner unplugs ≥60 s (OFF/cable), replugs, confirms typing. (Single home of this duration: it was shown
  once with a 55.7 s absence, 2026-10-20 13:03 UTC, modification-history row 17; 60 s is the rule's margin.)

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
