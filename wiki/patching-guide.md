# Patching guide

Status: [static] offline analysis of 2026-12-05 (no device access), plus [device] facts from the October writes.
Updated 2026-12-05. Nothing here authorises a write: every flash write still needs the owner's explicit go-ahead for
that exact operation ([device-and-access.md](device-and-access.md#safety-rules)).

Sources: `firmware/GK10-Lite-98-app.bin`, `firmware/GK10-Lite-98-original-read1.bin`, last recorded install
`research/battery-discharge-20261024/diagnostic-ae10-wide-offline/install-host-offline/live-install512-20261024-01/post1.bin.partial`,
decoder `research/persistent-extraction-20261020/flash-decrypt-audit/inspect_raw_dump.py`, decompile outputs in
`research/full-decompile-20261204/output/` (`instructions.tsv` = JieLi objdump-verified listing), names in
`research/full-decompile-20261204/naming/names.tsv`, SDK `research/sdk-ac63/src-v2.4.0/` and its build
`research/full-decompile-20261204/sdkapp/v2.4.0/sdk.elf`, JieLi clang 4.0.1 / GNU ld 2.26 in
`tools/jieli-toolchain-linux/jieli-linux-toolchains-20260730.1/pi32v2/bin`, October audits in
`research/safe-flash-20261020/` (`APP-PAYLOAD-CRC-AUDIT.txt`, `bootloader-proof/recovery-analysis.txt`,
`sacrificial-nor-trial-offline/RESULT.txt`).

**Before any patch:** the installed firmware is not known (an unrecorded battery fix happened after 2026-10-24, see
[status.md](status.md)). Take two equal full readbacks first and build every patch from that readback, never from the
hashes on this page.

## 1. Image format and checksums

### Flash layout (512 KiB) [static, both dumps]

| Raw range | Content | Notes |
|---|---|---|
| `0x00000–0x0009F` | flash header + top directory (`uboot.boot`, `isd_config.ini`, `app_dir_head`, `key_mac`) | 32-byte entries, XOR-stream with key `0xFFFF`, CRC16 over bytes 2..31 |
| `0x000A0–0x02087` | `uboot.boot` (= official BR23 `uboot.boot`) | |
| `0x02088–0x0210F` | `isd_config.ini` key record (chip key `8947` derived from it) | |
| `0x02110–0x02FFF` | erased (`FF`), 3,824 B | below the XIP base; shares sector `0x2000` with the config record |
| `0x03000–0x300DF` | **app area**, 184,544 B, encrypted with chip key `8947` | `app_area_head` (hdr CRC `8825`, data CRC `F2A7`, entry `0x1E00120`), dir entries, `app.bin` at `0x3120` (183,340 B, CRC `68C1`, entry hdr CRC `4EC7`), `cfg_tool.bin` at `0x2FD4C` (916 B, CRC `549D`) |
| `0x300E0–0x30FDF` | erased (`FF`), 3,840 B | see §3 |
| `0x30FE0–0x30FFF` | opaque 32-byte trailer | last 16 B read by the app mount; preserve |
| VM | settings log | reserved range and banks in use: [device-and-access.md](device-and-access.md#reading-and-writing-firmware-summary); observed fill `0x31000–0x32332` (original) and `0x33000–0x345EC` (2026-10-24) |
| `0x6D000` / `0x6E000` | `BTIF` (10 B used) / `EXIF` (erased) | |
| `0x6F000–0x7EFFF` | `USERIF` (palettes/macros at `0x7B000`) | |
| `0x7F000–0x7FFFF` | `key_mac` (erased); `0x7FF00` flash-tail config slot (erased → firmware default `0x1E25CF8`) | `sys_flash_tail_cfg_get` `0x1E249B6` |

The app directory also declares `PRCT` = `0x0–0x31000` (protected firmware area).

### Encryption

Per 32-byte block at region offset `i` (from raw `0x3000`), plaintext is XORed with a CRC-16-CCITT LFSR stream seeded
`8947 ^ (i >> 2)` (`sfc()` in the decoder; re-encryption reproduces the raw region exactly). Consequences:

- A plaintext change `p→p'` changes the raw byte by the same XOR: `raw' = raw ^ p ^ p'`. A change can be written
  **without erase** only if every flipped raw bit goes 1→0 (`raw' & ~raw == 0`).
- XIP runtime address = raw − `0x3000` + `0x1E00000` (so `app.bin` offset + `0x1E00120`). The SFC decrypts on the fly;
  the app later opens an *unencrypted* window `[cpu_addr(flash_info+4), 0x1FFFFFF]` via `JL_SFCENC_UNENC_ADRL/H`
  (`0x1F030C`/`0x1F0308`, written at `0x1E16828`, ioctl `0x40045601` from `0x1E0EF70`) — the start is a directory entry
  offset, most likely VM (`0x31000`) [static / hypothesis for which entry].

### What checks the checksums

- **uboot** (byte-identical to the official one): top header CRC, each 32-byte directory entry CRC, and the
  `app_area_head` CRC over its bytes 2..31 (uboot `0x4D8A`/`0x4E62`). It does **not** scan `app.bin` or the area
  payload before jumping to `0x1E00120` [static, `bootloader-proof/recovery-analysis.txt`]. Bad metadata ⇒ OTA-record
  scan, then ROM state 3 = **UART** upgrade wait, not USB.
- **App startup**: no whole-image CRC found on the startup path; the only early CRC (`update_read_boot_param`
  `0x1E17D16`, called by `reset_entry`) checks the update boot-parameter record at RAM `0x2FF88`, not code
  ([subsystems/usb-protocol.md](subsystems/usb-protocol.md#rcsp-jieli-app-protocol-and-firmware-update)) [static,
  `APP-PAYLOAD-CRC-AUDIT.txt` + decompile 2026-12-05; not an exhaustive proof].
  Payload CRCs are checked by the OTA/update path (`0x1E27B30…`) and by our decoder.
- Neither anti-clone routine hashes code (§2).

So stale payload CRCs would probably still boot, but both installed patches kept `68C1`/`F2A7` anyway (decoder stays
valid, official tools/OTA stay consistent). Keep doing that.

### How the two installed patches kept the CRCs [static, re-verified 2026-12-05]

- `app.bin` CRC is CRC16/XMODEM (init 0, no xorout), i.e. **linear**: if the modified `app.bin` has the same CRC and
  length, the area CRC `F2A7` (over region bytes `32..end`) and every header CRC are automatically unchanged
  (checked: installed app in the original region gives `F2A7`).
- **Battery fix** (raw `0x1CC40–0x1CC5F`, app `0x19B23–0x19B3A`): no separate compensation bytes. The store→load
  change plus four immediate constants in the same sequence (new values 63, 20, 86, 11, overwritten by the new load)
  were searched so that both CRCs match **and** all six raw changes are 1→0 (one page program, no erase).
- **AE10 diagnostic** (app `0x2071C–0x20733`): the 22-byte body plus a **2-byte dead tail** at app `0x20732–0x20733`
  (`54 8D` → `B9 54`, skipped by the preceding `goto`, no inbound branch found). Brute-forcing those two bytes for
  CRC `68C1` reproduces `B9 54` exactly. It needed a 512-B `8Ah` erase of raw `0x23800` + two 256-B programs.

### Worked recipe (tested offline 2026-12-05)

Compensation bytes that need no erase: the **40-byte `FF` pad at the end of `app.bin`** (runtime `0x1E2CD24–0x1E2CD4B`,
raw `0x2FD24–0x2FD4B`; it follows the `.data` image and is the source of the zero-length PSRAM copy at `0x1E00134`,
so nothing reads it [static]). Its raw bytes are `FF ^ keystream`, i.e. 193 bits that may be cleared. Because CRC16 is
linear, a GF(2) solve over those clearable bits always finds a 1→0-only set that restores `68C1`.

```python
import sys, binascii; sys.path.insert(0, r"research/persistent-extraction-20261020/flash-decrypt-audit")
import inspect_raw_dump as jl
crc = lambda b: binascii.crc_hqx(b, 0); RT, APPRAW = 0x1E00120, 0x3120
raw = bytearray(open(READBACK, "rb").read())             # fresh, double-checked readback
man, files, region = jl.decode(bytes(raw)); key = int(man["chip_key"], 16)
app = bytearray(files["app.bin"]); target = crc(app)
# 1. plaintext edits (assert old bytes first), e.g. app[0x1E140B7-RT] = 0x2B
# 2. compensation: clear only raw-1 bits in the pad
eff = lambda o, b: crc(bytes(o) + bytes([1 << b]) + bytes(len(app) - o - 1))
cands = [(o, b) for o in range(0x2CC04, 0x2CC2C) for b in range(8) if raw[APPRAW + o] >> b & 1]
basis = {}
for ob in cands:                                         # Gaussian elimination over GF(2)
    v, c = eff(*ob), {ob}
    while v:
        h = v.bit_length() - 1
        if h not in basis: basis[h] = (v, c); break
        v ^= basis[h][0]; c ^= basis[h][1]
need, pick = crc(app) ^ target, set()
while need:
    h = need.bit_length() - 1; need ^= basis[h][0]; pick ^= basis[h][1]
for o, b in pick: app[o] ^= 1 << b
assert crc(app) == target
# 3. re-encrypt, diff, classify
reg = bytearray(region); reg[0x120:0x120 + len(app)] = app
new = bytearray(raw); new[0x3000:0x3000 + len(reg)] = jl.sfc(bytes(reg), key)
for i in (i for i in range(len(raw)) if raw[i] != new[i]):
    print(hex(i), "program-only" if new[i] & ~raw[i] & 0xFF == 0 else "needs erase of 512B block", hex(i & ~0x1FF))
assert jl.decode(bytes(new))[1]["app.bin"] == bytes(app)  # independent decode
```

Results on the original dump and on the 2026-10-24 install (`5854b448…`), identical:
- **Bounded F0/F6** (§5): changes raw `0x170B7` (1→0), `0x170E1` (**needs erase**, block `0x17000`) + 3 pad bytes
  `0x2FD24–0x2FD26` (1→0). F6 alone: 1 byte + 4 pad bytes, all 1→0 (no erase).
- **Knob media keys** (§5): raw `0x1D4F3`, `0x1D52B` 1→0, `0x1D513` **needs erase** (block `0x1D400`) + 4 pad bytes.

Write plan rule: program erased/1→0 bytes with plain page programs (as on 2026-10-20); a block that needs an erase
uses the `8Ah` 512-byte erase + 2×256-byte programs, exactly as on 2026-10-24 (the only erase ever done). Each pad
use consumes bits; track the pad state in the readback.

Code added *outside* `app.bin` (tail area, §3) changes no CRC at all; only the hook inside `app.bin` needs compensation.

First full patch built this way (2026-12-05): mode-14 renderer, `research/mode14-patch-20261205/`. Findings: the tail area's
XIP decryption is still unproven (uboot sets only the SFCENC key; LENC is never written; the app's unencrypted window
starts at VM `0x31000`), so that patch puts its 38-byte blob in the 40-byte pad instead and solves the last 2 pad bytes
for the CRC (the pad is then used up). Retargeting the effect-switch branch at `0x1E1E812` always needs an erase of
block `0x21800`.

## 2. Anti-clone checks

Names: `_mkey_check` (`0x1E24820`) and `otp_api_verify` (`0x1E24A1E`) are real SDK names, matched by compiled-code
similarity (0.977 / 0.986, `naming/sdk-fuzzy.tsv`) to SDK `cpu.a` code (`key0_decode.c.o`, `vm.c.o`); their callers
`sdk_meky_check` and `check_otp_data` are byte-exact SDK matches.

### When they run [static]

Boot: `reset_entry` → `boot_info_init` → `main` → app task → `sys_app_main` (`0x1E10752`), which walks the
`late_initcall` table `[0x1E11268, 0x1E11274)` at `0x1E110AA–0x1E110BC`: `rcsp_init` `0x1E1591C`,
`check_otp_data` `0x1E249A4`, `sdk_meky_check` `0x1E24810` (same section layout as the SDK ELF:
`__initcall_check_otp_data`, `__initcall_sdk_meky_check`). No direct callers exist.
- `sdk_meky_check`: `sys_timeout_add(NULL, _mkey_check, 8000)` → one run ~8 s after start.
- `check_otp_data`: `usr_timer_add(otp_api_verify, 80000, 0)` → every 80 s (periodic by name; the one-shot variant is
  `usr_timeout_add`).

### What they verify [static, read from the objdump listing]

- `_mkey_check`: reads the word `puk` at RAM `0x440C` (`.data`, image at app offset `0x2CB08`). Value `0xF36C3698` is
  the "verified" sentinel → return. Otherwise `puk ^ 0xF36C3698` is the address of a 32-byte "JKYS" block (`0x53594B4A`):
  decrypted with `doe`, checked for byte +7 = 1, half +0x1E = 0xF, CRC16 over 26 bytes, and `(boot_info.chip_id
  (0x521C) ^ blk[0x1A]) & blk[0x18] == 0`. **In this firmware `puk` = `0xF36C3698`** (the unmodified SDK build has
  the same initial value), so no JKYS block is referenced and the check passes immediately. The rest of the function
  is decoy arithmetic on TRNG values (`JL_RAND` `0x1E3B00`).
- `otp_api_verify`: (a) while `jiffies >> 7 < 125` (jiffies < 16,000, i.e. the first ~160 s if a jiffy is 10 ms
  [hypothesis]) it re-reads the flash UID (`sys_norflash_read_uid` `0x200139C`) and compares 16 bytes with the
  driver's cached UID at `0x7B3C`. With an 80 s period this happens about once. (b) The flash security-register path
  (`sys_flash_tail_cfg_get` + `sys_norflash_read_security_reg` cmd `48h`) is entered only if
  `r13 = TRNG (+0xFFFF unless ≥0xFFFF) < 0x10000` unsigned (`0x1E24A70–0x1E24A86`, cond 3 = `<u`), i.e. when the TRNG
  word is 0 or `0xFFFF` (~2⁻³¹ per run). Otherwise it copies the cached UID into the compare buffer, so the final
  16-byte compare and CRC check pass.

### Failure behaviour [static]

- `_mkey_check`: overwrites 5–28 IRQ vectors at `0x2BF00` with TRNG values, then calls itself again (unbounded
  recursion).
- `otp_api_verify`: overwrites vector `rand & 7` and `0x2BF0C` (IRQ 3, OS tick); in path (b) all 32 vectors.
- Either way the next interrupt jumps to a random address: a hang or reset with no error report.

### Can an in-place patch trip them?

- **Proven** [static]: neither routine reads or hashes code or `app.bin`; their inputs are `puk`, the chip ID in
  `boot_info`, the flash UID and (practically never) the security registers.
- **Inferred**: patches that keep `puk` (`.data` word, app `0x2CB08`), the UID cache `0x7B3C`, the norflash driver,
  the late-initcall entries and the IRQ table intact cannot trip them. The battery and AE10 patches are consistent
  with this [device, 2026-10-20 and 2026-10-24 installs].
- The effective anti-clone protection is the **chip key**: the image decrypts only on a chip whose SFC key is `8947`.
  A transplant needs re-encryption; flash UID checking as decoded would not stop it (both reads see the same chip).

## 3. Free space

### Flash [static, measured on both dumps]

| Region (raw) | Runtime (XIP) | Size | Usable? |
|---|---|---|---|
| `0x300E0–0x30EFF` | `0x1E2D0E0–0x1E2DEFF` | **3,616 B** erased | Best place for new code: no erase, outside every CRC, inside the XIP window. Avoid `0x30F00–0x30F4F` (one of the 126 OTA-request slots that uboot and the app scan at `capacity − n·0x1000 − 0x100`). Bytes must be written as `plain ^ keystream(offset − 0x3000)` [hypothesis: same per-address rule as the app area, untested beyond `0x300E0`] |
| `0x30F50–0x30FDF` | `0x1E2DF50–0x1E2DFDF` | 144 B erased | same rules |
| `0x2FD24–0x2FD4B` | `0x1E2CD24–0x1E2CD4B` | 40 B (`FF` plaintext, inside `app.bin`) | CRC-compensation bits (§1) |
| `0x02110–0x02FFF` | not mapped | 3,824 B | no: shares a sector with the uboot config record |
| VM / BTIF / EXIF / USERIF / `key_mac` | — | 316 KiB, mostly erased | no: reserved, mutable or scanned |

Inside `app.bin` code there is essentially no padding: only 26 uncovered runs of 2–4 bytes (alignment) between
decoded instructions; all larger uncovered runs are tables/strings. Reclaimable code [static]:
- **SBC codec**, `0x1E1232E–0x1E12747` (≈1,050 B: `sys_hw_sbc_open/encode_frame/decode/close/isr`,
  `sys_hw_sbc_release_wait`): reached only from an ops struct at `0x1E12748` (name string "sbc" at `0x1E25DD3`) that no literal
  or pointer references. Likely dead in this keyboard; reuse needs a 512-B erase of 3 blocks and CRC compensation.
- 18 functions (1,468 B) with no call, branch, literal or pointer reference (mostly SDK low-power helpers such as
  `__hw_pdown_enter` `0x1E22C76`); may still be reached via ROM or computed calls — don't reuse without proof.
- **Not** dead: the LE test mode (`btctl_le_test_cmd` `0x1E13CC0`) is called from `hid_vendor_rx_data`.

### RAM [static, from `main` `0x1E1043C–0x1E1052E` and the reset code]

| Range | Use |
|---|---|
| `0x0000–0x4507` | `.data` (copied from `0x1E2881C`) |
| `0x4508–0x49DF` | not in `.data`/`.bss`, but OEM code uses `0x4714–0x49CB` (memset 0x2B8 at `0x1E1842A`); not free |
| `0x49E0–0x49EF` / `0x49F0–0x51EF` | stack magic / 2 KiB boot + IRQ stack (`sp = ssp = 0x51F0`) |
| `0x5200`, `0x5240–0xB167` | `boot_info`, `.bss` |
| `0xB180–0x2BEFF` | heap 0: 134,528 B = 1,051 MMU pages of 128 B |
| `0x2BF00–0x2BFFF` | IRQ vector table (64 × 4 B) — never use |
| `0x2C000–0x2D1FF` | MMU TLB |
| `0x2D200–0x2FF7F` | heap 1: 11,648 B = 91 pages |
| `0x2FF80–0x2FFFF` | update area; the boot-parameter record at `0x2FF88` is CRC-checked at boot ([subsystems/usb-protocol.md](subsystems/usb-protocol.md#rcsp-jieli-app-protocol-and-firmware-update)) — never use |

There is **no statically free RAM**; all spare RAM is heap, and runtime heap use is unknown. Patch state should
come from `malloc` (`0x1E1154C`) or `zalloc` (`0x1E11682`) in an init hook, or reuse a variable proven dead. To measure headroom:
export the page bitmap `0xAC24` (`0xDC` bytes) through an AE10-style read, or read it in a retained-RAM snapshot
[hypothesis: the October snapshots read low RAM intact].

## 4. Writing new code

### Toolchain proof (offline, 2026-12-05)

`clang -target pi32v2 -mcpu=r3 -Oz -ffreestanding -fno-builtin -ffunction-sections -c hook.c` then GNU `ld -T` with a
script that places `.text` at `0x1E2D100` and defines firmware symbols by address
(`sys_timeout_add = 0x1E0E1EA; g_battery_level = 0x4340;`). Output (`objdump -d`):

```
knob_to_consumer:                     u16 knob_to_consumer(int dir, int pressed)
 1e2d100: 02 16        r2 = r0
 1e2d102: 68 35        r0 = 181          ; 0xB5
 1e2d104: b2 ee 00 00  ifs (r2 <= 0) {
 1e2d108: 68 36          r0 = 182 }      ; 0xB6
 1e2d10a: 01 41        if (r1 == 0) goto 1e2d10e
 1e2d10c: 70 2d        r0 = 205          ; 0xCD
 1e2d10e: 80 00        rts
patch_init:
 1e2d110: 10 04        [--sp] = rets
 1e2d112: c0 ff 40 43 00 00   r0 = 0x4340 <g_battery_level>
 1e2d118: 09 40        r1 = b[r0+0] (u)
 1e2d11a: 40 20        r0 = 0
 1e2d11c: b1 ec 64 80  if (r1 <= 100) {
 1e2d120: c1 ff 30 d1 e2 01     r1 = 0x1E2D130 <tick>
 1e2d126: 42 e0 e8 03           r2 = 1000
 1e2d12a: bf ea 5e 08           call 0x1E0E1EA <sys_timeout_add> }
 1e2d12e: 00 04        pc = [sp++]
```

Relocations used: `R_PI32V2_MOV_ABS32` (absolute loads) and `R_PI32V2_LONG_JUMP_23M2` (calls). Inline assembly can
use the same syntax as `research/battery-discharge-20261024/diagnostic-ae10-wide-offline/ae10.S` (`-integrated-as`).

### Encodings needed for hooks [static, verified on every occurrence in the app]

- **4-byte `call`/`goto`**: `w1 = 0xEA80 | goto<<6 | off[21:16]`, `w2 = off[15:0]`; `off` = signed halfwords from the
  *next* instruction (`insn + 4`). Reach ±4 MiB, enough for flash ↔ RAM code ↔ ROM stubs (largest seen `0x311F06`).
  All 4,266 such instructions in the app decode this way.
- **6-byte absolute load**: `C0+n FF` + 32-bit little-endian value = `rn = imm32` (e.g. `c4 ff 68 12 e1 01` =
  `r4 = 0x1E11268`). Redirecting a table or a global is a 4-byte immediate change.
- **16-bit `r0 = imm8`** for E8–EF: `78 (0x20|imm&0x1F)` (`78 2b` = 0xEB, `78 2f` = 0xEF); other values: assemble.
- Compare-branch with constant: see [jieli-isa.md](jieli-isa.md) (`if (r1 <= 21) goto` = `81 fc ?? 2b`).
- Calling convention: args r0–r3, return r0, r4–r15 callee-saved, `rets` return address ([jieli-isa.md](jieli-isa.md)).
  ISR hooks run on the shared 2 KiB stack: keep frames small.

### Ways to redirect

1. **Patch a `call` target** (4 bytes) to a blob that does the extra work and tail-jumps (`goto`) to the original.
2. **Patch a function pointer/table word**: initcall/ops/task tables in flash, or a 6-byte `rN = imm32`.
   Example generic init hook: point `0x1E110AA`/`0x1E110B0` (`r4 = 0x1E11268`, `r5 = 0x1E11274`) at a copy of the
   late-initcall table in the tail area with one extra entry → new init code runs in `sys_app_main`.
3. **Patch a TBH switch entry**: the RGB effect switch table (§5) holds unsigned halfword offsets from `0x1E1E82E`;
   the tail area (`0x1E2D100`) is `0x7469` halfwords away, within range.

### Caches

Patches installed offline (ROM mode, then reset) need no cache maintenance: the reset starts cold. Only runtime flash
writes need `sfc_drop_cache` (`0x200084E`, used by the SDK after program/erase) and the SDK calls `flushinv_dcache_api`
(`0x2000958`) after changing the SFCENC window. Code copied to RAM runs through the instruction-bus alias
`0x2000000 + addr` (the firmware's own RAM code works this way) [static].

## 5. Hook-point catalogue (for [mod-ideas.md](mod-ideas.md))

All bytes are plaintext `app.bin` bytes at the runtime address, from the original app (unchanged in the 2026-10-24 install).

| Mod | Address | Bytes now | Change |
|---|---|---|---|
| **Knob: click → play/pause** | `0x1E1A4F2` (`kb_process_keys`) | `78 2b` (r0 = EB, mute) | `78 2e` (EE) — raw 1→0 |
| **Knob: +1 → next track** | `0x1E1A512` | `78 2a` (EA, vol+) | `78 2f` (EF) — **needs 512-B erase** of raw `0x1D400` |
| **Knob: −1 → previous** | `0x1E1A52A` | `78 29` (E9, vol−) | `78 2d` (ED) — raw 1→0 |
| ↳ context | internal codes map via `kb_set_key_bit` `0x1E19830` (table `0x1E26769`) to `S+940` bits → consumer `B6`/`CD`/`B5` (same codes Fn+F6/F7/F8 use, `research/firmware-mods-20261024/knob-fn-notes.md`). The press is held for 6 passes (`0x1E1A532–0x1E1A53E`); the long-press mode toggle (`< 2001` at `0x1E1A49C`) is untouched. | | |
| **RGB: new effect** | `0x1E1E80E` `lb.z r0,[r8+0x1a]` (mode `0x757A`); `0x1E1E812` `08 ff 0d 00 a7 0a` = `if (r0 > 13) goto 0x1E1FD66`; `0x1E1E82C` `11 01` = `tbh r1`; table `0x1E1E82E` (14 halfwords, mode 0 → `0x1E1E84A` … mode 13 → `0x1E1F466`) | | Either retarget one table entry (2 bytes, `hw = (blob − 0x1E1E82E)/2`) or the out-of-range `goto` (mode 14+) to a blob in the tail area that ends with `goto 0x1E1FD66`/the common tail. Runs in IRQ 7 (`sys_tick_timer_isr`): keep it short. |
| **Bounded F6** (palette `0x794C`) | `0x1E140B4` | `81 fc f2 6b` (`if (r1 <= 53) goto 0x1E1409C`) | `81 fc f2 2b` (`<= 21` → 24 bytes) — raw 1→0 |
| **Bounded F0** (frame `0x7964`) | `0x1E140DE` (`proto_cmd_ingest` `0x1E14078`) | `81 fc f2 6b` | `81 fc f2 2b` — **needs 512-B erase** of raw `0x17000` (same block as F6) |
| **Display word override** | `0x1E1E4F8` (frame start in the ISR) | `c0 ff 40 43 00 00` (`r0 = 0x4340`), then `0x1E1E4FE` `08 40` load byte, `0x1E1E500` `d1 ec 88 1b` load `0x7718`, `0x1E1E508` `d1 ec 89 0c` store shift `0x7728` | Point the 6-byte load at a patch-owned byte (or call a blob) that holds the battery value normally and the override value while active; the 12 writers of `0x7718` stay untouched. Receiver behaviour for non-battery values unverified. |
| **Fn layer** | no code change needed for bank 2: keymap record `0x8804` via vendor `04` commands; host-supplied bank goes to `kb_keymap_calc_index` `0x1E1CDE4` (bases `0x5C`/`0xE4`/`0x16C`) from `0x1E1D8E2`/`0x1E1D9B2`/`0x1E1DA0E` | | A runtime third layer would hook the bank choice in `kb_process_keys` (`S+57`/physical Fn at `0x1E1B076–0x1E1B09A` = app `0x1AF56–0x1AF7A`) — not yet designed. |
| **Generic init hook** | `0x1E110AA` `c4 ff 68 12 e1 01`, `0x1E110B0` `c5 ff 74 12 e1 01` | | Point both at a relocated late-initcall table (keep `rcsp_init`, `check_otp_data`, `sdk_meky_check`). |

## 6. Risks, recovery and verification

### Recovery that exists

Full boot-chain analysis and the per-failure recovery matrix: [boot-and-recovery.md](boot-and-recovery.md).

- `FF EE DD CC` on B001 MI_00 → `hid_vendor_rx_data` → USB ROM ("BR23/UBOOT1.00") [device, 2026-10-20]. It needs a
  **running app with a working USB stack**. This is the only PC-and-cable route ever shown.
- Hardware USB_KEY entry needs a `0x16EF` D+/D− pattern the PC can't produce; no programmer, owner won't open the case.

### What could brick (no proven recovery)

- Invalid uboot/top/app metadata → UART upgrade state, not USB [static].
- Valid metadata but the app hangs/crashes before USB enumerates, or breaks `hid_vendor_rx_data`.
- A crash loop that leaves no window to send `FF EE DD CC` (e.g. a fault in an early initcall, in IRQ 7, or in the
  matrix/USB path).
- Power loss between a 512-B erase and its reprogram (that block is `FF` = invalid code), or a torn page program
  (the battery fix modelled 1,022 mixed-CRC intermediate states).
- Touching `puk` `0x440C`, the UID cache `0x7B3C`, the IRQ table, the late-initcall entries, or the VM/USERIF areas.

### Rules for a safer patch

1. Fresh double readback; rebuild the patch from it; refuse if any intended "old" byte differs.
2. Put new code in the erased tail area first (inert, unreferenced, program-only), read it back, and only then flip
   the hook (smallest possible change, last).
3. Never touch the USB/vendor-HID path or anything that runs before USB enumeration; prefer hooks that only act on a
   user action (knob, key, vendor command) so a bad patch still leaves time to enter ROM mode.
4. CRCs `68C1`/`F2A7` and all metadata unchanged; decoder round-trip; only the intended raw bytes differ.
5. Disassemble the full patched app with JieLi `objdump` (wrap it in an ELF as in `candidate.analysis.elf`); check
   each changed instruction, every branch target, and that no branch/literal/table points into replaced bytes.
6. Re-run the Ghidra decompile for the touched functions; independent review of the byte plan.
7. Same guarded write procedure as October: one-use claim, journal, no retry, `8Ah` 512-B erase only where needed.

### Offline emulation

No pi32v2 emulator is known (Unicorn/QEMU have no JieLi target) [hypothesis from the toolchain survey]. The offline
bench on Ghidra's p-code emulator exists since 2026-12-05: [emulation.md](emulation.md) (run a patched image's
functions there before any flash; it tests logic, not timing or flash behaviour).
