# App tick rate, measured 2026-12-05

Method: read-only. The installed AE10 diagnostic exports RAM `0x7570–0x76EF`; `sys_tick_timer_isr` adds 1 to
`g_pwr_idle_counter` (`0x76E0`) every tick until the lights-off threshold (`0x76BC` = 120000), and key presses / host
output clear it. Keyboard on Bluetooth, untouched; `ae10_tick_rate.py` read AE10 30 times, ~4.2 s apart, over one
connection (2026-12-05 11:25:10 UTC start), timestamping each read before/after with `perf_counter`.

Result (`tick-rate-20261205T*.json`): **750.00 ticks/s** (least-squares 750.0014 over 123.1 s, 30 samples, max residual
16 ticks ≈ read time). Cross-check from the 2026-10-24 AE10 observations (timestamps taken before each connection):
53,256 ticks in 71.08 s = 749.2 ticks/s.

So the app's TIMER3 tick is 750 Hz (1.333 ms) as the static setup predicts, and it keeps running at full rate while the
keyboard idles on Bluetooth (at least below the lights-off threshold). The ISR posts the scan event (CST subtype 2) on
every tick (`0x1E1E4AC` ISR, no early return), so the scan pass rate is at most 750/s; passes are lost only if the event
pool is full. The pass rate itself is not measured (no free-running per-pass counter in the AE10 range).

## Scan-pass rate (knob hold), 2026-12-05 11:32 UTC

Read-only: knob in media mode (`g_knob_media_mode` = 1 throughout), owner held the knob twice (~0.9 s and ~0.5 s;
releases sent Mute and unmute) while `ae10_knob_passes.py` read AE10 back-to-back (~0.21 s per read) for 20 s.
`g_knob_hold_counter` (`0x7614`, +1 per scan pass while held): 66→696 in 0.84 s (749.7/s), 84→399 in 0.42 s (748.9/s);
pooled fit **749.6 passes/s** = one pass per tick, none dropped (light load: Bluetooth, no typing). So 2001 passes
(knob/Fn long-press) = 2.67 s. (The script's first summary field, 36.8/s, averaged across both holds and was wrong; the
script now fits per hold. Raw series in `knob-passes-20261205T113241Z.json`.)
