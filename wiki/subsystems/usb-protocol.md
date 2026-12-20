# USB, vendor protocol, settings storage, BLE GATT

Status: [static] 2026-12-04 decompile, consistent with `research/firmware-mods-20261024/controls.md`,
`keyboard-research.md` (protocol from the Lenovo Aurora app). Updated 2026-12-05.

## USB

- IDs: keyboard `1A2C:B001`, dongle `1A2C:8FFF` (see [../device-and-access.md](../device-and-access.md)).
- `usb_isr` `0x1E148EC`, `usb_irq_entry` `0x1E14F38` (EP0 control state machine); `usb_otg_init`,
  `usb_otg_detect_timer_cb` (cable detect on `0x1E1800`/`0x1E5100`).
- Config descriptor built by `usb_build_config_desc` `0x1E1482E` from builders `g_usb_config_desc_builders`
  `0x797C`: vendor HID (usage page FF02, EP 0x84/0x04, 64-byte), boot keyboard (EP 0x81), composite
  (EP 0x83, report IDs 1,2,3,4,6). Vendor report descriptor at `0x1E26110`.
- `hid_kbd_set_report_rx` stores host LED bits → `0x75BD` (shown on the display).

## Vendor protocol (`AA 55 CC 33`)

- USB intake: `hid_vendor_rx_data` `0x1E140EE` (EP4 OUT). Recognises three headers:
  - `AA 55 CC 33 <cmd> …`: command byte → `0x7592`, payload → `0x7B04`, then `proto_cmd_ingest` `0x1E14078`.
  - `FF EE DD CC`: calls `sys_reboot_to_usb_download` (RAM code `0x2000120`): writes the boot-ROM magic
    "usb" via `rom_nvram_set_boot_state(2)` (names: [../boot-and-recovery.md](../boot-and-recovery.md) §1) and soft-resets → **ROM download mode from a HID command**.
    This is how the firmware was dumped and patched [device, 2026-10-20]. See [../device-and-access.md](../device-and-access.md).
  - `FE DC BA 98 24 <n>`: n = 0..39 tears down the Bluetooth link layer and starts a continuous-carrier TX test
    (`btctl_le_test_cmd` `0x1E13CC0`); n = `99` resets [static]. Details: [../protocol-spec.md](../protocol-spec.md) §3.3.
- Wireless intake: `ble_acl_rx_vendor_intercept` `0x1E06C00` catches `AA 55 CC 33` in the LE controller's receive path
  (LE link 0x50, CID 4, **ATT handle 0x4C = AE41**) before the host stack; used by the 2.4G dongle and by Bluetooth.
  The GATT write callback does no dispatch. Full byte-level reference: [../protocol-spec.md](../protocol-spec.md).
- `proto_cmd_ingest`: F0/F6 lighting frames applied at once (see [lighting-display.md](lighting-display.md));
  everything else sets pending flag `0x7720` and is posted as app event 3 → the `case 3` switch inside
  `kb_app_event_handler` `0x1E1CFCA` (handlers mostly inline).
- Commands: 00–10 handled inline; separate functions for 08 factory reset (`proto_cmd_08_factory_reset`
  `0x1E1CE4E`), 0A (save palette to profile), 0C (sleep level), 0E (battery status). 06 = select/reload
  lighting profile; 07 = lighting settings; 0B = force lighting mode 0xE and save; 0D = debounce;
  0F clears 459 bytes; no case 09. Remap = 04; macro upload = 00/01/02; 03/05 only load into RAM (no reply).
- Replies: `hid_vendor_tx_data` `0x1E13234` (EP4, only after the host sent SET_IDLE to the vendor
  interface, flag `0x7870`; SET_IDLE also configures EP4 OUT, so nothing is received before it). In 2.4G mode the reply is a
  20-byte notification on HID report handle 0x32; in Bluetooth mode there is none. Battery reply fills only byte 5 (level) and byte 6 (3/0 USB, 1/0 wireless);
  the richer reply described in older notes is added by the **dongle**.

## Settings storage

- `syscfg_read` / `syscfg_write` `0x1E0F750` / `0x1E0F81E` (SDK, byte-exact) over the VM layer `cfg_vm_read/write` (`0x1E213D4` /
  `0x1E216B2`): records = 4-byte header (CRC16, id, length) + data, 128 ids, two flash areas (magics
  `0x55AAAA55`, `0xDDEEBB77`, `0xDDEEAA55`), defragmented to the spare area at 80% full.
- Items: 2 = lighting table (500 B), 3 = settings block `g_cfg_settings` `0x7A2A` (32 B: +0 saved channel,
  +0x14 debounce, +0x15 sleep, +0x16 Fn policy), 4 = battery (1 B), 5 = keymap (500 B), 0x5D = radio
  calibration (29 B), 0x6E = crystal frequency offset (±200).
- USERIF file pages (`mnt/sdfile/app/USERIF`, 4 KB): `cfg_userif_open`, `cfg_userif_page_read/write`;
  RAM page buffer `g_cfg_page_buf` `0x5318`. Holds macros and the three palettes (sector `0xC000`).
- Flash reads go through `norflash_read` / `doe` (16-bit LFSR XOR scrambling).

## BLE GATT

- `ble_att_read_callback` `0x1E2076C`: handle 0x03 device name, 0x0E "SHINETEK", 0x10 "hid_keyboard",
  0x21 battery level, 0x5F AE10 (4 static bytes in the original app; the installed app exports diagnostics,
  see [../cases/battery-discharge.md](../cases/battery-discharge.md)).
- `ble_att_write_callback` `0x1E209FE`: CCCDs, 0x2F HID output report (LEDs), 0x5F AE10 (original app:
  memcpy into a flash constant), 0x82/0x85 hooks.
- ATT server: `att_handle_request` `0x1E235AE` and helpers.

## RCSP (JieLi app protocol) and firmware update

- `rcsp_cmd_dispatch` `0x1E16246`, frames `FE DC BA … EF` (`rcsp_packet_enqueue`). Opcodes 0xE1–0xE8 =
  OTA update (0xE7 reboots). Update types: BLE 0x5A06, SPP 0x5A07, controller-triggered 0x5A05/0x5A09.
- **Update boot-parameter record** [static, 2026-12-05, single home]: `update_mode_api_v2` `0x1E1723A` builds a
  0x70-byte `UPDATA_PARM` (type, result `0x5A01`, magic `0x5441` 'AT', TLVs), stores CRC16 over the **78 bytes from
  `0x2FF8A`** in its first halfword, and copies all 0x70 bytes to RAM **`0x2FF88`** (`g_update_boot_param_crc`), then
  calls the jump handler (`update_close_modules_and_jump` etc.) into the loader. At every reset `reset_entry` calls
  `update_read_boot_param` `0x1E17D16`: if CRC16(`0x2FF8A`, 78) is non-zero and equals the halfword at `0x2FF88`, the
  flag at `0x2FF8C` (high half from `0x2FF8E`) goes to `g_update_boot_flag` `0x76AC` (else `0x5A00`), then it clears 80 bytes `0x2FF88`–`0x2FFD7`.
  uboot reads the same 80-byte record on an app-header failure ([../boot-and-recovery.md](../boot-and-recovery.md) §2 step 4).
  There is no `update_result_get`; `0x1E17BF6` lies inside `update_5a05_state_cb` `0x1E17BD0`.
- `update_task`, `single_bank_update_loop` handle files such as `ota.bin`, `usb_hid_ota.bin`, `ble_app_ota.bin`, `flash.bin`.
