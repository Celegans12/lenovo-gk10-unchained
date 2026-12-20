# Case: battery always shows 90%

Status: **fixed for the display/report path** [device: 91% right after the flash on 2026-10-20]. The follow-up problem (level stayed at 100 on long wireless
use) was later fixed too: the user reports the level now falls to ~10% before the keyboard dies [device, user report
2026-12-04]. See [battery-discharge.md](battery-discharge.md).
Sources: `research/battery-debug-20261020/ROOT-CAUSE.md`, `FLASH-READINESS.md`, `validate_battery_path.py`,
`firmware/battery-fix-*`.

## Symptom
Keyboard display and the wired status reply (`AA 55 CC 33 0E 5A 03`, 0x5A = 90) always showed 90%, until it
shut off when used wirelessly.

## Root cause
`bat_report_level` (`0x1E19BF8`, file `0x19AD8`) rounds `g_battery_level` (RAM `0x4340`) **up** to the next 10% step
(1–10 → 10, 51–60 → 60, …) except 81–99 → 90 (only exactly 100 → 100) **and writes the rounded value back**
(confirmed by emulation 2026-12-05: 91→90, 55→60, 81→90, 1→10, see [../emulation.md](../emulation.md)) into the level. The periodic gauge
moves the stored level by ±1 towards the table target (+1 at file `0x1D524`, −1 at `0x1E102`) and then calls
the report. 90 → 91 → rounded back to 90, and 90 → 89 → rounded back to 90: 90 is a trap.

## Fix
Installed 2026-10-20 18:10 UTC: the **32-byte program-only** variant (`firmware/battery-fix-32byte-program-only-20261020/`):
the write-back store at app `0x19B3A` becomes a load, by clearing 10 bits in 6 bytes of raw `0x1CC40..0x1CC5F` with one
Page Program (no erase), CRCs `68C1`/`F2A7` preserved. Side effect: the report is no longer clamped/rounded.
The other folders (`+10` candidate, bidirectional nop, 48-byte variant) were never flashed. Full write record:
[../device-and-access.md](../device-and-access.md#modification-history).

## Related
The broader question of whether the gauge itself is accurate (discharge behaviour, sensor units) is a separate
case: [battery-discharge.md](battery-discharge.md).
