# System runtime and Bluetooth stack layout

Status: [static] 2026-12-04 decompile, names as of 2026-12-05 (`naming/names.tsv`). Updated 2026-12-05. Overview of tasks/IRQs: [../firmware-map.md](../firmware-map.md).

## Runtime

- **FreeRTOS** kernel running from RAM (`0x2001C8A`–`0x20038F0`, ~45 `os_*` functions) with JieLi extensions:
  named task queues (`os_taskq_post_type`, `os_taskq_pend`), 12-char task-name lookup, per-task message list
  `0xAA3C`. Globals: `CurrentTCB` `0x3F3C`, `xTickCount` `0x3F58`, ready lists `0xAA44`.
- Task stacks are paged: 128-byte pages (table `0xAD04`, bitmap `0xAC24`, register `0x100300`) remapped on every
  task switch, with a `0x5A5A5A5A` stack canary (`sys_mmu_pages_*`, `os_task_switch_stack_remap_dbus`).
- Interrupt lock: `local_irq_disable` / `local_irq_enable` (RAM bodies `0x2001C54` / `0x2001C70`, SDK names; flash-side
  aliases `irq_critical_enter_thunk1/2`, `irq_critical_exit_flash_copy1/2`) set priority mask `q32DSP_IPMASK` `0x10F1A8`
  to 6, nesting counter `irq_lock_cnt` `0x73E8`. `request_irq(index, prio, handler)` `0x1E0E3D4`.
- Heap: `malloc` `0x1E1154C`, `free`, `zalloc` `0x1E11682` on `os_heap_*` (blocks tagged `0x6968`, 128-byte MMU pages).
- Timers: `sys_timer_add` / `__sys_timer_del` (systimer task), `usr_timer_*` (IRQ 5). Events: `sys_event_notify`; type-0x10
  events carry ASCII tags `'FLA'`, `'CST'`, `'OTG'`, `'BLE'`, `'CMM'`.
- libc via boot-ROM stubs (`memcpy`=`memmove` share one ROM body); soft-float `__adddf3`…, `__udivdi3`;
  `CRC16` (hardware CRC `0x1E3500`); `lib_cbuf_*` ring buffer; `__vsprintf` (packet format strings like "1H222").
- Clocks: `clk_early_init` (24 MHz at boot), `clk_set`.
- No printf/log, but a debug UART remains: `sputchar` `0x1E21B26` (writes `JL_UART0_BUF` `0x1E200C`), `sput_u32hex`;
  only the wake-up code calls it.
- Error paths reset the chip: `0x1E24064`, `0x1E24068`, `0x1E2446C`, `0x1E244EC`, `0x1E244F0`, `0x1E24592` are 4-byte
  `goto p33_soft_reset` stubs (the first two named `sys_cpu_reset_thunk1/2`, 12 and 10 callers on null/bounds checks;
  Ghidra shows the other four as `p33_soft_reset` thunks). `p33_soft_reset` (RAM `0x200010A`, SDK byte-exact) sets the
  PMU soft-reset bit. The earlier "misnamed panic handlers?" question is settled ([../dead-ends.md](../dead-ends.md)).

## Anti-clone checks [static, 2026-12-04 — important for mods]

- `_mkey_check` `0x1E24820` (late initcall, once after 8 s): would validate a "JKYS" block (`0x53594B4A`) located via
  `puk` (`0x440C`), but `puk` holds the "verified" sentinel `0xF36C3698` (SDK default), so it passes at once
  [corrected 2026-12-05].
- `otp_api_verify` `0x1E24A1E` (80 s usr timer): re-reads the flash UID once in the first ~160 s and compares it with
  the driver's cached copy `0x7B3C`; its security-register (cmd 0x48) path is only taken when a TRNG word is 0 or
  `0xFFFF` [corrected 2026-12-05].
- On failure they **silently fill the interrupt vector table at `0x2BF00` with random values**, so the firmware breaks
  without an error. Neither reads code, so in-place patches don't trip them; the real anti-clone barrier is the chip
  key `8947`. Details: [../patching-guide.md](../patching-guide.md#2-anti-clone-checks).

## Bluetooth (BLE only; 2.4G dongle mode reuses the radio)

- Controller (`btctl_*`, task "btctrler" + "link_layer"): link context `bb_hdl` `0xA4D0` (0x143C bytes,
  IRQs 0x27/0x26); baseband anchor registers via `0x1C801C/20/24` (`__get_ble_anchor_con_01e032e0` / `__set_ble_anchor_con`, SDK `RF_ble.c`), MMIO `0x1C80xx`,
  `0x1CFC6x`; `btctl_ll_link_create` (access address `0x8E89BED6`, CRC init `0x555555`), `btctl_ll_link_ioctl`
  (24 cases), advertising (`btctl_adv_*`, `btctl_ll_build_adv_pdu`), LLCP engine (`btctl_llcp_*`), encryption
  (AES-CCM `btctl_ll_pdu_encrypt` / `ble_hw_decrypt`, session key AES(LTK, SKD)), privacy
  (`irk_enc`, `btctl_rpa_generate`), TRNG `0x1E3B00`, channel selection #1 after sleep.
  `btctl_rf_power_on_calibrate` `0x1E0167E` (VCO band search; calibration in syscfg item 0x5D).
- **2.4G mode** uses its own advertising access address: when `0x3968` ≠ 0 (0x21 on link channels 1 and 5, the
  2.4G pair/reconnect) `btctl_ll_link_create` writes `0xD6260000` (from `0x21 + 0xD605`) instead of `0x8E89BED6`;
  `g_btctl_ll_proto_mode` `0x3EF0` (0x02 in 2.4G) and `g_link_24g_active` switch timing paths [static]. Details:
  [link-and-power.md](link-and-power.md) §4.2.
- HCI: H4 transport (`hci_h4_recv_from_host`, `hci_h4_send_to_host`), controller command switch
  `btctl_hci_cmd_handler` `0x1E07AF4`, LE meta events `__hci_emit_le_meta_event`, host-side wrappers
  `hci_cmd_le_*`.
- Host (task "btstack" `0x1E0A526`) is JieLi's port of **btstack** (L2CAP signalling format table `0x1E087E4`,
  SMP IO-capability matrix `0x1E0B588`, event codes match). Entry for app commands: `ble_user_cmd_prepare`
  `0x1E08C44` → `ble_user_cmd_handler` `0x1E0AF32` (in the btstack task). `hci_event_handler` `0x1E0A200`,
  `l2cap_packet_handler` `0x1E09FCE` (CID 4 ATT, 5 signalling, 6 SMP), `hci_transport_to_host` `0x1E0B3BE`
  (messages 0x400001/0x400002 to the btstack queue), `btstack_shutdown` `0x1E093C6` (sleep path).
- SMP: **legacy pairing only** (`sm_set_authentication_requirements` clears the Secure Connections bit); key sizes 7–16; keys
  seeded from syscfg 0x6D (magic 0x55A1); bond store max 10 bonds, records 0x3B bytes at syscfg 0x76+i,
  index at 0x75 (`smp_bonddb_*`).
- Classic-BT SAFER+/E1 crypto exists (`0x1E080F4`–`0x1E08562`) but its only user is RCSP code
  (`rcsp_auth_encrypt` `0x1E15DCC`, key `0x4466`): RCSP's own challenge/response authentication [hypothesis on the scheme].
- BD address derived from data at `0x4380` plus its CRC16 (`lib_make_ble_address`).
- Crypto: hardware AES at `0x1E4300` (`aes128_start`, `ccm_memory_v2`).
