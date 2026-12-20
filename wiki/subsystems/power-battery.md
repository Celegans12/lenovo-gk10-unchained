# Power, battery and connection mode

Status: [static] 2026-12-04 decompile + notes in `research/battery-discharge-20261024/` and
`research/firmware-mods-20261024/power-wireless.md`. Updated 2026-12-05. Battery cases:
[../cases/battery-stuck-at-90.md](../cases/battery-stuck-at-90.md), [../cases/battery-discharge.md](../cases/battery-discharge.md).
**Full state machines** (mode switch, channels, BLE/2.4G link, idle → sleep → power-off → wake, USB/charging
interplay, tick units): [link-and-power.md](link-and-power.md). This page keeps the gauge and charging facts.
Everything here is the original app; what the later battery fix changed is unknown.

## Battery gauge

- ADC: SDK-matching `adc_get_voltage` `0x1E12E68` (calibration trim, 1168 ± trim×3.2), `adc_scan`, `adc_isr`,
  `adc_sample`, `adc_add_sample_ch` (queue `g_adc_queue` `0x7DF4`). Battery channel 0xB = pin PC6.
- Level `g_battery_level` RAM `0x4340` (percent). Target from table `0x1E258E0` (file `0x257C0`) (663 entries → 10..100%).
  Smoothed **±1 per 36 averages** towards target (`g_bat_target_level` `0x7578`, direction `0x76D8`, latch `0x76DC`):
  down only while discharging, up only while charging. 1300 → 1235 adjustment of the full-hold count on plug-in.
  One battery event (`CST 4`) per 51 ticks, every 2 ticks during the first 500 events after a 1,000-tick hold-off;
  100 samples per average [static, details in [link-and-power.md](link-and-power.md) §7].
- Report: `bat_report_level` `0x1E19BF8` rounds to 10% steps **and writes back** (the original 90% bug),
  builds `AA 55 CC 33 0E <level> <x>`; BLE battery service: `bat_ble_notify_level` (handle 0x21),
  `bat_ble_vbat_percent`.
- Low-battery flag `0x76E8` (discharging only): set at the 101st consecutive sample ≤ 2025, cleared after 51
  consecutive samples ≥ 2158 or on cable-in. On entry all keys are released; **while set no key reports are built at
  all** and the lights are off [static, corrected 2026-12-05: was "100 / 49 samples", "keys released"].

## Charging

`chg_ldo5v_detect_cb` (SDK `ldo5v_detect`: events 4 cable in / 5 out / 3 keep) via `chg_post_event`;
`chg_full_detect_cb` (event 2) with `chg_get_full_voltage_mv` (table `0x1E25770`, 3869–4567 mV);
`g_bat_vbat_full_cached` `0x762C` caches the charge-full voltage from `chg_get_full_voltage_mv` as (mV − 100)/10:
a threshold value, not an ADC calibration value as an older note said.
The app handles 4 (charging direction on, low flag off) and 5 (direction off, USB not configured); **event 2
(charge full) is ignored** by the app [static, 2026-12-05].

## Idle and sleep

- Idle counter `g_pwr_idle_counter` `0x76E0` (ticks), lights-off threshold `0x76BC` (ticks), power-off timer
  `0x76C0` (ms) on sys timer `0x75FA`.
- `pwr_set_sleep_level` `0x1E17F0E` (vendor command 0C; tables `0x1E25F64` ticks, `0x1E25F74` ms) accepts levels 1..4;
  the lights-off and power-off times per level live in [link-and-power.md §5.1](link-and-power.md#51-levels-pwr_set_sleep_level-0x1e17f0e-vendor-command-0c-settings-0x15).
  The Lenovo UI sends 0..3, so "5 min" (0) is ignored and level 4 is unreachable
  [static, see [../protocol-spec.md](../protocol-spec.md) §9c].
- `pwr_sleep_timeout_cb` `0x1E1E26C`: stop advertising, disconnect, shut BT down, then 300 ms later run the RAM
  power-off routine `pwr_soft_poweroff_ram` `0x2001620` (passed as data alias `0x1620`). Wake = restart from a matrix-row edge
  (PB4–PB11). In USB mode the timer is restarted every tick, so the keyboard never powers off there.
  Light sleep between events uses FreeRTOS tickless hooks (`sys_lowpower_get_sleep_us`, `os_tick_resume_after_sleep`).
  Details: [link-and-power.md](link-and-power.md) §5.

## Mode switch and channels

- 3-position switch (PR1 = bit0, PB3 = bit1), debounced 151 ticks in `sys_tick_timer_isr`: `g_link_mode` `0x7576`
  (1 = 2.4G, 2 = Bluetooth, 3 = USB/wired; raw 0 ignored) [static, high since 2026-12-05: raw 1 starts the 2.4G
  reconnect].
- `link_switch_channel` `0x1E18E18` (link channel `0x76B4`): 1 = 2.4G pairing, 2–4 = new pairing BT slots 1–3,
  5 = 2.4G reconnect, 6–8 = BT reconnect, 0 = stop. UI channel `0x7577` (1–3 BT, 4 2.4G), connecting channel
  `0x7572`, blink period `0x75FC` (0x78 = 120-tick half period while pairing, 60000-tick timeout; 0x3C = 60-tick
  half period while reconnecting, 120000-tick timeout; ISR `0x1E1FE32`, corrected 2026-12-05).
- Saved UI channel = byte 0 of `g_cfg_settings` (`0x7A2A`); saved link channel = VM item `0x1C`.
