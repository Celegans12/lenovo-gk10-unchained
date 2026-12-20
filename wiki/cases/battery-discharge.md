# Case: battery stays at 100% during wireless use

Status: **resolved** [device, user report 2026-12-04: after further work following 2026-10-24, the user watched the
level fall to about 10% and the keyboard die, many times]. The fix itself is **not documented anywhere on this PC**
(no notes, no Codex/Claude transcripts after 2026-10-24; two empty temp folders `gk10-interval-arithmetic-*` (2026-10-27)
and `gk10-presence-offline-*` (2026-10-28) suggest work on those dates).
**Readback 2026-12-05** [device]: no firmware code changed after 2026-10-24. The flash below the VM is byte-identical to
the 2026-10-24 image (battery patch + AE10 diagnostic). The saved battery level (VM item 4, one write per 1 % step) shows,
since the last VM bank switch, 100→13, charge to 100, 100→10, charge to 100: the gauge now falls and recovers on the
device. So whatever fixed it was not a firmware change [hypothesis: a settings or usage change, or the 2026-10-20 patch
working once the battery cycled].
Details: [`research/readback-20261205/README.md`](../../research/readback-20261205/README.md). The text below is the
investigation as it stood on 2026-10-24. Updated 2026-12-05.
Sources: `research/battery-discharge-20261024/CASE-STATUS.md`, `WIRELESS-OBSERVATIONS.md`, `discharge-gates-audit.md`,
`sensor-audit.md`, `retained-snapshot/`, `diagnostic-ae10-wide-offline/` (detail: §7 of [../history-2026-10.md](../history-2026-10.md)).

## Windows-side evidence (checked 2026-12-04)
- Windows keeps **no battery history** for Bluetooth LE devices: only the current value, as device property
  `{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2` on `BTHLE\DEV_<address>\…` (read 2026-12-04: 100). It comes from the
  keyboard's BLE Battery Service (handle 0x21 = `g_battery_level`). The Bluetooth event logs are empty or disabled.
- `Microsoft-Windows-Kernel-PnP/Device Management` event 1010 ("surprise removed") records every Bluetooth drop-out,
  ~5–8 events per drop (one per HID child). Daily drops through Oct–Nov 2026, but sleep timeouts and a flat battery look
  the same, so this can't confirm the dying. USB cable sessions (likely charging) on 2026-11-11/12/13, 11-19, 12-04.
- `Kernel-PnP/Configuration`: no Bluetooth re-pairing or reinstall after 2026-10-19; USB re-installs on 2026-11-11 and
  12-02 are new-port instances. No Windows trace dates the undocumented fix.
- Companion app history (`companion/data/live/history.json`): a single AE10/2A19 reading, 2026-10-24 01:06 UTC
  (100%, target 100, sensor 2654, direction 0, ref 339).

## Observation [device]
After the 90% fix, charging went 90 → 91 → … → 100. Then about 50 h of cable-free Bluetooth use with RGB on: keyboard
and Windows stayed at 100 (BLE 2A19 = 100 on 2026-10-23 22:42 UTC). Restarting via OFF→BT didn't change it.

## How the gauge works [static]
See [../subsystems/power-battery.md](../subsystems/power-battery.md). The level target is 100 while the 100-sample
average of the calibrated PC6 reading is ≥ 2636 (next band 90). Example calibrated value:
`floor(raw 770 × 1200 / ref 338) = 2733`. The gauge reads a cached calibrated value, not a fresh conversion.

## Hypotheses
1. Charge-direction byte `0x76D8` stuck at 1 (set by a calibrated result ≤ 999, only cleared by charger-unplug
   event 5); with direction ≠ 0 and level 100 the selector can't go down. **Not reproduced**: post-install
   reads showed direction 0 [device, 2026-10-24].
2. Stale/high cached sample, divider/calibration/wiring issue, or the battery really reads that high.
3. Note the patch removed the report clamp, so the stored level is reported unrounded.

## Diagnostic installed [device, 2026-10-24]
BLE characteristic AE10 (handle 0x5F, AE30 service) returns 384 bytes of RAM `0x7570–0x76EF`: target `0x7578`,
sample count `0x758B`, reference `0x75E0`, latest `0x76C8`, sum `0x76CC`, init `0x76D0`, low `0x76D4`,
direction `0x76D8`, latch `0x76DC`, holdoffs. First reads (cable-free): target 100, latest 2658–2669 (> 2636),
ref 338–339, direction 0. Reads are not atomic: don't combine count and sum.
The companion app (`companion/`) can read and log AE10 and 2A19.

## Next step (as of 2026-10-24, superseded)
Read AE10 after a long uninterrupted wireless period, **before** plugging in USB or restarting (USB masks the
wireless state). No further repair patch is justified until that data exists. Since 2026-12-04 the gauge code
decompiles correctly and is fully named, so it can also be re-read statically.
