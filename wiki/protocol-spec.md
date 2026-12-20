# Host protocol specification (every way a host can talk to the keyboard)

Written 2026-12-05 from the 2026-12-04 decompile of the **original, unpatched** app
(`firmware/GK10-Lite-98-app.bin`, SHA-256 `68084a74…5d2d5275`), checked against the October notes and
the PC companion code. The installed firmware carries two small patches (battery write-back removed, AE10
diagnostic) and possibly later undocumented changes ([status.md](status.md)); nothing below touches those
areas except the `0E` rounding noted in §5.

Sources: `research/full-decompile-20261204/output/` (`GK10-Lite-98-app.decompiled.c`, `instructions.tsv`,
`callgraph.tsv`), `research/full-decompile-20261204/naming/names.tsv`, ATT database and descriptors read
from the app image, `research/firmware-mods-20261024/{controls,lighting,power-wireless}.md`,
`keyboard-research.md`, `research/gk10-ble-entry-20261020/RESULT.txt`,
`research/lighting-probe-20261020/RESULT.md`, `research/usb-followup/driver/`, `companion/protocol.py`,
`gk10.ps1`, JieLi SDK `research/sdk-ac63/src-v2.4.0/include_lib/{btstack/third_party/rcsp,update}/`.

Evidence tags follow [README.md](README.md): `[static]` decompile/disassembly (runtime address),
`[device]` seen on the keyboard (date), `[notes]` older note not re-checked, `[hypothesis]`.
`S` = state base `0x7560`. "Item n" = syscfg/VM record n ([subsystems/usb-protocol.md](subsystems/usb-protocol.md)).

## 1. Summary

| Path | Transport | Framing | Reaches | Replies |
|---|---|---|---|---|
| USB vendor HID | IF0, EP `0x04` OUT / `0x84` IN, 64 B | `AA 55 CC 33`, `FF EE DD CC`, `FE DC BA 98 24`, `4A 4C` ("JL") | vendor commands, ROM download, RF test, RCSP-over-HID | `0E` and JL frames on EP `0x84` |
| 2.4G dongle `1A2C:8FFF` | dongle vendor HID → LE link → AE41 write | `AA 55 CC 33` | same vendor commands | `0E` as notification on HID report handle `0x32`, relayed by dongle |
| Bluetooth LE to a PC | GATT write to AE41 (handle `0x004C`) | `AA 55 CC 33` | same vendor commands | **none** (no reply in Bluetooth mode) |
| Bluetooth LE RCSP | AE00 service: AE01 `0x82` write, AE02 `0x84` notify | `FE DC BA … EF` (JieLi RCSP) | target info, OTA update, reboot | RCSP responses |
| Standard BLE GATT | HID/Battery/DIS/AE10 | ATT | LED output report, battery, diagnostics | ATT reads/notifications |

Answers to the four open questions are in §9.

## 2. Transports

### 2.1 USB (keyboard `1A2C:B001`, wired = switch at OFF, cable in) [device, 2026-10-19; static]

| IF | Class | Endpoints (interval 1 ms) | Report descriptor |
|---|---|---|---|
| 0 | HID, vendor usage page `FF02`/usage `02`, no report IDs | `0x84` IN 64 B, `0x04` OUT 64 B (descriptors `0x1E260A0`/`0x1E260A7`) | `0x1E26110`: Input 64 × u8, Output 64 × u8 |
| 1 | HID boot keyboard | `0x81` IN 8 B (`0x1E25C26`) | `0x1E2630A` (boot keyboard + 5 LED bits) |
| 2 | HID composite | `0x83` IN 64 B (`0x1E25C3F`) | `0x1E26574`: ID 1 keyboard (mods + 62-byte array), ID 2 system control (usages 81–83), ID 3 consumer (16-bit, 0–0x380), ID 4 keyboard (same as ID 1), ID 6 vendor `FF01` 3 B input |

- Host writes a 65-byte output report: `00` (report ID 0 = none) + 64 bytes. On the wire the firmware sees
  64 bytes [device, 2026-10-19 to 2026-10-24: all October sends used this].
- **SET_IDLE gating** [static]: `hid_vendor_itf_handler` (`0x1E135EE`) handles class request SET_IDLE
  (bRequest `0x0A`) on IF0 by calling `hid_vendor_endpoint_init` (`0x1E135B0`), which *configures both
  EP `0x84` and EP `0x04` and installs `hid_vendor_rx_data` as the OUT callback*, then sets
  `g_hid_vendor_ready` (`0x7870`) = 1. GET_IDLE (`0x02`) returns the stored idle rate. Until a SET_IDLE
  arrives on IF0 the vendor channel neither receives nor sends. Windows' HID class driver sends SET_IDLE at
  enumeration, which is why it works there [hypothesis consistent with every October USB session]; a
  libusb host must send `21 0A 00 00 00 00 00 00` (wIndex = 0) first.
- OUT intake `hid_vendor_rx_data` (`0x1E140EE`): drains up to 64 bytes from the FIFO (2-jiffy timeout), calls
  the RX hook (`hid_vendor_jl_frame_rx`, §6), then tests the first bytes in this order:
  `FF EE DD CC` → `FE DC BA 98 24` → `AA 55 CC 33`. Anything else is ignored.
- IN: `hid_vendor_tx_data` (`0x1E13234`) sends ≤64 bytes on EP `0x84` only if `g_hid_vendor_ready`.
  The only IN producers are `bat_report_level` (`0E`, §5) and `hid_vendor_jl_frame_send` (§6).

### 2.2 2.4G dongle (`1A2C:8FFF`, switch at 2.4GHz) [device 2026-10-19 + static]

- Host side: the dongle's IF0 vendor collection `FF02`/`02`, same 65-byte `00 AA 55 CC 33 …` reports
  [device, 2026-10-19: `06 01`, `04 01 39 29`, `04 01 39 39` through 8FFF remapped Caps→Esc and back;
  `0E` answered `AA 55 CC 33 0E 5A 01 00…`].
- Keyboard side: the 2.4G link is an LE connection (`g_link_mode` = 1). The keyboard's only wireless intake
  for `AA 55 CC 33` is `ble_acl_rx_vendor_intercept` (§2.3), so the dongle must forward the report as an
  ATT write to handle `0x004C` (AE41) [static inference from the working remap; dongle firmware never read].
- Replies: `bat_report_level` in 2.4G mode notifies 20 bytes on HID report index 3 = ATT handle `0x0032`
  (report table `0x1E25C5C`: idx1 `0x27`, 2 `0x2B`, 3 `0x32`, 4 `0x36`, 5 `0x3A`, 6 `0x3E`); the dongle
  turns that into its vendor IN report [static + device].
- With the cable also plugged in during 2.4G mode, USB OUT commands are still accepted (no mode check on
  intake) but `0E` replies go over 2.4G, not USB (`g_link_mode == 3` is required for the USB reply) [static].

### 2.3 Bluetooth LE GATT (switch at BT; name "Lenovo GK10 Lite")

ATT database read from the app image at `0x1E26967` [static; matches the October GATT dump, device 2026-10-19]:

| Handles | Service | Characteristic (value handle, properties) | Firmware use |
|---|---|---|---|
| `0x01–0x07` | 1800 GAP | name `0x03`, appearance `0x05`, PPCP `0x07` | read callback |
| `0x08–0x0B` | 1801 | Service Changed `0x0A` (indicate), CCCD `0x0B` | |
| `0x0C–0x1E` | 180A DIS | `0x0E` "SHINETEK", `0x10` "hid_keyboard", `0x12` serial, … PnP `0x1E` | read callback |
| `0x1F–0x22` | 180F Battery | `0x21` level (read/notify), CCCD `0x22` | `bat_ble_notify_level` |
| `0x23–0x49` | 1812 HID | protocol mode `0x25`; input reports `0x27` (ID1), `0x2B` (ID2), `0x32` (ID3), `0x36` (ID4), `0x3A` (ID5), `0x3E` (ID6); output report `0x2F` (ID1, LEDs); report map `0x42`; boot kbd out `0x44`; HID info `0x47`; control point `0x49` | `0x2F` → host LED bits `0x75BD` |
| `0x4A–0x4F` | **AE40** | **AE41 `0x4C` (write without response)**, AE42 `0x4E` notify, CCCD `0x4F` | **vendor command intake (controller level)** |
| `0x50–0x5F` | AE30 | AE01 `0x52` (wwr), AE02 `0x54` notify, AE03 `0x57` (wwr), AE04 `0x59` notify, AE05 `0x5C` indicate, AE10 `0x5F` read/write | AE10 = diagnostic in installed app; `0x52`/`0x57` writes ignored |
| `0x80–0x85` | AE00 RCSP | AE01 `0x82` (wwr), AE02 `0x84` notify, CCCD `0x85` | RCSP (§7) |

`ble_acl_rx_vendor_intercept` (`0x1E06C00`), called from the link-layer receive path
(`btctl_conn_rx_pdu_data_only` `0x1E07598`, `btctl_llcp_rx_ctrl_pdu` `0x1E06D7E`), runs **in the controller,
before HCI/L2CAP/ATT** [static, instruction-level `0x1E06C00–0x1E06CC0`]. It rebuilds the HCI ACL header
in the RX buffer and checks:

1. LL length ≠ 0;
2. ACL connection handle (flags masked) == `0x0050`;
3. L2CAP CID == `0x0004` (ATT) — read at ACL+6;
4. PB flag = "start of L2CAP PDU" (LLID 2);
5. ATT attribute handle == `0x004C` (AE41) — read at ACL+9. *The ATT opcode is not checked.* (The older
   decompile comment called this value "len 0x4C"; it is the attribute handle.)

If 2–5 hold, the packet is **consumed** (freed, never delivered to the host stack) and, if ATT value bytes
0–3 are `AA 55 CC 33`, value byte 4 → `g_vendor_cmd_id` (`0x7592`), value bytes 5..58 (54 bytes, copied
regardless of the real PDU length) → `g_vendor_cmd_payload` (`0x7B04`), then `proto_cmd_ingest`. This is
exactly the USB staging, so every command in §4 behaves the same over 2.4G and Bluetooth. Packets that fail
2–5 go to the host as normal (`h4_transport->send_packet(2, …)`).

Consequences [static]:
- Works in both wireless modes (both are LE links). Handle `0x0050` is the controller's handle for the LE
  link [hypothesis: JieLi numbers LE connections from `0x50`; there is only ever one link here].
- Without LE Data Length Extension an LL fragment carries at most 20 ATT value bytes: commands needing
  ≤15 payload bytes (`04`, `06`, `07`, `0C`, `0D`, `0E`, `10`, `08`, `0F`, `0A`, `0B`) are complete in one
  fragment; `00`/`01`/`02`/`F0`/`F6` need DLE (otherwise the tail of the payload is stale buffer data).
- No authentication beyond the LE connection itself: AE41 has no security flags and the check runs below
  ATT permissions.
- A Read Request on `0x004C` would be swallowed and never answered (ATT timeout) — use Write Command.
- In Bluetooth mode there is **no reply path** for `0E` (§5) and no acknowledgement for anything.

`ble_att_write_callback` (`0x1E209FE`): `0x2F` LED output report → `0x75BD` (+ idle reset); CCCDs
(`0x0B`, `0x22`, `0x28`, `0x2C`, `0x33`, `0x37`, `0x3B`, `0x3F`, `0x45`, `0x4F`, …); `0x5F` AE10 (≤4 bytes at
offset ≤3, original app); `0x82` → RCSP RX hook `0x7AFC`; `0x85` (RCSP CCCD) → `rcsp_auth_reset` + notify
`FF` on `0x84`; `0x3F` CCCD → BLE event `0x21`. Handle `0x4C` is not handled here (never reaches ATT).
`ble_att_read_callback` (`0x1E2076C`) serves the read values listed above [static].

## 3. Framing per header

### 3.1 `AA 55 CC 33` vendor command (USB, 2.4G, BLE)

```
byte  0..3   AA 55 CC 33
byte  4      command
byte  5..58  payload (54 bytes; unused bytes should be 00)
byte 59..63  ignored
```
Over BLE the same layout is the ATT value of a write to `0x004C`. Commands `F0`/`F6` are applied at once
in the receiving context (`proto_cmd_ingest` `0x1E14078`); all others set `g_proto_cmd_pending` (`0x7720`),
which the tick ISR (`sys_tick_timer_isr` `0x1E1E4AC`, after its startup hold-off) turns into app event 3
(`app_event_post('CST', 3, 0)`); `kb_app_event_handler` (`0x1E1CFCA`) then dispatches on the
**current** `g_vendor_cmd_id` through a `tbh` table at `0x1E1D40A` (bound 0x10) and clears it [static].

Single-slot staging hazards [static]:
- There is no queue: a second packet that arrives before the app task handles the first overwrites
  command and payload, so the first is lost. Space deferred commands generously (≥100 ms; more after
  commands that write flash, §4). The companion's 10 ms gaps between macro chunks `00`/`01`/`02` are at risk.
- `F0`/`F6` end with `g_vendor_cmd_id = 0`: an `F0` arriving while another command is pending cancels it and
  the handler then runs **case `00`** (macro chunk 0) on the F0 colour bytes (harmless only if the macro
  stage is not 0).
- Only `F0`/`F6` reset `g_pwr_idle_counter`; deferred commands do not keep the lights awake.

### 3.2 `FF EE DD CC` — reboot to ROM USB download (USB only) [static + device]

`FF EE DD CC` + anything (only 4 bytes checked) → `sys_reboot_to_usb_download` (RAM `0x2000120`): IRQs off,
`rom_nvram_set_boot_state(2)` ("usb"), `JL_CLOCK_PWR_CON |= 0x10` (soft reset). The keyboard re-enumerates
as the BR23 ROM loader `4C4A:2342`. No flash write by itself, but ROM mode accepts flash commands from the
host. Used for the dumps and patches of 2026-10-20/24 [device]. Not reachable over BLE (the BLE intercept only
matches `AA 55 CC 33`). **Dangerous.**

### 3.3 `FE DC BA 98 24 <n>` — RF carrier test / reset (USB only) [static]

Instruction-level `0x1E14250–0x1E144A2`:

| Byte 5 | Action |
|---|---|
| `00`–`27` (0..39) | If not already in test (`0x7640` == 0): `btctl_ll_deinit_thunk` (`0x1E0763A`, closes advertising, tears down the LE link layer and its thread), sets BT baseband registers (`0x1CFC80 |= 1`, `0x1C8000 = 1`, `0x1C8034 = 0xA01`), allocates a 0x154C-byte controller context and a test link (6 bytes from `0x1E25D71`, words `0x2220/0x4433/0x6655`), re-registers the BT IRQs (vectors 0x27/0x26). Then always calls `btctl_le_test_cmd(1 = TX, {channel = n, length = 0x20, payload = 0xF0, PHY = 1 (1M)})`. Payload type `0xF0` selects `bt_set_single_carrier` + all-channel map + FORMAT `0x2C00` = **continuous unmodulated carrier** on fixed channel index n. Sending it again with another n retunes. |
| `99` | `p33_soft_reset()` — immediate system reset (the only exit from the test besides power-cycling). |
| other | ignored |

There is no stop/end call from this path (`btctl_le_test_cmd(2)` is never called). The channel number is
passed to `__set_fixed_channel_index`; whether n is the DTM RF channel (2402 + 2n MHz) or the LL channel index
(37/38/39 = 2402/2426/2480) is not established [hypothesis]. Effects: wireless link lost until reset;
continuous 2.4 GHz emission (a regulatory/certification test mode); battery drain. USB HID keeps working
[hypothesis]. No flash writes. **Dangerous — do not send without a reviewed plan.**

The other `btctl_le_test_cmd` modes (0 = RX test with PHY 1/2/3, 1 = TX with payload types PRBS9/`0F`/`55`/
PRBS15/`FF`/`00`/`F0`/`AA` and PHYs 1M/2M/coded, 2 = end + packet count) exist in the controller library but the
only caller is this branch with fixed arguments [static, `callgraph.tsv`].

### 3.4 `4A 4C` ("JL") frames — RCSP over vendor HID (USB) [static, medium]

`hid_vendor_jl_frame_rx` (`0x1E20250`, installed as RX hook by `app_keyboard_init` at `0x1E18514`) sees every
OUT packet first:
```
0-1  4A 4C            2  type (low nibble must be 0)   3  00
4-5  L (big-endian) = payload length + 1               6  sub-type
7..  payload (L-1 bytes)                               6+L  ED (end marker)
```
Frames with L-1 ≤ 0x38 must fit one packet; longer ones span ceil((L+7)/64) packets reassembled at `0x89F8`
(max 0x240 bytes). Complete frames go into a cbuf (`0x7AA4`) and type `00` posts sys event `'PC'`
(types 2–10 would post `'OTG'`, unreachable with the low-nibble rule). The consumer is the RCSP HID transport:
`rcsp_init` (`0x1E1591C`) selects transport 2 = HID (ops table `0x1E25ECC`), and RCSP sends with
`hid_vendor_jl_frame_send` (`0x1E15876`), which uses the same layout. Update type `0x5A0C` = `USB_HID_UPDATA`
(SDK `update.h`) is chosen when RCSP runs over HID → firmware update over USB HID exists in principle.
The exact RX consumer of `0x7AA4` was not traced [hypothesis].
Unsolicited IN: 4 s after boot `hid_vendor_jl_send_ready_status` (`0x1E20198`) sends one frame `4A 4C 00 00 00 04 03 01 02 01 ED` (padded to 64)
if the vendor interface is ready [static].

### 3.5 RCSP `FE DC BA … EF` (BLE AE00; also inside JL frames) [static + SDK + device]

SDK `JL_rcsp_packet.h`: `FE DC BA <flags> <opcode> <len hi> <len lo> <data…> EF`; flags bit 7 = command(1)/
response(0), bit 6 = response requested; data starts with a sequence number. Authentication (JieLi
`rcsp_auth`, SDK default key) is required before commands (`rcsp_rx_data_handler` `0x1E15F04`)
[device 2026-10-19: auth succeeded]. Opcodes in `rcsp_cmd_dispatch` (`0x1E16246`) are in §7.
Note the vendor-HID `FE DC BA 98 24` header (§3.3) is not RCSP: byte 3 of an RCSP frame is a flag byte
(`C0`/`40`/`00`/`80`), never `98`.

## 4. Vendor command reference (`AA 55 CC 33 <cmd> <payload>`)

Payload byte k = packet byte 5+k. "Hold-off" = `g_disp_holdoff_ticks` (`0x7579`) = 100 (PC7 display line held
low while flash is written). Handler addresses are `tbh` targets in `kb_app_event_handler` [static].
No deferred command sends any reply except `0E`.

| Cmd | Request payload | Handler | Effect (RAM / flash) | Valid range | Persist | Confidence |
|---|---|---|---|---|---|---|
| `00` | 54 B macro chunk 0 | `0x1E1D42C` | only if stage `0x7593` == 0: copy → `g_macro_upload_buf` `0x80C8..0x80FD`; stage = 1 | — | RAM | [static] |
| `01` | 54 B macro chunk 1 | `0x1E1D80C` | only if stage == 1: copy → `0x80FE..0x8133`; stage = 2 | — | RAM | [static] |
| `02` | 16 B macro chunk 2 | `0x1E1D83A` | only if stage == 2: hold-off 200; copy → `0x8134..0x8143` (record = 124 B at `0x80C8`: bank, trigger HID, repeats, count, ≤60 (HID, code) pairs). bank = rec[0]&3, trigger = rec[1]; `macro_calc_slot_addr` (bank 1..3 × 4 USERIF pages `0x0000–0xB000`); `macro_set_enable_bit(bank, trigger, rec[4])` (writes item 5); if page < 12: read USERIF page, put record at slot, **rewrite the 4 KB page**; if rec[4] ≠ 0 also zero the keymap entry for (bank, trigger) and write item 5 again; stage = 0 | bank 1..3; trigger with a matrix index | USERIF page + item 5 (1–2×) | [static]; format [notes] `controls.md` |
| `03` | bank, HID | `0x1E1D910` | load 17-byte macro-enable bitmap, then the 124-byte macro slot, into `0x80C8` (staging buffer). **No reply** — a read-back with no transmit path | bank 1..3 | none (RAM) | [static] |
| `04` | bank, src HID, dst HID | `0x1E1D994` | hold-off 100; `kb_keymap_calc_index` (bank 1/2/3 → base 92/228/364 + matrix index − 1); if index in 92..499: keymap `0x8804[index]` = dst; `macro_set_enable_bit(bank, src, 0)` (writes item 5); write item 5 | bank = byte&3, 1..3 (0 → no-op); src with matrix index; restore = dst = src | item 5 (2 writes) | [static]; [device 2026-10-19] Caps→Esc via dongle |
| `05` | bank, HID | `0x1E1D9EE` | entry → `0x7598`; copy the 136-byte bank (base 92/228/364) into `0x80C8`. **No reply** | bank 1..3 | none | [static] |
| `06` | profile | `0x1E1DA42` | hold-off; `g_rgb_profile` (`0x7575`) = p; load palette (USERIF `0xC000`), mode, colour, brightness, speed, direction for p; `rgb_effect_reset`; settings+1 (`0x7A2B`) = profile; write item 3 | 1..3; anything else is coerced to 1 by the loaders (mode then comes from `0x7A2C`) | item 3 | [static]; [device 2026-10-19] `06 01` sent before the remaps |
| `07` | mode, brightness, speed, direction, colour | `0x1E1DA80` | rejects if mode > 12, brightness > 4, speed > 4 or colour > 7 (direction unchecked); hold-off; `0x757A` mode, `0x757C` brightness, `0x757D` speed, `0x757E` direction, `0x757B` colour; stores all five into the **current** profile (mode → settings `0x7A2C+p-1`; others → lighting table `0x8610` + {4, 0x40, 0x7C, 0xB8} + 20·(p−1) + mode); `rgb_effect_reset`; `g_rgb_lights_off` (`0x7589`) = 0; write item 3 and item 2 | as left | items 3 + 2 | [static]; [device 2026-12-05] works over Bluetooth: blue, red, wave restored (§9 d); 2026-10-20 trial showed no change |
| `08` | — | `0x1E1DAF0` → `proto_cmd_08_factory_reset` `0x1E1CE4E` | zero keymap record (500 B) and lighting table (500 B); `cfg_load_factory_defaults` (`0x1E17F42`: profile 1, mode 0, colour 7, brightness 4, speed 2, direction 0, knob = media, debounce 1, sleep level 1, Fn policy 0, lights on, keymap header `12 34 56 78 66`); keeps saved channel and link mode; battery level = target, write item 4; write items 5, 2, 3; `rgb_build_default_palettes` (**rewrites USERIF `0xC000`**); re-applies sleep level. Macro data in USERIF pages 0–11 is not erased, but every enable bit is cleared | — | items 2,3,4,5 + palette page | [static]. **Dangerous** |
| `09` | — | `0x1E1DBBE` | none (no case) | — | — | [static] |
| `0A` | — | `0x1E1DAF6` | hold-off; `rgb_save_profile_palette` (`0x1E1CEF6`): palette `0x794C` (24 B) → USERIF `0xC000` slot (p−1)·0x60; **rewrites the 4 KB page** | — | palette page | [static] |
| `0B` | — | `0x1E1DB02` | hold-off; mode = 14; reload palette from USERIF; store mode in profile; write item 3 (mode 14 is outside the 0–13 effect switch, so effects stop and the last frame stays). Mode 14 is the intended custom-palette mode with no renderer [static, answered 2026-12-05: [subsystems/lighting-display.md](subsystems/lighting-display.md#mode-14-custom-palette-mode-static-2026-12-05)] | — | item 3 | [static] |
| `0C` | level | `0x1E1DB18` | if 1..4: hold-off; `pwr_set_sleep_level` (`0x1E17F0E`): idle threshold `0x76BC` = {120000, 843000, 1800000, 360000000}[l−1] (from `0x1E25F64`; IRQ ticks until lighting off), sleep timer `0x76C0`/timer `0x75FA` = {900000, 1800000, 3600000, 360000000}[l−1] ms (from `0x1E25F74`; power-down; times per level: [subsystems/link-and-power.md](subsystems/link-and-power.md#51-levels-pwr_set_sleep_level-0x1e17f0e-vendor-command-0c-settings-0x15)); settings+0x15 (`0x7A3F`) = l; write item 3 | 1..4 (0 and ≥5 silently ignored) | item 3 | [static]; values [notes] `power-wireless.md` |
| `0D` | level | `0x1E1DB40` | if 1..3: hold-off; settings+0x14 (`0x7A3E`) = l (debounce level: press after 3/5/7 passes, release always 17; semantics in [subsystems/keyboard.md](subsystems/keyboard.md#scan)); write item 3 | 1..3 | item 3 | [static] |
| `0E` | ignored | `0x1E1DB62` | `bat_report_level(1)` → reply §5 | — | none (original app: writes the rounded value back into `g_battery_level`) | [static]; [device 2026-10-19 to 2026-10-24] |
| `0F` | — | `0x1E1DB6A` | hold-off; zero keymap record bytes 41..499 (`0x882D`, 459 B: three 17-byte macro-enable maps + three 136-byte banks) = **reset all remaps and disable all macros**; write item 5 | — | item 5 | [static]. **Destructive** |
| `10` | policy | `0x1E1DB92` | if 0/1: hold-off; settings+0x16 (`0x7A40`) = policy (1 = Fn latch selects bank 2); clear latch `0x7599`; write item 3 | 0..1 | item 3 | [static] |
| `11`–`EF`, `F1`–`F5`, `F7`–`FF` | — | — | pending flag set, event posted, nothing done. (`12 F0..F5` live-RGB read of Shinetek siblings and `F1`–`FB` frames of the AK820 do not exist here) | — | — | [static] |
| `F0` | 54 B | `proto_cmd_ingest` `0x1E14078` | immediate: copy **54 bytes** to `g_rgb_frame` `0x7964` (8 slots × R,G,B = 24 B), `g_rgb_host_frame_hold` (`0x7620`) = 1000 ticks (effects paused, `rgb_effect_reset` at expiry); `g_pwr_idle_counter` = 0; cancels any pending command. **Bytes 24..53 overrun into `g_usb_config_desc_builders` `0x797C` (six callback pointers) and following state** | colours 0..255 | volatile | [static]; [device 2026-10-20] visible frames |
| `F6` | 54 B | `proto_cmd_ingest` | immediate: copy 54 bytes to palette `0x794C`; **overruns** the frame `0x7964` (24 B) and the first 6 bytes of `0x797C`; idle counter = 0; cancels pending command. Persist with `0A` | — | volatile until `0A` | [static] |

Notes:
- Every flash-writing command costs at least one VM record write (items 2/5 = 500 B, item 3 = 32 B) or a 4 KB
  USERIF page erase+program. Don't stream `07` (or `06`) for animation: use bounded `F0` frames instead.
- A corrupted `g_usb_config_desc_builders` is only used when the host asks for the configuration descriptor
  again (re-enumeration, some tools) — then the firmware calls a colour byte as a pointer [hypothesis: crash].
- Hold-off: commands 02/04/06/07/0A/0B/0C/0D/0F/10 interrupt the PC7 status display for 100–200 ticks.

## 5. `0E` reply format

`bat_report_level` (`0x1E19BF8`) [static]; returns at once while `g_link_report_holdoff` (`0x7606`) ≠ 0
(500 ticks after a channel switch).

| Byte | Value |
|---|---|
| 0–3 | `AA 55 CC 33` |
| 4 | `0E` |
| 5 | battery %: original app rounds to 10..100 in 10 % steps *and writes it back* (the 90 % bug); the installed patched app returns unrounded values [device 2026-10-20: `5F`, `60`, `64` over USB] |
| 6 | USB: `03` (requested or gauge step) / `00` (param 0); 2.4G: `01` (requested or gauge step) / `00` (channel-switch notice) |
| 7.. | `00` (the richer `<chg> <VID/PID> <fw>` layout in `keyboard-research.md` and the Shinetek web app is not produced by this firmware; the dongle fills nothing either [device 2026-10-19: `…0E 5A 01 00 00 00 00 00`]) |

Where it goes: USB mode with the vendor interface ready → EP `0x84`, 64 bytes. 2.4G mode → notification of
20 bytes on handle `0x0032`. **Bluetooth mode → nothing.** Unsolicited copies are sent on every gauge step
(`bat_report_level(1)` from the battery event in `kb_app_event_handler`, and from the tick ISR via
`g_bat_report_delay`), so a host reading EP `0x84` must expect `0E` frames it did not ask for [static].

## 6. Other host-visible traffic

- One JL announce frame 4 s after boot (§3.4).
- BLE: battery level notifications on `0x21`; HID input notifications; AE10 diagnostics (installed app only,
  [cases/battery-discharge.md](cases/battery-discharge.md)).

## 7. RCSP opcodes (`rcsp_cmd_dispatch` `0x1E16246`)

| Opcode | SDK name | Behaviour | Confidence |
|---|---|---|---|
| `03` | GET_TARGET_FEATURE | mask bits → TLVs: protocol version, MAC (reversed), sizes, update status… | [static]; [device 2026-10-19: answered] |
| `07` | SYS_INFO_GET | stores 1 byte in the RCSP context, responds | [static] |
| `08` | SYS_INFO_SET | if function byte = `FF`: walks TLVs, attribute type 8 → app-core event 1 with a 16-bit value (effect unknown) | [static, low] |
| `0B` | SWITCH_DEVICE | stores comm type (`0x7B90`), responds, then may post event 9 (transport hand-over) | [static, medium] |
| `12`, `14` | OPEN_BT_SCAN / … | set a flag, respond | [static] |
| `E1` | GET_DEVICE_UPDATE_FILE_INFO_OFFSET | (no params) → app core; sets update status | [static]; [notes] deliberately never sent |
| `E2` | INQUIRE_DEVICE_IF_CAN_UPDATE | → app core | [static] |
| `E3` | ENTER_UPDATE_MODE | → app core → `rcsp_update_event_handler` (`0x1E17300`) → `update_mode_api_v2` (`0x1E1723A`): boot parameter block + **reboot into the loader** (BLE `0x5A06`, SPP `0x5A07`, USB-HID `0x5A0C`) | [static]. **Dangerous** |
| `E4`, `E5` | EXIT_UPDATE_MODE, SEND_FW_UPDATE_BLOCK | return without response from this dispatcher | [static]; [device 2026-10-19: `E4` silent] |
| `E6` | GET_DEVICE_REFRESH_FW_STATUS | sets `0x76A0`, may call `rcsp_update_fw_data_rx` | [static] |
| `E7` | SET_DEVICE_REBOOT | `p33_soft_reset()` at once | [static]. **Reboots** |
| others (`04`–`06`, `09`, `0A`, `E8`, unknown) | | generic response | [static] |

There is no RCSP opcode that changes keyboard settings; configuration over BLE is the AE41 path (§2.3).

## 8. Dangerous inputs (do not send without the user's explicit go-ahead)

| Input | Why |
|---|---|
| `FF EE DD CC` (USB) | reboots into ROM download mode (flash becomes writable by the host) |
| `FE DC BA 98 24 00..27` (USB) | tears down the radio, continuous carrier emission until reset |
| `FE DC BA 98 24 99` (USB), RCSP `E7` | immediate reset |
| RCSP `E3` (and `E1`/`E2` preparation) | firmware-update / loader entry |
| `08` | factory reset (4 VM items + palette page) |
| `0F` | erases all remaps and macro enables |
| `02`, `0A` | 4 KB USERIF page erase + program (power loss mid-write loses the page) |
| `F0`, `F6` with 54 bytes | RAM overrun into USB descriptor callbacks |
| any flash-writing command in a loop | flash wear; also lost commands (single-slot staging) |
| any `AA 55 CC 33` over BLE | no reply, no ack: effects are only visible on the keyboard |

## 9. Resolved questions

**(a) Can settings be changed wirelessly today?** Yes [static; device for 2.4G 2026-10-19 and for Bluetooth 2026-12-05]. The intercept feeds
the same staging globals and `proto_cmd_ingest` as USB, for any ATT PDU addressed to AE41 (`0x004C`) on LE
connection `0x0050`. Through the 2.4G dongle this is proven (remap 2026-10-19). Over plain Bluetooth from a
PC, a Write Command to AE41 with `AA 55 CC 33 <cmd> <payload>` applies the same settings, silently
[device, 2026-12-05: see below].
The October Bluetooth probe (`AA 55 CC 33 0E` + zeros, 16 bytes, write-without-response to AE41, MTU 64,
2026-10-19 [device]) got no AE42 notification — exactly what the firmware predicts (no `0E` reply in Bluetooth
mode, and replies never use AE42), so it did not test the path. Limits: no reply/ack, ≤15 payload bytes
without DLE, any connected central can send it.
**Verified over Bluetooth 2026-12-05** [device, owner-approved]: from this PC (WinRT, paired, MTU 64), one 20-byte Write
Command to AE41 `AA 55 CC 33 04 01 39 29` + zeros at 11:19:47 UTC made Caps Lock act as Esc (owner checked in Notepad);
`AA 55 CC 33 04 01 39 39` at 11:20:24 UTC restored it (owner checked). No `06` was sent. WinRT reports AE41's
`AttributeHandle` as 75 (`0x4B`, the declaration); the write reached value handle `0x004C`, as the intercept requires.
Script and receipts: `research/bt-remap-20261205/` (`bt_remap.py`, only these two fixed payloads).

**(b) `FE DC BA 98 24` and the LE test mode** — §3.3: a USB-only RF certification hook. `n` = 0..39 starts
(or retunes) a continuous unmodulated carrier after tearing down the Bluetooth link layer; `n = 99` resets the
chip. The RX test, modulated TX payloads and the end/packet-count command exist in the controller but are
unreachable from the host with these fixed arguments.

**(c) `0C` range** — firmware accepts 1..4 and silently ignores 0. The Lenovo managed driver maps
"5分钟" → 0, "15分钟" → 1, "30分钟" → 2, anything else → 3
(`research/usb-followup/driver/sources/KeyboardLenovoAuroraGK1098Lite.cs:923–947`). Firmware level 1/2/3 =
sleep timer 900000/1800000/3600000 ms = 15/30/60 min, so **15 and 30 min are correct**, "5 min" does nothing
(no change, nothing saved), the fallback label gets 60 min, and level 4 (360000000 ms ≈ 100 h, the closest
thing to "never") is unreachable from that UI. The companion (`protocol.py`) correctly sends 1..4.
[static + notes]

**(d) Why `07` showed no change in October** — no firmware reason found [static]. The handler has no
profile, link-mode, knob or lighting-off gate; the October trial values (`07 03 01 01 00 00` and
`07 03 03 02 00 00`: mode 3, colour 0) pass validation; effect 3 with colour 0 fills all 8 slots with
`FF 00 00` (red) scaled by brightness (1 → ⅛, 3 → ½); the same event-3 path answered `0E` in the same
session; no `F0` hold was active (the F0 test came later); trial and restore were 5–20 s apart (no
staging overwrite). The script bytes match the firmware layout (`research/lighting-probe-20261020/gk10-reversible-light-test.ps1`).
What the firmware does add: `07` writes into the *current* profile (no `06` needed), and a `06` sent less than
an app-task cycle before `07` can be lost — not the October case. The `F0` frames sent to the same 8 slots
were visible, so the output path works. Remaining explanations lie outside the firmware handler (host side,
or the dim ⅛-brightness red not being noticed) [hypothesis].
**Tested 2026-12-05** [device, owner-approved, owner watching]: over Bluetooth (AE41, profile 1, which was on rainbow
wave), `07 03 04 04 00 02` at 11:22:43 UTC turned the backlight steady blue; `07 03 04 04 00 00` at 11:22:53 turned it
steady red (and put back mode 3's saved colour 0 / speed 4); `07 00 04 02 00 07` at 11:22:59 brought back the rainbow
wave (profile 1's values from the 2026-12-05 readback). So `07` works and applies at once; the October non-result came from
outside the handler (most likely the dim brightness-1 red; host/transport not re-checked). Scripts and receipts:
`research/bt-remap-20261205/bt_light07.py`.
