# Connection and power state machines

Status: [static] 2026-12-05, from the decompile `research/full-decompile-20261204/output/GK10-Lite-98-app.decompiled.c`,
`instructions.tsv`, JieLi's objdump listing `research/battery-debug-20261020/GK10-Lite-98-app.disasm.txt` (RAM code)
and data read from `firmware/GK10-Lite-98-app.bin`. Describes the **original** app; the later, undocumented battery
fix ([../cases/battery-discharge.md](../cases/battery-discharge.md)) is **unknown** and may have changed any gauge
detail below. No device access. Updated 2026-12-05.

Related: gauge/charging summary [power-battery.md](power-battery.md), host protocol [../protocol-spec.md](../protocol-spec.md),
BLE stack layout [system-runtime.md](system-runtime.md), GATT/tables [../data-tables.md](../data-tables.md) §3–4.

## 0. Units and clocks

| Unit | Source | Value |
|---|---|---|
| **tick** | one pass of `sys_tick_timer_isr` `0x1E1E4AC` (TIMER3, IRQ 7, prio 3) | Set up in `app_keyboard_init` (`0x1E18AC0`–`0x1E18AE2`): `PRD = hdl_13 / 3000` (`0xBB8`), `CON = 0x11` = mode 1, clock source 0, prescaler index 1; the prescaler table `0x1E25C78` (`1, 4, 16, 64, 2, 8, …`) and SDK `irflt.c` give index 1 = ÷4 → nominal **750 Hz (1.333 ms)** if `hdl_13` (`0x4484`, the LSB clock) is the timer input [static]. **Measured 2026-12-05: 750.00 ticks/s** [device, read-only:
`g_pwr_idle_counter` read 30× over 123 s via AE10, keyboard idle on Bluetooth; also 749.2/s from the 2026-10-24 AE10 reads;
`research/scan-rate-20261205/README.md`]. TIMER3 keeps full rate while idle on Bluetooth (below the lights-off threshold). The 957–1,031 Hz figure of 2026-10-20 06:24 was the RAM loader's own Timer3 inactivity tick in ROM mode ([../device-and-access.md](../device-and-access.md#modification-history) row 16, [../boot-and-recovery.md](../boot-and-recovery.md#4-ram-loader-br23loaderbin-qe-bypass-copy-0x12000-static-loader-addresses)), a different program, so it says nothing about the app's tick. The firmware constants look designed for 1 kHz (e.g. 120,000 ticks = 2 min), but the real tick is 750 Hz (120,000 ticks = 160 s). Older conversions below give "≈ low–high" for 1,000–750 Hz; the 750 Hz (higher) value is the real one. This row is the single home of the tick rate; other pages link here. |
| **ms** | `sys_timeout_add` / `sys_timer_modify` (JieLi `sys_timer`, systimer task) | milliseconds [static, SDK API] |
| OS tick | FreeRTOS, tickless idle (`sys_lowpower_get_sleep_us` multiplies idle ticks by 10,000 µs) | 10 ms |
| BLE | interval 1.25 ms (625 µs in some 2.4G paths, §4.4), adv interval 0.625 ms, supervision 10 ms | BLE spec |

Whether TIMER3 keeps running during tickless light sleep is **unknown**; the tick counters have no catch-up
arithmetic (also noted in `research/battery-discharge-20261024/cadence-audit.md`).

## 1. State variables

All RAM, most in the `0x7560` global block. Names from `naming/names.tsv` (+ overrides).

| Address | Name | Meaning |
|---|---|---|
| `0x7576` | `g_link_mode` | debounced switch: 1 = 2.4G, 2 = Bluetooth, 3 = USB/OFF (0 at boot until the first debounce) |
| `0x75C8` / `0x75C9`(prev) / `0x75CA` | `g_link_mode_raw`, `…_prev`, `g_link_mode_debounce` | raw bits: bit0 = PR1 (`rtc_port_pr_read(1)`), bit1 = PB3 input; 151 equal samples needed |
| `0x76B4` | `g_link_channel` | **link channel** = argument of `link_switch_channel`: 0 stop, 1 = 2.4G pair, 2/3/4 = BT1/2/3 pair, 5 = 2.4G reconnect, 6/7/8 = BT1/2/3 reconnect. Persisted in VM item `0x1C` |
| `0x7577` | `g_link_active_channel` | **UI channel**: 1/2/3 = BT1/2/3, 4 = 2.4G. Copied to settings byte 0 (`g_cfg_settings` `0x7A2A`, item 3) |
| `0x7572` / `0x75D5` | `g_link_connecting_channel`, `g_link_saved_connecting_channel` | channel shown blinking (1–3 BT, 4 2.4G), 0 = connected/idle; saved copy restored on disconnect |
| `0x75FC` | `g_link_blink_period` | 0x78 = pairing (blink 120 ticks, timeout 60,000 ticks), 0x3C = reconnecting (60 ticks, 120,000 ticks), 0 = none |
| `0x7700` | `g_link_connect_timeout` | tick counter of the pairing/reconnect window |
| `0x756E` | `g_link_switching` | 1 while `link_switch_channel` runs and from `pwr_sleep_timeout_cb` on; cleared by `BLE` state 3 / `HCI` 3 |
| `0x76B0` | `g_link_24g_active` | 1 on link channels 1 and 5 (2.4G); read by the LE controller (§4.4) |
| `0x3968` | `g_btctl_custom_access_addr_base` | 0x21 on link channels 1 and 5, else 0 (§4.2) |
| `0x3EF0` | `g_btctl_ll_proto_mode` | `1 << n`; `.data` default 0x01; `link_switch_channel` writes 0x01, then 0x02 for 2.4G |
| `0x771C` | `g_link_reconnect_mode` | 0 = advertise as new device (full adv data), 1 = reconnect (flags only) |
| `0x76B8` | `g_link_ble_secured` | 1 after the link is encrypted (`BLE` state 0xF1); 2.4G key packets are sent only when set |
| `0x762A` | `g_link_conn_handle` | LE connection handle, 0 = none |
| `0x7573` | `g_link_bond_flags` | stored with the channel in VM `0x1C`; bit2 = 2.4G bonded, bits0–1 = 1 (CON path) / 2 (paired) |
| `0x7894` (14 B) | `g_link_bond_record` | VM item 1: magic `0xB35C`, flags (`0x7896`: bits0–1 bonded, bits2–7 retry count), 7-byte peer (`0x7898`), tail `0x5CB3` |
| `0x784E` | `g_link_peer_addr` | type + address of the current peer (from the connect event) |
| `0x7574` | `g_link_pair_evt_count` | counts `BLE` 0xF0/0xF1; the per-channel peer is saved when it reaches 3 |
| `0x756F` / `0x7570` | `g_link_pair_cycle` / `g_link_reconnect_cycle` | step counters of the SDK `KEY` event cycles (§2.3) |
| `0x7606` | `g_link_report_holdoff` | 500 ticks after an Fn channel key; blocks HID/0E notifications; at expiry schedules the reconnect callback |
| `0x7754` | `g_link_adv_slow` | set at the boot `CON` 3 event, never cleared → adv interval 37.5 ms |
| `0x7AE6` / `0x435C` | `g_ble_state_00007ae6` / `g_ble_state` | stack-side and app-side BLE work state (SDK `ble_state_e`, §4.6) |
| `0x7AE7` | `g_ble_adv_conn_flags` | low nibble = adv wanted, high nibble = connected |
| `0x76E0` | `g_pwr_idle_counter` | +1 per tick up to the threshold |
| `0x76BC` / `0x76C0` | `g_pwr_idle_threshold` / `g_pwr_sleep_timeout` | lights-off threshold (ticks) / power-off timer (ms), from `pwr_set_sleep_level` |
| `0x75FA` | `g_pwr_sleep_timer_id` | `sys_timeout_add(pwr_sleep_timeout_cb, 900000)` at init |
| `0x761E` | `g_pwr_startup_holdoff` | 500 ticks after init: the ISR skips everything after the mode-switch debounce |
| `0x75D7` | `g_pwr_poweroff_retry` (override) | retry counter of the RAM power-off loop (§5.4) |
| `0x7654` / `0x7590` / `0x7568` | `g_link_usb_configured`, `g_usb_suspended`, `g_link_usb_bus_state` | USB enumeration / suspend state (§6) |
| `0x76D8` | `g_bat_charge_dir` | 1 = charging (gauge may only rise), 0 = discharging (may only fall) |
| `0x76E8` | `g_bat_low_flag` | low-battery cut-off (§7.3) |

## 2. Mode switch and channels

### 2.1 Mode switch [static]

`sys_tick_timer_isr` samples PR1 (bit0) and PB3 (bit1, pulled up) every tick; when the raw value has been equal for
151 ticks (counter > 0x96) and differs from `g_link_mode`, it sets `g_link_mode` and posts an app event `CST` 1:

| raw | `g_link_mode` | Action |
|---|---|---|
| 1 | 2.4G | connecting = 4, post `CST 1 (5)` → 2.4G reconnect; reset connect timer and idle counter |
| 2 | Bluetooth | reread keymap record; UI channel = settings byte 0; post `CST 1 (6/7/8)` for byte 0 = 1/2/3 (anything else → 6) |
| 3 | USB/OFF | connecting = 0, post `CST 1 (0)` → `link_switch_channel(0)` (disconnect, advertising off) |
| 0 | — | ignored (mode stays) |

The 1 = 2.4G assignment is now firm: raw 1 leads to link channel 5, the only reconnect path that sets the 2.4G
access-address scheme. Mode 3 is the wired position; earlier notes call it OFF/wired. Whether that position cuts battery
power in hardware is **unknown**; if it doesn't, nothing powers the keyboard off there (§5.2).

### 2.2 Two channel numberings

```
UI channel (0x7577, settings byte 0)     link channel (0x76B4, VM 0x1C)
  1 BT1  ── Fn+1 hold → pair ──────────►   2  (BT1 pair)   ── encrypted ──► 6 (BT1 reconnect)
  2 BT2  ── Fn+2 hold → pair ──────────►   3  (BT2 pair)   ── encrypted ──► 7
  3 BT3  ── (no key found) ────────────►   4  (BT3 pair)   ── encrypted ──► 8
  4 2.4G ── Fn+3 hold → pair ──────────►   1  (2.4G pair)  ── encrypted ──► 5 (2.4G reconnect)
  short press / switch / boot ─────────►   5..8 (reconnect from saved data)       0 = stop (USB mode)
```

`CST 1 (n)` (`kb_app_event_handler` `0x1E1CFCA`) maps n = 1..8 to `link_switch_channel(n)` and sets the
connecting channel and blink period (0x78 for 1–4, 0x3C for 5–8). This answers open question 16.

### 2.3 Fn channel keys [static, `kb_process_keys` `0x1E1A420`]

- **Short press** (flag bits in `g_link_key_flags` `0x75B0`, only in the matching mode): bit0/1/2 → UI channel 1/2/3 in
  BT mode, bit3 → 4 in 2.4G mode. Each sends `bat_report_level(0)`, `hid_send_all_released`, sets the UI channel and
  settings byte 0, `g_link_report_holdoff = 500`, blink 0x3C. When the hold-off reaches 0 the ISR schedules
  `link_reconnect_bt1/bt2/bt3/24g_cb` after 10 ms → `link_switch_channel(6/7/8/5)` + save settings (item 3). Which key
  sets bit2 (BT3) was not found ([../data-tables.md](../data-tables.md) §1).
- **Hold** (> 2,000 key-scan passes): blink 0x78, then `sys_timeout_add(link_pair_bt1/bt2/24g_and_save, 100 ms)` →
  `link_switch_channel(2/3/1)` + save settings.
- SDK `KEY` events (`0x4B455900`, value 5/event 2 → pair cycle 2,3,4,1; value 0/event 2 → reconnect cycle 6,7,8,5) are
  handled, but no source of these events was found in the app (`sys_key_event_enable` is called) [static, probably unused].

### 2.4 `link_switch_channel` `0x1E18E18` [static]

```mermaid
flowchart TD
  A[set g_link_switching=1, g_link_channel=n] --> B[link_disconnect_current: HCI disconnect 0x13]
  B --> C[wait until g_link_conn_handle==0, 1 OS tick per loop]
  C --> D[proto_mode=1&lt;&lt;0, access-addr base 0, 24g_active=0, secured=0, reconnect_mode=0, adv off]
  D --> E{n}
  E -->|1 2.4G pair| F[proto_mode=1&lt;&lt;1, base 0x21, 24g_active=1, name 'wireless', delete bonds of old VM 0xD addr, new random addr → VM 0xD, clear bond record]
  E -->|2/3/4 BT pair| G[delete bonds of old VM 0xE/0xF/0x10 addr, new random addr → that item, SM IRK = 16 bytes from the channel address buffer sm_test_set_irk, name 'Lenovo GK10 Lite', adv data, adv on]
  E -->|5 2.4G reconnect| H[proto_mode 2, base 0x21, 24g_active=1, reconnect_mode=1, name 'wireless', bond record from VM 0xC, addr from VM 0xD]
  E -->|6/7/8 BT reconnect| I[reconnect_mode=1, bond record from VM 9/0xA/0xB, addr from VM 0xE/0xF/0x10, SM IRK via sm_test_set_irk, name 'Lenovo GK10 Lite']
  E -->|0| J[nothing more]
  F --> K[set local addr, build adv data, adv on]
  H --> K
  I --> K
  G --> L[write VM 0xE/0xF/0x10]
  K --> M{n != 0}
  L --> M
  J --> M
  M -->|yes| N[link_channel_vm_sync 1: VM 0x1C = 0x3AA3, n, bond flags]
  M --> O[g_link_switching=0]
  N --> O
```

The local address is written to `le_param.public_address` (used as a public address). Every new pairing therefore
gives the host a new device identity on that channel; reconnect reuses the stored one.

## 3. Connection state machine (BLE and 2.4G)

```mermaid
stateDiagram-v2
  [*] --> Boot
  Boot --> Advertising: CON 3 (btstack up) → link_switch_channel(VM 0x1C channel); also CST 1 from the switch
  Advertising --> Connected: LE conn complete → link_ble_event_cb(1)
  Connected --> Secured: HCI encryption change → link_ble_event_cb(5) → BLE 0xF1
  Secured --> Advertising: disconnect (HCI 5) → event 2, adv re-enabled
  Connected --> Advertising: disconnect
  Advertising --> PowerOff: window expired (60k ticks pairing / 120k ticks reconnect) → sleep timer 200 ms
  Advertising --> Stopped: link_switch_channel(0) (USB mode)
  Secured --> PowerOff: sleep timer expiry (§5)
```

Event path: the controller/host stack calls `ble_hci_event_handler` `0x1E15394` (HCI 5 disconnect, 8 encryption
change, LE meta 0x3E sub 1/3/7/0xC, 0x77 L2CAP param-update response, ATT 0xB5–0xB7) and `ble_sm_event_handler`
`0x1E14FBC`; both forward through `ble_app_event_notify` to the app callback `link_ble_event_cb` `0x1E20B34`
(registered in the GATT config `0x1E25C48`: read cb `0x1E2076C`, write cb `0x1E209FE`, event cb `0x1E20B34`).

| `link_ble_event_cb` event | From | Action |
|---|---|---|
| 1 connected | LE conn complete, status 0 | store handle, peer (7 B) → `0x784E`; blink 0; reconnect_mode = 1; show link status; in 2.4G `g_bat_report_delay = 1000` ticks (→ unsolicited `0E` once); if the connection has latency: `BLE_CMD_LATENCY_HOLD_CNT(handle, 20)` |
| 2 disconnected | HCI 5 | if not pairing: blink 0x3C (reconnecting), restore connecting channel; handle 0; reconnect_mode = 1; secured = 0; rebuild adv data (flags only); reason 0x08 (supervision timeout) and bonded → bond retry count = 2. The stack side re-enables advertising at once (`ble_adv_reenable_if_configured`) |
| 4 pairing request | SM 0xD0/0xD2/0xD4 | first-pair flag = 1, bond peer = request address, clear bonded bits; post `BLE 0xF0` |
| 5 encryption change | HCI 8 | if fresh pairing (`g_ble_pair_status` 0x0F, set by SM 0xDF success): save the peer as bonded (VM 1) and **force CCCDs on** for handles `0x28 0x2C 0x33 0x37 0x3B 0x3F 0x4F 0x22` (all HID inputs + battery) so reports flow before the host subscribes; post `CMM 2`. Else (re-encryption): bonded = 1, VM 1. Then post `BLE 0xF1` |
| 0x31 | LE conn complete status 0x3C (directed-adv timeout) | decrement the bond retry count, rebuild adv data. Advertising type is always ADV_IND, so this should never fire [static] |
| 0x40 | stack state change | `ble_set_state_and_notify` → posts `BLE <state>` when the state changes |

App side (`kb_app_event_handler`, `BLE` = `0x424C4500`):

| `BLE` value | Meaning (SDK `ble_state_e`) | Action |
|---|---|---|
| 3 | `BLE_ST_CONNECT` | g_link_switching = 0, pair-event count = 1, write VM (`0x7571`+0x2B) = link channel |
| 4 | `BLE_ST_SEND_DISCONN` | pair-event count = 0 |
| 0xF0 | `BLE_PRIV_MSG_PAIR_CONFIRM` | count++ |
| 0xF1 | `BLE_PRIV_PAIR_ENCRYPTION_CHANGE` | secured = 1, count++; link channel 1→5 (bond flags \|= 4), 2/3/4→6/7/8 (flags = 2); VM `0x1C`; if count == 3: `link_save_peer_bond` → 2.4G: VM `0xC`; BT1: VM 9; BT2: VM `0xA`. **BT3 (channel 8) is never saved to VM `0xB`**, although reconnect 8 reads it [static, `0x1E19362`; effect unknown — the stack's own bond DB still holds the keys] |

Other events: `CON` (`bt_post_con_status_event`): 3 = btstack task started (boot path: `link_ble_link_reset`
names "ble 5.0_1" and switches the ATT DB, `g_link_adv_slow = 1`, load VM `0x1C`, `link_switch_channel(saved)`);
4 = btstack shut down; 5/8/0x33 from vendor HCI events 0xF9/0xF7/0xF6 (ignored). The app's `CON` 6/7 branch
(save the peer to VM 6/7/8 and `0x7571`+0x22/+0x2B) has **no poster** — dead code [static]. `CMM 4` would delete
the sleep timer but only `CMM 2` is ever posted — dead code [static]. `HCI 0xFE` with test flag → reset.

## 4. Radio links

### 4.1 Bluetooth LE advertising [static]

Built by `link_ble_build_adv_data` `0x1E18B88` into the adv parameter block `0x7A6C` (pointer `g_ble_adv_cfg`
`0x7ADC`), sent by `ble_adv_set_enable` `0x1E15118` as `BLE_CMD_ADV_PARAM_EXT`, `ADV_DATA`, `RSP_DATA`, `ADV_ENABLE`.

| Field | New pairing (reconnect_mode 0) | Reconnect (1) |
|---|---|---|
| Adv data | `02 01 06` · `03 03 12 18` (HID) · `03 19 C1 03` (keyboard) · `<len> 09 <name>` | `02 01 06` only |
| Name | "Lenovo GK10 Lite" (BT) / "wireless" (2.4G), written to `0x4322` | — |
| Scan response | empty (name goes there only if adv data would exceed 31 B) | empty |
| Type / channels | ADV_IND (`0x7A78` = `0x0701`: enabled, type 0, map 37/38/39) | same |
| Interval | `0x20` = 20 ms before the boot `CON 3`, then `0x3C` = **37.5 ms** (`g_link_adv_slow` never cleared) | same |
| Filter / peer | 0, direct address zeroed | same |

Advertising is allowed only in stack states 1/2/5 (init, idle, disconnected) and if a connection slot is free.
The controller supports high-duty directed advertising (1.28 s timeout) but the app never selects it.

### 4.2 2.4G dongle link: keyboard side [static unless marked]

The 2.4G mode is the same LE stack with a private access address and changed controller timing. The keyboard is the
advertiser/peripheral, the dongle (`1A2C:8FFF`, firmware never read) the central.

- **Pairing** (link channel 1): new random 6-byte address (VM `0xD`), bonds of the previous 2.4G address deleted,
  name "wireless", full advertising data. The dongle connects and pairs with legacy Just Works (§4.5). After `BLE 0xF1`
  the channel becomes 5 (VM `0x1C`, bond flags bit2) and the dongle's address is saved to VM `0xC` (7 B).
- **Reconnect** (link channel 5): same address (VM `0xD`), flags-only advertising, bond record from VM `0xC`.
- **Access address**: `btctl_ll_link_create` `0x1E03DB8` writes the advertising-channel access address. With
  `0x3968` = 0 it is the BLE value `0x8E89BED6` (BDADDR0 = `0xBED6`, BDADDR1 = `0x8E89`). With base 0x21:
  v = 0x21 + 0xD605 = `0xD626`; BDADDR0 = v >> 16 = `0x0000`, BDADDR1 = v = `0xD626` → **`0xD6260000`**
  [static from the instructions at `0x1E03DF0`–`0x1E03E1A`; register-half order taken from the default path].
  CRC init stays `0x555555`. A standard BLE scanner therefore cannot see 2.4G advertising.
- **Connection**: access address, CRC init, channel map and hop increment come from the dongle's CONNECT_IND
  (`__set_channel_map`, hop = byte 0x15 & 0x1F → channel selection #1) [static, `0x1E0363E` case].
  Interval = interval field × 1,250 µs in the connect path; window widening (`btctl_ll_calc_window_widening`) and
  LL_CONNECTION_UPDATE use **625 µs** units when `g_link_24g_active`; the host-side parameter range has a minimum
  interval of 1 in 2.4G (BLE: 6) (`hci_init`), and the L2CAP update-request check `l2cap_connection_update_request_just`
  `0x1E232CE` accepts min ≥ 2 in 2.4G (BLE: ≥ 6). So the dongle can probably run intervals below 7.5 ms
  [hypothesis; the dongle's actual interval is unknown].
- **Other controller differences in 2.4G** (meaning not decoded): `FORMAT |= 2`, `INTFRAME |= 8` (and `|1` in the
  connected state, `0x800/0x100` fields after the first event); the More-Data bit is cleared on every TX PDU;
  bb-event thresholds 200/5 instead of 2000/100; PHY-update instant +16 instead of +6; one adv-start parameter forced
  to 1; proto mode `0x02` selects anchor = winsize×1.25 ms + 2.5 ms and window offset 5.

### 4.3 2.4G packets [static]

Everything the keyboard sends in 2.4G mode is a **20-byte ATT notification on handle `0x0032`** (HID report index 3),
gated by `g_link_report_holdoff == 0`:

| Packet | Byte 0 | Bytes 1–19 | When |
|---|---|---|---|
| Key packet | `0x05` keys / `0x09` consumer (bits ORed into `g_kb_24g_packet` `0x78FC`) | 1–17 = key state block `0x78FD–0x790D` (key bitmap, Fn byte `0x7909`, media/consumer bits `0x790B–0x790D`), 18 = pad `0x790E` (0), 19 = 8-bit additive checksum `0x790F` (pad excluded) | on a key-state change, only while connected, not connecting/blinking, **only after encryption** (`g_link_ble_secured`), and not while `g_bat_low_flag` |
| All released | `0x0D`, rest 0 | | `hid_send_all_released` (channel switch, low battery) |
| Status `0E` | `AA` | `55 CC 33 0E <level> <01 gauge step or request / 00 channel switch>` + zeros | `bat_report_level` (gauge steps, request `0E`, 1,000 ticks after a 2.4G connect) |

Into the keyboard: the dongle writes `AA 55 CC 33 …` to handle `0x004C` (AE41), caught by
`ble_acl_rx_vendor_intercept` in the controller ([../protocol-spec.md](../protocol-spec.md) §2.2–2.3).

### 4.4 Connection parameters [static]

- GAP Peripheral Preferred Connection Parameters (`0x1E26040`, first tuple): 7.5–11.25 ms, latency 100, timeout 3 s.
- The two other tuples (15 ms/30/3 s; 7.5–15 ms/30/4 s) are only reachable through the param-update retry logic in
  `ble_hci_event_handler`; its table pointer `0x7AE8` and pending handle `0x7AEE` are never set, so the keyboard never
  requests an update itself [static, no writer found].
- Slave latency is suspended for 20 connection events after connecting and 3 after each ATT write
  (`BLE_CMD_LATENCY_HOLD_CNT`).
- Disconnects from the keyboard use reason 0x13.

### 4.5 Security and bonds [static]

- SM config `0x1E25C54` = `30 05 07 10`: IO capability 3 **NoInputNoOutput**, auth-req `0x05` (bonding + MITM),
  key size 7–16. `sm_set_authentication_requirements` clears the Secure Connections bit → **legacy pairing only**.
- With NoInputNoOutput the method is always Just Works: SM 0xD0 is auto-confirmed (`sm_just_works_confirm`). The
  passkey-input handler (0xD4 → fixed passkey **123456**, `ble_sm_default_passkey`) is unreachable in practice
  (answers open question 17).
- Bond storage: btstack bond DB, max 10, index syscfg `0x75` (14 B) + records `0x76`–`0x7F` (59 B); SMP ER/IR seed
  syscfg `0x6D` (34 B, magic `0x55A1`, random at first boot). App records: VM 1 (last bonded peer, 14 B),
  VM 9/`0xA`/`0xB` (BT1/2/3 peer, 7 B), `0xC` (2.4G peer, 7 B), `0xD` (2.4G own address), `0xE`/`0xF`/`0x10`
  (BT1/2/3 own address), `0x1C` (link channel + flags, magic `0x3AA3`), `0x7571`+0x1E (base BT address, random at
  first boot; `0x7571` is 0 in `.bss`, so items `0x1E`, `0x2B`), VM 6/7/8 written only by the dead `CON` 6/7 path.
- On every new pairing of a channel, bonds that belong to that channel's previous address are deleted
  (`smp_bonddb_delete_matching`).

### 4.6 Reconnection summary

After a drop the stack re-advertises at once (flags only, 37.5 ms) under the channel's stored address and waits for
the bonded host/dongle; after 120,000 ticks (≈ 2–2.7 min) without a connection the keyboard powers off (§5).
At boot the `CON 3` path and the switch debounce both start the reconnect for the saved channel.

## 5. Idle, sleep, power-off and wake

### 5.1 Levels (`pwr_set_sleep_level` `0x1E17F0E`, vendor command `0C`, settings +0x15)

| Level | Lights-off threshold (ticks, `0x1E25F64`) | ≈ time | Power-off timer (ms, `0x1E25F74`) |
|---|---|---|---|
| 1 (factory default; also invalid) | 120,000 | 2–2.7 min | 900,000 = 15 min |
| 2 | 843,000 | 14–19 min | 1,800,000 = 30 min |
| 3 | 1,800,000 | 30–40 min | 3,600,000 = 60 min |
| 4 | 360,000,000 | 100–133 h | 360,000,000 = 100 h |

The Lenovo UI sends 0..3, so its "5 min" (0) is rejected ([../protocol-spec.md](../protocol-spec.md) §9c).

### 5.2 State machine [static]

```mermaid
stateDiagram-v2
  Active --> LightsOff: idle counter ≥ threshold (ticks)
  LightsOff --> Active: key / knob / host LED write (bit7=0) / F0-F6 frame / USB resume
  Active --> PowerOffPending: sleep timer (ms) expires
  LightsOff --> PowerOffPending: sleep timer expires
  Active --> PowerOffPending: pairing 60k ticks / reconnect 120k ticks without connection → idle=threshold, timer=200 ms
  PowerOffPending --> SoftOff: pwr_sleep_timeout_cb, +300 ms RAM routine
  SoftOff --> Boot: wake edge on a matrix row (chip restarts)
```

- **Active**: the tick ISR runs effects and the status display; tickless light sleep happens between events.
- **Activity** (resets idle counter to 0 *and* restarts the sleep timer): any key press (`kb_app_event_handler` CST 2),
  knob step, key-report change in `kb_process_keys`. Only the idle counter: `F0`/`F6` frames, USB resume (1,000 SOFs
  after suspend). Host LED output report (handle `0x2F`): bit7 set forces lights off, else idle = 0.
- **LightsOff** (idle ≥ threshold, or `g_bat_low_flag`): status word `0x10000` set / `0x40000` cleared, RGB output stops.
- **USB mode (3)**: every tick the ISR restarts the sleep timer, so the keyboard **never powers off in mode 3**; while the
  host is active (not suspended, configured) the idle counter is pinned at threshold − 10,000, so lights go off about
  10,000 ticks (≈ 10–13 s) after the host suspends. If mode 3 is used on battery without a cable, nothing powers it off
  (unless the switch cuts power in hardware: unknown).
- Each battery event restarts the sleep timer in USB mode; the end of the battery hold-off (1,000 ticks after boot)
  restarts it in every mode.

### 5.3 `pwr_sleep_timeout_cb` `0x1E1E26C`

`g_link_switching = 1`; `link_ble_adv_enable(0)` ×3 (adv off; disconnects with 0x13 if connected); frees the multi-ATT
buffer (`BLE_CMD_MULTI_ATT_SEND_INIT`); `btstack_shutdown` (stack exit, controller stop, posts `CON 4`, kills the task);
`sys_timeout_add(0x1620, 300 ms)` → the RAM routine.

### 5.4 RAM power-off routine `0x2001620` (data alias `0x1620`) [static, objdump file `0x29D1C`]

A function in the Ghidra project since the 2026-12-05 rebuild: `pwr_soft_poweroff_ram` (it follows
`spi_flash_port_unmount`), with its helper `pwr_soft_poweroff_prepare` `0x1E21CDC`; both are seeded in
`scripts/seeds.txt` and named in `naming/overrides.tsv`. Sequence:

1. `b[0x75D7] = 0` (retry counter), `local_irq_disable`, `csync`.
2. Call **`pwr_soft_poweroff_prepare`** `0x1E21CDC` (Ghidra used to fold it into the tail of `wdt_isr`): SDK-style
   soft-power-off prepare [hypothesis on SDK identity: `power_set_soft_poweroff`]: `power_set_mode`, `low_power_hdl.hw.soft_poweroff_enter`
   = `board_set_soft_poweroff` (parks all GPIO, turns the USB PHY/IO off, PB11 to input), programs P33 LRC/RTC timing
   (regs 0x48–0x4F, 0x40–0x47), re-applies the wake configuration `__hw_wakeup_port_init(*0x778C = 0x1E26250)`, clears
   charger bits (P33 0x1A bit0/1), reads pending wake sources, ends with `P33_CON_SET(5, 4, 2, …)`.
3. If P33 0xA1 bits 0 and 3 are set and (bit1 xor bit5) → P33 0xA0 |= 0x10.
4. Clears peripheral registers (`0x1E1900`… 244 B, USB, ports `0x1E50xx`), waits for the SFC to go idle, disables the
   SFC, `spi_flash_port_unmount`, parks the flash pins, clears P33 0xAF/0x92 (wake pendings), sets the power-down bits
   (`0x1E3E00 |= 0x10`, `0x1E0000 |= 4`).
5. If execution continues, retry from the park step; after 101 tries also set P33 0xA0 |= 0x10. It never returns.

### 5.5 Wake sources [static]

Wake parameter table `0x1E26250` (pointer kept at `0x778C`, set in `sys_app_main`): 8 port slots, no analog slots.

| Slot | Pin | Config `{pull-en, edge, attr, gpio, filter}` |
|---|---|---|
| 0–7 | PB11, PB10, PB9, PB8, PB7, PB6, PB5, PB4 (`0x1B`…`0x14`) = the 8 **matrix rows** | `01 00 02 <gpio> 01` (pull enabled, edge 0 = rising [hypothesis on the edge encoding], filter 1) |

So a key press wakes the keyboard; the wake is a restart, the waking key is not sent. The mode switch (PR1/PB3) and
knob (PR0/PB2) are not wake sources. `__hw_wakeup_source` also handles LDO5V (cable) and charge-full P33 wake bits
(`chg_ldo5v_detect_start`, `chg_full_check_start`); whether plugging the cable wakes from soft-off is **unknown**.

`wakeup_irq_handler` (IRQ 10) handles the same P33 pendings while running. After a wake the full boot runs (§4.6).

## 6. USB attach/detach and charging interplay [static]

- The mode switch alone chooses the transport (`g_link_mode`). With the cable in during 2.4G/BT the keyboard keeps
  sending wirelessly and only charges; USB vendor OUT commands are still accepted ([../protocol-spec.md](../protocol-spec.md) §2.2).
- Charger events (`CHG` = `0x43484700`, from `chg_ldo5v_detect_cb` `0x1E12B1A`, debounced 50 passes in / ~20 out):
  **4 = cable in** → `g_bat_charge_dir = 1`, indicator 1, low flag cleared, full-hold count 1,300 → 1,235;
  **5 = cable out** → `g_link_usb_configured = 0`, `g_bat_charge_dir = 0`; 3 = keep (ignored); **2 = charge full**
  (from `chg_full_detect_cb`) is **not handled** by the app; 0 → `power_set_mode(0)`.
- USB enumeration sets `g_link_usb_configured`; `usb_otg_detect_timer_cb` runs the attach state machine.
- In mode 3, every 16th battery event polls the bus state: suspended + charging three times → `configured = 0`, idle =
  threshold (lights off). A key press during suspend calls `usb_request_remote_wakeup`.
- `0E` goes to USB only when `g_link_mode == 3` and configured; in 2.4G as §4.3; in BT nowhere.

## 7. Battery gauge (original firmware) [static]

Owner of the gauge facts: [power-battery.md](power-battery.md). Event timing in brief:

### 7.1 Sampling

- The ISR posts `CST 4` once every 51 ticks (counter > 50), or every 2 ticks while the fast-sample count
  (`0x4414`, `.data` = 500) lasts. The producer starts after a hold-off (`0x4412`, `.data` = 1,000 ticks).
- Each `CST 4` reads `adc_get_voltage(0xB)` (PC6); 100 samples are summed, the 101st event computes
  avg = sum/100 + 40 and the target from the level table (≤ 999 → 71 % and "critical"; < 2,084 → 10 %).
- A sample < 1,000 sets `g_bat_charge_dir = 1` (treated as charging).

### 7.2 Smoothing

Level moves 1 % per 36 averages towards the target, **down only while discharging, up only while charging**
(charge_dir is cleared only by `CHG 5`). After a direction change the first average only clears the latch
`0x76DC`. Each step writes VM item 4 and sends `bat_report_level(1)`; every average without a step sends
`bat_ble_notify_level` (BT) or `bat_report_level(1)`. `bat_report_level` rounds the level to 10 % steps and
**writes it back** (the 90 % bug, [../cases/battery-stuck-at-90.md](../cases/battery-stuck-at-90.md)).

### 7.3 Low-battery cut-off

While discharging, a sample ≤ 2,025 increments a counter (reset by any higher sample); at the 101st consecutive
low sample `hid_send_all_released` and `g_bat_low_flag = 1`. While set, **no key reports are built at all** and
the RGB/status lights are off; it clears after 51 consecutive samples ≥ 2,158 or on `CHG 4`.
Charge indicator (`bat_update_charge_indicator`, every 13th sample): 1 charging, 0 full (after 1,300 updates at
100 %), 2 low (< 21 % discharging, blinking).

### 7.4 What the later fix changed

Unknown. The installed image was not re-read after 2026-10-24; see [../cases/battery-discharge.md](../cases/battery-discharge.md).

## 8. Findings worth acting on

- BT3 never stores its peer record (VM `0xB`) [static].
- `CON` 6/7 and `CMM` 4 handlers are dead code; directed-advertising retry logic is dead [static].
- No power-off in USB mode on battery (if the switch doesn't cut power) [static + unknown hardware].
- Low battery silently stops typing until 51 good samples or a cable [static].
- 2.4G advertising uses access address `0xD6260000` (register-order caveat above) [static].
- ~~Missing function starts `0x1E21CDC`, `0x2001620`~~: seeded 2026-12-05, now `pwr_soft_poweroff_prepare` /
  `pwr_soft_poweroff_ram` (§5.4).
