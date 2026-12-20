# Open questions

Updated 2026-12-05. Each item: what's unknown, and what would settle it. Close items by moving the answer to
the owning page and noting it in [log.md](log.md).

## From the October sessions (item 1 resolved: see the end)

2. Real battery-pack voltage mapping (divider, reference) — unknown; ADC units ≠ volts.
3. Display receiver on PC7 (24-bit word) — identity and accepted values unknown; unrounded values
   (patch removed clamp) not tested on the display.
4. **PC-and-cable recovery from a hung/damaged app** — none demonstrated; also no qualified hard reset
   (OFF-switch battery isolation unproven; J1/J2 battery lead unidentified).
   *2026-12-05 [static]:* boot chain traced end to end, matrix in [boot-and-recovery.md](boot-and-recovery.md) §5.
   PC + cable covers (a) any fault that leaves interrupts running after USB init (`FF EE DD CC` runs in the USB IRQ)
   and (b) a corrupt root/uboot bank (ROM falls back to USB on its own; untested). It cannot cover a crash or hang
   before USB init (exceptions reset-loop via `p33_soft_reset`), a hang inside an IRQ/critical section, a broken USB
   path, or an invalid app header (→ ROM UART wait). No ROM/uboot input reads keys, knob, switch or reset cause.
   Still open: does the watchdog reset (or only interrupt) here; does OFF cut battery power; would a JieLi USB_KEY
   dongle on the USB-C port catch the reset loop. Settle: the owner acquiring a USB_KEY dongle (then one supervised
   test on the unmodified firmware), or identifying the battery lead.
5. NOR repeat-program / interrupted-program behaviour of CD7013 (TH25D-40UB mapping conditional; RDID
   mismatch with PDF).
6. Why `FC0C` reset always returns WinError 121 (benign so far).
7. Exact silicon (AC6351B vs D vs OEM variant) and whether flash is in-package.
8. Fn bank 2 runtime behaviour; 3rd stored bank selection; `0C` value range mismatch (1..4 vs 0..3).
   *2026-12-05:* `0C` explained statically (UI "5 min" = 0 is ignored, 15/30 min correct, level 4 unreachable from the
   Lenovo UI), see [protocol-spec.md](protocol-spec.md) §9c; bank 3 is addressable by `04`/`05` with selector 3.
9. Physical order of the 8 RGB slots; safe bounded `F0` handler; why `07` produced no visible change.
   *2026-12-05:* effects 6/8 put zone 1 (left edge) on slot 7 and zone 8 (numpad) on slot 0, so slot 0 is probably the
   numpad end [static code, physical order still unverified].
   *2026-12-05:* `07` **works** [device]: over Bluetooth it switched the backlight to static blue, then red, then back to
   the wave ([protocol-spec.md](protocol-spec.md) §9d). Still open: physical slot order and a bounded `F0` handler.
10. ~~BLE configuration channel (AE10 is read-only diagnostic).~~ **Answered by 14** (2026-12-05 [static]): `AA 55 CC 33`
    commands written to AE41 (handle `0x004C`) are taken by `ble_acl_rx_vendor_intercept` over Bluetooth too.
11. Dongle 8FFF firmware (v0.6) never read; dongle protocol beyond `0E` status.
12. Effect of the patch's removed reporting clamp on an exceptional restored value (e.g. 255).

## Added 2026-12-04 (from the decompile)

13. Do the anti-clone checks (`_mkey_check`, `otp_api_verify`) run at every boot, and which
    bytes do they cover? Matters before any larger patch. Settle: read both functions and their callers fully.
    **Answered statically 2026-12-05**: they cover no code bytes; see [patching-guide.md](patching-guide.md#2-anti-clone-checks).
14. Does `ble_acl_rx_vendor_intercept` already accept `AA 55 CC 33` configuration commands over Bluetooth?
    If yes, "configuration over Bluetooth" needs no new firmware. Settle: trace from the intercept to
    `proto_cmd_ingest`; then (with approval) a read-only `0E` over BLE.
    **Answered statically 2026-12-05:** yes. The intercept runs in the LE controller's receive path and takes any ATT PDU
    to handle `0x004C` (AE41) on LE link `0x0050`, staging it exactly like USB and calling `proto_cmd_ingest`; it serves
    2.4G (proven by the 2026-10-19 dongle remap) and Bluetooth. A read-only check over Bluetooth is impossible: `0E` has no
    reply in Bluetooth mode (which is why the October AE41 probe was silent). **Confirmed on the device 2026-12-05**:
    Caps→Esc remap over Bluetooth and its restore both took effect (owner-checked). Details: [protocol-spec.md](protocol-spec.md) §2.3, §9a.
15. What do the `FE DC BA 98 24` vendor-HID header and the LE radio test mode (`btctl_le_test_cmd`) do in detail?
    Both are reachable from `hid_vendor_rx_data`. Don't send them to the device without a reviewed plan.
    **Answered statically 2026-12-05:** USB only. `FE DC BA 98 24 <n>`, n = 0..39: tear down the Bluetooth link layer and
    transmit a continuous unmodulated carrier on channel n (retune by resending); n = `99`: immediate reset; other n ignored.
    No other test mode is reachable. Open detail: whether n is the RF channel (2402 + 2n MHz) or the LL channel index.
    Details: [protocol-spec.md](protocol-spec.md) §3.3, §9b.
16. 2.4G mode: which channel number selects the dongle access-address scheme (`0x3968`), and how does it relate to
    `g_link_active_channel` (4 = 2.4G)?
    **Answered statically 2026-12-05:** link channels 1 (2.4G pair) and 5 (2.4G reconnect) set it; UI channel 4 maps
    to link channel 1/5. Advertising access address `0xD6260000`. Details: [subsystems/link-and-power.md](subsystems/link-and-power.md) §2.2, §4.2.
17. Fixed BLE pairing passkey 123456 (`ble_sm_default_passkey`) and legacy-only pairing: when is a passkey asked?
    **Answered statically 2026-12-05:** never in practice. SM config `30 05 07 10` = NoInputNoOutput, bonding+MITM,
    so pairing is always legacy Just Works (auto-confirmed). Details: [subsystems/link-and-power.md](subsystems/link-and-power.md) §4.5.
18. Mode 14 lighting (set by command 0B) is outside the effect table: static palette or a bug?
    **Partly answered 2026-12-05 [static]:** intended custom-palette mode, also reachable with Fn+Home, with a
    palette-edit sub-mode ([data-tables.md](data-tables.md) §1, §5). **Answered 2026-12-05 [static]:** it doesn't;
    no code copies the palette into the frame, mode 14 freezes the last frame. A 2-byte branch patch plus a 24-byte copy
    blob would render it ([subsystems/lighting-display.md](subsystems/lighting-display.md) "How to add a custom effect").
19. ~~Unnamed functions~~ resolved 2026-12-05: the last two are `ble_agc_normal_set` and `__set_conn_dead_times`
    [static] (SDK bitcode match, [decompile.md](decompile.md)). Still open: several decompiles
    truncated (list in [decompile.md](decompile.md#naming)).
20. ~~Real keyboard scan-pass rate.~~ **Resolved 2026-12-05** [device, read-only]: tick 750.00 Hz and 749.6 scan passes/s
    (one per tick, none dropped under light load), so 2001 passes = 2.67 s. Details: [subsystems/keyboard.md](subsystems/keyboard.md)
    "Pass rate", [link-and-power.md §0](subsystems/link-and-power.md#0-units-and-clocks). Unexplained: the owner's ~10 s and
    Lenovo's 5 s knob-hold times.

## Resolved

1. ~~Why the gauge stays at 100 over ~50 h wireless~~ **Resolved by later, undocumented work** (user report 2026-12-04:
   it now falls to ~10% and dies). Remaining question: what was changed? A readback diff would answer it. Original text: stale/high PC6 cache, divider/wiring/calibration,
   intermittent direction latch, or real? Needs AE10 reads after long uninterrupted wireless use.
