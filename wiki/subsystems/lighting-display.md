# Lighting and status display

Status: [static] 2026-12-04 decompile, re-read instruction by instruction on 2026-12-05
(`research/full-decompile-20261204/output/instructions.tsv`, ISR `sys_tick_timer_isr` `0x1E1E4AC`–`0x1E20160`);
older notes `research/firmware-mods-20261024/lighting.md`, `display.md`; moving-light streaming test
[device, 2026-10, `research/lighting-probe-20261020/RESULT.md`]. Updated 2026-12-05.
All addresses are runtime addresses. RAM base register in the ISR: `r8 = 0x7560`.

## RGB

- **8 logical RGB slots**, frame buffer `g_rgb_frame` RAM `0x7964` (24 bytes, stored R,G,B per slot; sent G,R,B).
  The palette `g_rgb_palette` `0x794C` (24 B) sits directly before it and the USB descriptor callback table
  `0x797C` directly after it.
- LED driver: `rgb_send_pixel_brightness_scaled` (RAM code `0x2000A9E`), bit-bangs PB1 (`JL_PORTB_OUT` `0x1E5040`
  bit 1). Details in [LED output path](#led-output-path).
- Settings: `g_rgb_effect_mode` `0x757A`, colour index `0x757B`, brightness `0x757C`, speed `0x757D`,
  direction `0x757E` (vendor command 07 writes them in the order mode, brightness, speed, direction, colour).
- Effects run in `sys_tick_timer_isr` (`0x1E1E4AC`, IRQ 7 / TIMER3): `if (mode > 13) skip` at `0x1E1E812`, then
  `tbh` at `0x1E1E82C` on the 14-halfword table `0x1E1E82E`. Mode 14 (command 0B, Fn+Home) has **no renderer**
  (see [mode 14](#mode-14-custom-palette-mode-static-2026-12-05)). Tables, palettes and the key→zone map:
  [../data-tables.md](../data-tables.md) §5.
- Colour index (everywhere except effect 7): 0 red, 1 green, 2 blue, 3 yellow (R+G), 4 magenta (R+B), 5 cyan (G+B),
  6 white, 7 "multicolour" (each effect decides what 7 means, see the table below).
- Modes 6 and 8 react to key presses via `g_rgb_keypress_queue` `0x52A4` (8 keycodes) and the key→zone table
  `0x1E26867` (zone 1 = left edge … 8 = numpad, 9 = Ro, 0 = none). The lit slot is **index `8 − zone`** (0-based),
  so zone 1 → slot 7 and zone 8 → slot 0: if the LEDs follow the zones, slot 0 is the numpad end and slot 7 the left
  edge [static code, physical order hypothesis].
- Host frames: `proto_cmd_ingest` (`0x1E14078`) handles **F0** and **F6**, see [host override](#host-override-f0f6).

### Timing base [static, medium]

- Tick rate: nominal **750 Hz, 1.333 ms per tick**, from the TIMER3 setup (`CON = 0x11`, ÷4 prescaler), not measured;
  derivation and caveats in [link-and-power.md §0](link-and-power.md#0-units-and-clocks) (single home). All ms below
  assume 750 Hz. The October note's 3 kHz ignored the ÷4 (at 3 kHz the 500-tick low-battery blink would be 0.17 s).
- Per ISR tick, in this order: PC7 display state machine → mode-switch debounce → startup hold-off (first 500 ticks:
  nothing below runs) → status bits 16/18 + LED output → USB idle pinning → effect step → link/charge/lock status
  bits → F0 hold countdown → events, battery timers, idle counter.
- **Output cadence**: `g_rgb_output_phase` `0x75B9` counts 0→1→2; at 2 it is reset and the frame is sent. So the
  LEDs get a frame **every 2 ticks (2.67 ms, 375 Hz)** while lights are on.
- **Effect step**: an effect may only step on a tick where `g_rgb_host_frame_hold == 0`, `g_rgb_lights_off == 0` and
  `g_rgb_output_phase == 0` (i.e. right after a send, every 2nd tick). Then `g_rgb_speed_tick` `0x75BF` must exceed
  `g_rgb_speed_divider` `0x75BE` = {4,3,2,1,0} for speed {0,1,2,3,4}. One step therefore every
  **2 × (5 − speed) ticks**: speed 0 = 10 ticks (13.3 ms), 1 = 8 (10.7 ms), 2 = 6 (8.0 ms, factory default),
  3 = 4 (5.3 ms), 4 = 2 (2.7 ms). Speed values > 4 keep the previous divider.

### Effect modes 0–14 [static, ISR `0x1E1E84A`–`0x1E1FD66`]

Descriptive names are ours, not Lenovo's. "Step" = one effect step as defined above; all effects write only
`g_rgb_frame`; brightness is applied later by the output path. `dir` = `g_rgb_direction` (0 normal, any nonzero =
reversed). Hue wheel = `rgb_hue_wheel_to_rgb` (`0x1E1E300`): position 0..764 → R falls/G rises (0–255),
G falls/B rises (256–510), B falls/R rises (511–764). Triangle = `rgb_triangle_wave_level` (`0x1E1E352`): position
mod 511 → 0..255..0.

| Mode | Entry | Name | Uses | Step / cycle (speed 2) |
|---|---|---|---|---|
| 0 | `0x1E1E84A` | Wave | colour, dir, speed | hue +3/step: rainbow 255 steps (2.0 s), single colour 170 steps |
| 1 | `0x1E1E9A4` | Spectrum (all slots one colour) | speed | hue +1/step, 765 steps (6.1 s) |
| 2 | `0x1E1E9D6` | Mirror wave (centre ↔ edges) | colour, dir, speed | hue +2/step, 383 / 256 steps |
| 3 | `0x1E1EA36` | Static | colour (7 = fixed rainbow) | refills every step; Fn speed keys disabled |
| 4 | `0x1E1EA62` | Breathing | colour (7 = next colour each breath), speed | ±1/step, 510 steps per breath (4.1 s) |
| 5 | `0x1E1EAAE` | Starlight | colour (7 = colours in turn), speed | fade −1/step; new star try every 21 steps |
| 6 | `0x1E1EB3C` | Ripple | colour (7 = next colour per key), speed, keys | fade −3/step; fronts move 1 slot / 6 steps |
| 7 | `0x1E1EC88` | Gradient wave | colour (own pairs), dir, speed | phase +2/step, 256 steps |
| 8 | `0x1E1EE56` | Reactive key | colour (7 = next colour per key), speed, keys | fade −1/step (255 steps) |
| 9 | `0x1E1EF88` | Bouncing sweep | colour (7 = hue fade), dir, speed | new column / 11 steps, pause 220 steps |
| 10 | `0x1E1F1C6` | Growing bar wave | colour, dir, speed | wave as mode 0; bar ±1 slot / 11 steps |
| 11 | `0x1E1F23C` | Mirror sweep | colour (7 = hue fade), dir, speed | as 9, on slot pairs |
| 12 | `0x1E1F41C` | Stacking | colour (7 = next colour per cycle), dir, speed | new frame / 21 steps, 37 frames (6.2 s) |
| 13 | `0x1E1F466` | Pattern | colour (7 = next colour per cycle), dir, speed | new frame / 41 steps, 11 frames (3.6 s) |
| 14 | — | Custom palette (not rendered) | — | frame frozen, see below |

Brightness (0–4) applies to every mode at output. Fn direction keys (`-`/`=`) are ignored in modes 1, 4, 5 **and 9**
(mask `0x232` at `0x1E1A720`), although effect 9 does use direction: in mode 9 it can only be set with command 07.

Algorithms (pseudo-code; `slot(i) = dir ? 7−i : i`; `set(s, r,g,b)` writes frame slot s):

- **0 Wave.** `base = hue`. Colour 7: `for i in 0..7: set(slot(i), wheel(base + 95·i))`; `hue = (base+3) mod 765`.
  Colour 0–6: `L = tri(base + 95·i)` put into the colour's channels; `hue = (base+3) mod 511`.
  State: `g_rgb_hue_pos` `0x7600` (u16), scratch `0x7628`, `0x75C3`, `0x75C4`.
- **1 Spectrum.** `c = wheel(hue); hue += 1; fill all 8 slots with c.` State `0x7600`.
- **2 Mirror wave.** For `i in 0..3`: colour 7 `c = wheel(base + 95·i)`, else `c = colour × tri(base + 63·i)`
  (`rgb_apply_color_index_level` `0x1E1E37A`). dir 0 writes slots `3−i` and `4+i` (centre gets the base phase),
  dir ≠ 0 writes `i` and `7−i` (edges get it). `hue = base + 2` (mod 765 / 511).
- **3 Static.** Colour 0–6: fill all slots with the full colour (`rgb_fill_all_slots` `0x1E1E3DA`). Colour 7:
  `set(i, wheel(95·i))` (hue reset to 0 each step, so it never moves). Colour > 7: frame untouched.
- **4 Breathing.** `level` `0x757F` rises 0→255 then falls (flag `0x76C4`); at the bottom with colour 7,
  `g_rgb_cycle_color` `0x7580` = (c+1) mod 7. Fill all slots with `level` in the colour.
- **5 Starlight.** Every step every frame byte `−1` (floor 0). Every 21 steps (`0x75C5`): pseudo-random slot
  `s = (A[idx] · B[led]) & 7` from tables `0x1E2639C` / `0x1E26400` (101 entries each, indices `0x75C3`/`0x75C4`);
  if `s` equals the previous pick, skip; if slot `s` is fully dark, set it to the full colour (colour 7: colour
  `g_rgb_hue_pos` 0..6, advanced per star).
- **6 Ripple.** Every step every frame byte `−3`. For each queued key: take a free ripple `r` (both fronts 0),
  `posA[r] = posB[r] = 9 − zone(key)`, colour = index (7: `0x7586` cycles 0..6, starting at 0 after a reset);
  keys with no free ripple are dropped; the queue entry is cleared. Every 6 steps (`0x7628`): for each ripple, if
  `posA`: paint slot `posA−1`, `posA−−` (runs to slot 0); if `posB`: paint slot `posB−1`, `posB++`, stop after 8.
  State: fronts `0x52AC[8]`, `0x52B4[8]`, colours `0x52BC[8]`.
- **7 Gradient wave.** `v = tri(base + 63·i)`; `set(slot(i), pair(colour, v))` with pairs
  0 (255,v,0) red↔yellow, 1 (v,255,0) green↔yellow, 2 (v,0,255) blue↔magenta, 3 (0,255,v) green↔cyan,
  4 (0,v,255) blue↔cyan, 5 (255,v,v) red↔white, 6 (v,255,v) green↔white, 7 (v,v,255) blue↔white;
  colour > 7 reuses the last work colour. `hue = (base+2) mod 511`.
- **8 Reactive key.** Every step every frame byte `−1`. For each queued key: slot `8 − zone`, set to full colour
  (colour 7: `0x7580` advanced per key); zone 9 (Ro) is skipped.
- **9 Bouncing sweep.** Per slot level `fade[s]` (`g_rgb_slot_fade` `0x52C4`, u16[8]): if nonzero, colour 0–6:
  `fade += 2`, brightness `tri(fade)`, 0 at 512 (a 256-step pulse); colour 7: `wheel(fade)` via
  `rgb_hue_wheel_to_rgb_clamped` (`0x1E1E456`), `fade += 2` until the wheel wraps. Every 11 steps (`0x7582`):
  in phase 0 seed `fade[col] = 2` (`col` `0x7583` = 0..8, mirrored by dir and by `g_rgb_wave_reverse` `0x7724`);
  after the sweep: flip `0x7724` (next sweep goes the other way), phase 1 (`0x7584`) for 20 × 11 steps (`0x7585`).
- **10 Growing bar wave.** Mode 0's wave, then blank `8 − n` slots from one end (dir picks the end), `n` = `0x7582`,
  which counts 0→8 then 8→0, one change per 11 steps (`0x7584`, direction flag `0x7585`).
- **11 Mirror sweep.** Mode 9 on pairs: dir 0 renders `fade[4..1]` into pairs (3,4),(2,5),(1,6),(0,7) (centre
  first, outward); dir ≠ 0 renders `fade[0..3]` into (0,7),(1,6),(2,5),(3,4) (edges first, inward). Seeds and
  pause as mode 9 (no bounce).
- **12 Stacking.** Every 21 steps: clear the frame, `mask = T[idx++]` (`0x1E26158`, or `0x1E2617D` if dir ≠ 0;
  37 masks, e.g. `01 02 04 … 80 81 82 … FF 00`: a dot runs to the end and stays, the next one stacks behind it);
  light slot `n` when bit `n` is set. After 37 masks, colour 7 advances `0x7580`. Index `0x7581`.
- **13 Pattern.** Every 41 steps: clear, `mask = T[idx++]` (`0x1E25EA9` centre-out `18 24 42 81 99 A5 C3 DB E7 FF 00`
  or `0x1E25EB4` edges-in `81 42 24 18 99 5A 3C BD 7E FF 00`), light pair `(i, 7−i)` when bit `i` is set
  (the masks are symmetric, so this equals "bit n lights slot n").

#### Mode 14: custom-palette mode [static, 2026-12-05]

- Set by command 0B (reloads the palette from USERIF, stores mode 14 in the profile, saves item 3) or by Fn+Home
  (mode = 14 and `g_rgb_palette_edit` `0x76FC` = 0, posts FLA 8 = reload palette; **not** stored in the profile).
  Fn+Home in mode 14 toggles palette-edit: Fn+Right/Left move `g_rgb_palette_edit_slot` `0x75AE` (0..7, wraps),
  Fn+Up/Down call `rgb_palette_slot_cycle_color` (`0x1E19A48`) on that slot; leaving edit posts FLA 9 =
  `rgb_save_profile_palette` (rewrites the USERIF `0xC000` page).
- **Nothing copies the palette into the frame.** The only readers of `0x794C` are the palette load/save/cycle
  functions and F6 (`0x1E140A2`, `0x1E1818E`, `0x1E19A58`, `0x1E19B02`, `0x1E1CF28`); the only writers of
  `0x7964` are the ISR effects, F0 (`0x1E140CC`) and `rgb_effect_reset` (`0x1E181EA`). Neither path calls
  `rgb_effect_reset`, so mode 14 **freezes the last effect frame** (still brightness-scaled and refreshed every
  2 ticks); after an F0 hold expires the reset blanks it and it stays dark. Palette edits are invisible on the LEDs.
  Either the Lenovo app renders the palette itself with F0 frames, or the feature is unfinished. A 2-instruction
  patch makes it work: see [how to add a custom effect](#how-to-add-a-custom-effect).

#### Effect state reset

`rgb_effect_reset` (`0x1E181A6`) zeroes `0x7600`, the keypress queue and ripple arrays `0x52A4–0x52C3`,
`fade[0..3]` only (`0x52C4–0x52CB`), the frame, `0x76C4`, `0x757F–0x7585`; sets `0x7586 = 6` in mode 6. It does
**not** clear `fade[4..7]`, `0x75C3–0x75C5`, `0x7628`, `0x7724`. Called on every mode/parameter change (keys, knob,
07, 06), at boot, by factory reset and when the F0 hold ends.

### Settings, profiles and persistence [static]

- Live values `0x757A–0x757E`; per-profile tables in `g_cfg_lighting_table` `0x8610` (syscfg item 2, 500 B):
  colour `+0x04`, brightness `+0x40`, speed `+0x7C`, direction `+0xB8`, each `[3 profiles][20 modes]`
  (index `20·(p−1) + mode`, so mode 14 has its own entries). The effect mode is per profile in the settings block
  (item 3, `0x7A2C/0x7A2D/0x7A2E` via pointer table `0x1E25B78`). Lights-off is saved at `0x7A38` (settings +14).
- Changing the mode loads colour/brightness/speed/direction **of that mode** from the table (Fn+Enter / knob press
  `0x1E1A6B0`), so every effect remembers its own settings per profile.
- When saved (all by events handled in the app task, `kb_app_event_handler` FLA branch):
  | Trigger | Writes |
  |---|---|
  | Fn+Up/Down, Fn+Right/Left, Fn+`-`/`=`, Fn+`\`, knob brightness | live value → table, `rgb_effect_reset`, FLA 5 = item 2 (500 B) + item 3 (32 B) |
  | Fn+Enter, knob press (mode) | mode → settings, FLA 7 = item 3 |
  | Fn+Backspace (lights on/off) | `0x7589` and `0x7A38` toggled, FLA 7 |
  | command 07 | all five + items 3 and 2 at once |
  | command 06 (profile) | loads palette + all settings of that profile, saves profile number in settings +1 |
  | leaving palette edit, command 0A | USERIF palette page rewrite |
  Each key-driven write also sets the PC7 hold-off (`0x7579` = 100, knob 50). Every key press = one VM write.
- **Boot always uses profile 1** (`g_rgb_profile = 1` at `0x1E185A2` in `app_keyboard_init`); the profile saved by
  command 06 in settings +1 is never read back [static]. Factory defaults: colour 7, brightness 4, speed 2,
  direction 0, mode 0 (`0x1E17F42`).
- Profile values outside 1..3 fall back to profile 1 in every load function.

### LED output path

1. **Gate** (ISR `0x1E1E68A`–`0x1E1E93A`): output only when not idle, `g_bat_low_flag` `0x76E8` clear,
   `g_bat_charge_indicator` ≠ 2, lights on and brightness ≠ 0. See [lights off, idle, low battery](#lights-off-idle-low-battery).
2. **Send** every 2nd tick: `for s in 0..7: rgb_send_pixel_brightness_scaled(G=frame[3s+1], R=frame[3s], B=frame[3s+2])`
   (call site `0x1E1E930`): **8 pixels × 24 bits = 192 bits**, slot 0 first, G-R-B, MSB first per byte.
3. **Brightness** inside the send routine (`0x2000BC8`, `tbb` on `0x757C`): 0 → all zero, 1 → `>>3`, 2 → `>>2`,
   3 → `>>1`, 4 → unscaled; skipped while `g_rgb_limit_flash_count` `0x75AD` ≠ 0. Five coarse levels; 1 gives
   at most 31/255.
4. **Bit-bang** on PB1 (configured as output, low, at init via `gpio2reg(0x11)`): per bit `or [0x1E5040], #2`
   ×4 (high), then for a 1 bit another 4 `or` (high longer), then `and #~2` ×8 (low); after the 24 bits 30 more
   `and` (≈ trailing low). So 0 = short high, 1 = long high, constant-ish period: a WS2812/SK6812-style
   one-wire protocol [static code; LED part not identified]. Exact ns depend on CPU and bus clock (not measured).
   The routine runs from RAM (`0x2000A9E`) for stable timing; interrupts of higher priority can still stretch bits.
   The latch/reset low comes from the ≥ 2.6 ms gap between frames.
5. **How many LEDs**: exactly 8 one-wire pixels are clocked out. On a WS2812-style chain only the first 8 driver
   ICs receive data, so either the board has 8 driver positions (each may feed a group or light guide), or anything
   after the 8th stays dark. The October streaming test saw a streak move "across the key lights", consistent with
   8 zones, not per-key RGB [hypothesis: zone wiring; the 18 positions of that test were an overrun artefact].
6. **Limit flash**: when Fn brightness or speed reaches 4 or 0, `0x75AD` = 6 and the key queue/ripple state is
   cleared; then every 251 ticks the ISR sends all 8 slots as `00`/`FF` alternately, unscaled (3 white blinks,
   ≈ 2 s), and normal output resumes.

### Host override (F0/F6)

- **F0** (`proto_cmd_ingest` `0x1E14078`, immediate): copies 54 bytes to `0x7964` (overrun, below),
  `g_rgb_host_frame_hold` `0x7620` = 1000, idle counter = 0. While the hold is nonzero the effect step is skipped
  but the frame is still sent every 2 ticks with brightness applied, and still blocked by lights-off/idle/low battery.
  The hold is decremented once per tick in the ISR tail (`0x1E1FF58`), not during the startup hold-off; at 0
  `rgb_effect_reset` blanks the frame and the effect restarts from its initial state. 1000 ticks ≈ **1.33 s**:
  a host must send at least one frame per ~1.3 s (the October 9 fps test was well inside).
- **F6** copies 54 bytes to the palette `0x794C`; since nothing renders the palette, F6 has no visible effect on its
  own; `0A` persists it.

### Known firmware bugs [static]

- **F0/F6 overrun.** F0 copies **54 bytes** into the 24-byte frame; bytes 24..53 overwrite the six USB
  configuration-descriptor callback pointers at `0x797C` and adjacent state (F6: palette, then frame, then 6 bytes of
  `0x797C`). No crash observed, but don't run the old 54-byte streaming scripts again; a bounded 24-byte handler is
  the fix ([../patching-guide.md](../patching-guide.md) §5).
- **Sweep seeds one slot too many** (effects 9 and 11): the column counter runs 0..8, so each sweep writes `2` to
  `fade[8]` = `0x52D4` (first bytes of `g_hid_ble_rpt1_last`, the last BLE keyboard report) or `fade[−1]` = `0x52C2`
  (`g_rgb_ripple_color[6..7]`) (`0x1E1F19A`, `0x1E1F91E`). In Bluetooth mode this can make the report-change check
  send one extra keyboard report per sweep; otherwise harmless.
- **Zone 0 keys in effects 6/8**: a keycode whose zone is 0 (NonUS `#` 0x32, Intl4/5 0x8A/0x8B, LANG1/2 0x90/0x91)
  would light slot 8 = `0x797C–0x797E` (USB callback pointer). These codes have no bitmap position from the matrix,
  so it is reachable only if the bitmap→keycode table `0x1E264EC` entry for them can be set (e.g. by a keymap remap)
  [hypothesis on reachability].
- **Low battery stops RGB entirely** (by design?): with `g_bat_charge_indicator == 2` (< 21 %, discharging) the
  frame is never sent.

### Lights off, idle, low battery

There is no gradual dimming in the firmware: the frame is simply no longer sent, and status bits 16/18 change
(ISR `0x1E1E68A`). Because a one-wire LED keeps its last colour, "off" must come from the PC7 receiver acting on
bit 16 (most likely switching the LED supply) [hypothesis]; otherwise lights-off would freeze the last frame.

| Condition | Bit 16 | Bit 18 | Frame sent |
|---|---|---|---|
| first 500 ticks after boot (`0x761E`) | cleared at tick 300 | — | no (ISR exits early) |
| idle (`g_pwr_idle_counter` `0x76E0` ≥ threshold `0x76BC`) or `g_bat_low_flag` | 1 | 0 | no |
| charge indicator 2 (< 21 %, not charging) | 1 | 1 | no |
| lights off (`0x7589` = 1) or brightness 0 | 1 | 1 | no |
| limit flash running | 0 | 1 | flash frames |
| normal | 0 | 1 | every 2 ticks |

- Idle threshold per sleep level (lights-off ticks and times): [link-and-power.md §5.1](link-and-power.md#51-levels-pwr_set_sleep_level-0x1e17f0e-vendor-command-0c-settings-0x15)
  (single home; raw table in [../data-tables.md](../data-tables.md) §4).
- Any key, F0/F6 or channel event sets the idle counter to 0; the next tick sends again and clears bit 16.
- **Wired**: in USB mode, configured and not suspended, the ISR pins the idle counter at threshold − 10000 every
  tick (`0x1E1E6FA`), so lights never time out on the cable.
- Brightness 0 sends nothing; the LEDs keep the black frame left by the limit flash that preceded it.

## Status display (PC7)

- The controller repeatedly sends a **24-bit numeric/status word** on PC7 (GPIO 39, output, idle high).
  It is a number + flags, not pixels: text/graphics have no known command path. Receiver identity unknown
  ([../open-questions.md](../open-questions.md) 3).

### Frame format

`wire = g_battery_level (0x4340, u8) | g_disp_status_word (0x7718) | 0x20000`, latched into `g_disp_shift_word`
`0x7728` at frame start (`0x1E1E4F8`), sent **MSB first (bit 23 first)**.

| Bit | Meaning (sender side) | Set by |
|---|---|---|
| 0–7 | battery % as a binary number (no clamp) | `g_battery_level` read fresh each frame |
| 8 | low-battery blink: toggles every 501 ticks (0.67 s) while charge indicator = 2 | ISR `0x1E1FEBA` (`0x75BC`, counter `0x7626`) |
| 9 | 2.4G link: steady when connected in 2.4G mode, blinks while 2.4G pairs/reconnects | ISR `0x1E1FE80` / `0x1E1FE14` |
| 10 | BT channel 1 (and BT3, which shares it): steady when connected, blinks while connecting | `0x1E1FDF2` / `0x1E1FDA0` |
| 11 | BT channel 2: steady / blink | `0x1E1FE96` / `0x1E1FDFE` |
| 12 | charging (indicator = 1); cleared at "full" and in low state | `0x1E1FEEC` |
| 13 | host LED report bit 0 (Num Lock) | `g_disp_host_led_bits` `0x75BD` |
| 14 | host LED report bit 1 (Caps Lock) | same |
| 15 | Windows-key lock, only in Windows OS mode (`0x7588` = 0 and `0x7587` ≠ 0) | `0x1E1FF3C` |
| 16 | RGB LEDs not driven (lights off / idle / low battery) [meaning: hypothesis] | `0x1E1E68A` table above |
| 17 | always 1 | frame start |
| 18 | "awake": cleared only when idle or `g_bat_low_flag` [meaning: hypothesis] | `0x1E1E68A` |
| 19–23 | never set | — |

Link bits detail (`0x1E1FD66`): while `g_link_connecting_channel` `0x7572` ≠ 0 (1 = BT1, 2 = BT2, 3 = BT3,
4 = 2.4G) the matching bit blinks with half period `g_link_blink_period` `0x75FC` (120 ticks = 160 ms while pairing,
60 ticks = 80 ms while reconnecting) and the other two are cleared; pairing gives up after 60000 ticks (80 s),
reconnecting after 120000 (160 s); then the idle counter is forced to the threshold and the sleep timer is set to
200 ms, i.e. the keyboard powers down (`0x1E1FE6C`). When connected (`0x7714` set by the BLE connect
event `0x1E20B34`) the bit is steady: 2.4G mode → bit 9; BT mode → bit 10 (channel 1 or 3) or 11 (channel 2);
USB mode → bits 9–11 cleared. Scroll Lock (host bit 2) is stored but not shown.

### Bit timing and state machine (`g_disp_tx_state` `0x75B7`, ISR `0x1E1E4B8`–`0x1E1E59C`)

One ISR tick = one pin decision (1.33 ms at 750 Hz).

| State | Pin | Length |
|---|---|---|
| 0 start | latch word, low | 1 tick (counts as the first of 10) |
| 1 sync | low | 9 more ticks (`0x75CB`) |
| 2 data | per bit 4 ticks (`0x75CD`): **0 = 1 high + 3 low, 1 = 3 high + 1 low** | 24 bits (`0x75CC`) = 96 ticks |
| 3 gap | high | 10 ticks (`0x75B8`), then state 0 |

Frame = 10 + 96 + 10 = **116 ticks ≈ 155 ms (≈ 6.5 frames/s)**; each bit ≈ 5.3 ms. Changes reach the display
within one frame. **Hold-off**: while `g_disp_holdoff_ticks` `0x7579` ≠ 0 the pin is held low and the frame restarts
afterwards (100 ticks ≈ 133 ms before every settings flash write, 50 for knob brightness and Fn+Backspace) — apparently so a flash
erase that stalls the CPU cannot corrupt a frame. At boot the machine starts in state 3 (pin high).

Blink periods are shorter than the frame (60/120/501 ticks vs 116), so fast link blinking is sampled unevenly by the
frames [static observation].

### Relation to the `0E` report

`0E` reports the same byte `g_battery_level` ([../protocol-spec.md](../protocol-spec.md) §5). In the original app,
answering `0E` rounds the value to tens **and writes it back**, so the display then shows the rounded number (the
90 % bug, [../cases/battery-stuck-at-90.md](../cases/battery-stuck-at-90.md)); the patched app reports and displays
unrounded values. An alternate display number should be injected at frame start without touching `0x4340`
([../patching-guide.md](../patching-guide.md) §5 "Display word override").

## How to add a custom effect

Hook points and the patch procedure (CRC compensation, free flash `0x1E2D0E0–0x1E2DEFF`, toolchain) are in
[../patching-guide.md](../patching-guide.md) §1, §3–§5. Two ways in:

1. **Replace an existing effect** (2 bytes): set halfword `0x1E1E82E + 2·mode` to `(blob − 0x1E1E82E) / 2`
   (unsigned, blob even-aligned; the tail area is `0x7459–0x77E8` halfwords away, in range).
2. **Give mode 14 a renderer** (2 bytes, recommended, no existing effect lost): the branch at `0x1E1E812`
   `08 ff 0d 00 a7 0a` = `if (r0 > 13) goto 0x1E1FD66` has its signed halfword offset in the last word, counted from
   `0x1E1E818`; set it to `(blob − 0x1E1E818) / 2` (`0x1E2D100` → `0x7474`). Mode 14 is already selectable (Fn+Home,
   command 0B), has its own per-profile settings slot, and command 07/knob/Fn+Enter never reach it. Modes ≥ 15
   would also arrive here but nothing can select them.

**Built and reviewed 2026-12-05, not installed** [static + emulator]: `research/mode14-patch-20261205/README.md` (38-byte
blob in app.bin's FF pad, hook `…86 72`, two 512-B erases, CRCs kept).

Smallest useful blob (shows the custom palette in mode 14):

```
blob:   if (r0 != 14) goto 0x1E1FD66      ; other modes: back to the common tail
        r1 = 0x794C ; r2 = 0x7964 ; 24× byte copy  (palette and frame are adjacent)
        goto 0x1E1FD66
```

Contract for a blob or a C function called from one:
- Entered by `goto` (not `call`) inside the ISR with `r0 = mode`, `r8 = 0x7560` (also `r9 = 0x1E25D90`,
  `r10 = 0x52A4`, `r13 = 0x52C4`). The ISR prologue saved all registers, so anything may be clobbered, but leave by
  `goto 0x1E1FD66` with `r8 = 0x7560` (the tail only needs `r8`). A C function (`-Oz`, standard ABI, r4–r15
  callee-saved) can be called from a 3-instruction asm stub.
- Runs only on effect steps (speed prescaler already applied; read `g_rgb_speed` `0x757D` only if you want a
  different curve). Write only `0x7964–0x797B` (R,G,B per slot, slot 0 first). Don't scale for brightness.
- Keep it short: 750 Hz IRQ on the shared 2 KiB stack; no flash/VM writes, no `malloc`, no OS calls.
- State: there is no free RAM. Use effect scratch that `rgb_effect_reset` zeroes on every mode change and no other
  mode uses at the same time: `0x7600` (u16), `0x757F–0x7586`, `0x52A4–0x52CB`; or `0x52CC–0x52D3` (not reset).
- Parameters: `0x757B` colour, `0x757E` direction, `0x757C` brightness (informational).
- Helpers (all standard-ABI leaf functions that load their own addresses):
  `rgb_hue_wheel_to_rgb` `0x1E1E300` (in: u16 `0x7600`; out: `0x75C0–0x75C2`; wraps `0x7600` at 765),
  `rgb_hue_wheel_to_rgb_clamped` `0x1E1E456`, `rgb_triangle_wave_level` `0x1E1E352` (`0x7600` → `0x75C0`),
  `rgb_apply_color_index_level` `0x1E1E37A` (level `0x75C6` × colour → `0x75C0–C2`),
  `rgb_color_index_to_full_rgb` `0x1E1E402` (r0 = index), `rgb_fill_all_slots` `0x1E1E3DA` (`0x75C0–C2` → all slots).
- Key-reactive effects: `kb_process_keys` only queues presses into `0x52A4` when the mode is 8 or 6
  (`0x1E1AFEC if (r1 == 8)`, `0x1E1AFF0 if (r1 != 6) skip`); changing the `6` there to `14` hands the queue to mode 14
  (and takes it from mode 6). Zone lookup: `0x1E26867[keycode]`, slot `8 − zone`, skip zones 0 and 9.
- Test offline first (the ISR effect can be emulated from the frame inputs, [../patching-guide.md](../patching-guide.md)
  §6), then flash only with the user's go-ahead.
