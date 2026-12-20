# Installed-firmware readback, 2026-12-05

Read-only USB-ROM acquisition, owner present, wired mode (switch OFF, receiver unplugged, cable on USB port `…&0&5`).

| UTC | Step | Result |
|---|---|---|
| 11:09:03 | `FF EE DD CC` boot entry (`probe-boot.ps1`, receipt `boot-entry-receipt.json`) | ROM disk = PhysicalDrive1, `D:` |
| ~11:11 | attempt `gk10-readback-20261205` | stopped at identity check (script still pinned disk 2 in a PowerShell snippet); journal empty, device never opened |
| 11:12:10–11:12:11 | attempt `…b` | INQUIRY BR23/UBOOT1.00, helper upload + FB08, JEDEC `CD7013`, first page = October (`aed400a3…936f`); stopped at review token (PowerShell pipe adds a BOM) |
| — | owner unplugged ≥60 s, replugged, typing confirmed | fresh ROM entry needed after a helper launch |
| 11:13:36 | boot entry again (`boot-entry-receipt-2.json`) | same identity |
| 11:13:41–11:13:46 | attempt `…c` (token piped from Git Bash) | two full 512 KiB reads, both `6c0400dcd2940d6d57236280f61368c5f926f5fe77ad28f19f9f733e99bc831e` |

Script: `windows_br23_acquire_v2_port5.py` (SHA-256 `0c7278dd…cd58`) = October `windows_br23_acquire_v2.py` (`7047ea1e…3d6c`)
with only the identity pins changed: PhysicalDrive2→1 (5 places), disk PnP `6&2EC813EC&0`→`6&234B13D3&0`, USB parent
`5&9D65A2E&0&10`→`5&9D65A2E&0&5`. Helper `9b93bd58…413ea` (QE bypass). No erase/program/status-write command exists in the script.

## Result
- vs. the 2026-10-24 post-install image (`5854b448…1416`): **only the VM area differs** (`0x31000–0x32670`,
  `0x33000–0x345EC`, 11,332 bytes). Everything below `0x31000` (uboot, app, AE10 diagnostic, battery patch) is byte-identical.
  So the installed app is still `0d666131…04d5`; the later battery fix did not change firmware code.
- VM: active bank moved `0x33000`→`0x31000` (normal rotation), 384 records, used `0x1671`.
  Latest values differ from 2026-10-24 only in item 2 (lighting table) and item 3 byte 1 (profile 1→2).
- Item 4 (saved battery level) holds 355 writes since the rotation: 100→13, charge to 100, 100→10, charge to 100 (one write per 1 % step).
