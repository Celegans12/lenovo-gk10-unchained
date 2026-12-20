# Dead ends and superseded hypotheses

Updated 2026-12-05. From the October notes (digest) plus later corrections.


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
| "Patch fixes battery" (2026-10-20 patch alone) | Partial: charging only shown | 2026-10-24 discharge failure; later fixed by undocumented work (user, 2026-12-04) |
| Stuck charge-direction=1 as discharge cause | Not reproduced in post-install reads | Open |
| 18 independent RGB zones | Wrong | 8 logical slots |
| Early-plug USB retained snapshots to see wireless state | Abandoned (USB masks state in ≤202 IRQ passes) | AE10 BLE export |
| Knob long-press as boot/recovery gesture | No | Office/Gaming toggle |
| "`sys_cpu_reset*` are misnamed panic handlers" (2026-12-04 naming pass) | Settled 2026-12-05: `0x200010A` really sets the PMU soft-reset bit; the firmware's panic action is a reset. The target is the SDK's `p33_soft_reset` (byte-exact); the stubs at `0x1E24064`/`0x1E24068`/`0x1E2446C`/`0x1E244EC`/`0x1E244F0`/`0x1E24592` jump to it | [subsystems/system-runtime.md](subsystems/system-runtime.md) |
| Ghidra JieLi module as shipped | many wrong decodes | patched module, see [jieli-isa.md](jieli-isa.md) |
| Battery-only Ghidra project at base 0 (2026-10-20) | wrong base, 110 functions | `research/full-decompile-20261204/` |
