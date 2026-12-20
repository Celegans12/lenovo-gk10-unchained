> **Correction (2026-12-04):** flash writes were made after this note: the 32-byte battery fix (2026-10-20 18:10 UTC) and the AE10 diagnostic (2026-10-24). Current facts: `wiki/device-and-access.md`.

# GK10 Lite 98 firmware backup — 2026-10-20

This folder contains a USB readback of the keyboard's installed SPI NOR flash, plus the decoded application files. No firmware update was installed.

| File | Contents | Size | SHA-256 |
| --- | --- | ---: | --- |
| `GK10-Lite-98-original-read1.bin` | Complete raw flash, first read | 524,288 bytes | `3c67cbd96d02e8654e98d55d6b3cb7a913b87b9e73e78be2087be675441897b9` |
| `GK10-Lite-98-original-read2.bin` | Complete raw flash, independent second read | 524,288 bytes | `3c67cbd96d02e8654e98d55d6b3cb7a913b87b9e73e78be2087be675441897b9` |
| `GK10-Lite-98-app.bin` | Decrypted application binary | 183,340 bytes | `68084a746b5ed74a1f05288e43e3198bca9b93f5014aca475d49c9d56d2d5275` |
| `GK10-Lite-98-cfg_tool.bin` | Decoded application configuration | 916 bytes | `21334ccee5588a3e72bd871ce0cc3eb2ad3c333f79927842279855fed87f1ec8` |
| `GK10-Lite-98-mask-rom-110000-1127FF.bin` | Exact target mask ROM at MCU addresses `0x110000..0x1127FF` | 10,240 bytes | `98010231a4650a7c43d5334b9572070ae517f294653abd6d69e15d888540b8e6` |
| `GK10-Lite-98-CD7013-SFDP.bin` | Flash chip's first 256 SFDP bytes, read twice | 256 bytes | `f4128349e6da084258b7daa413b48aae44915090e7586ec6a731168eebf8127d` |

The bootloader identified as `BR23 / UBOOT1.00` (`4C4A:2342`). Its online-device reply gave JEDEC ID `CD 70 13`, and its capacity calculation gave 512 KiB. The two full reads are byte-for-byte identical. The decoder found a CRC-checked chip-key record in the raw image, validated the `app.bin` and `cfg_tool.bin` CRCs, and re-encrypted the decoded application region to exactly reproduce that region of the raw image. Details are in `decode-manifest.json`.

The raw files are the preservation copies. Keep them unchanged. `app.bin` is machine code, not source code; editing it will require reverse engineering and a separate, validated packing and flashing process. The current extraction verifies that we can read and decode the original firmware, not that a modified image will boot.

Acquisition evidence and scripts are in `../research/persistent-extraction-20261020/br23-dump/`. The successful device readback receipt is `gk10-original-20261020-v2.receipt.json`; the USB command journal is `acquire-20261020-v2.jsonl`. The earlier empty `gk10-original-20261020.*` files belong to a stopped attempt whose flash-ID parser was incorrect and are not backups. The readback used a RAM-only BR23 helper with its NOR status-register write routine bypassed; that helper's provenance and audit are in `../research/persistent-extraction-20261020/br23-helper-side-effect-review/`.

The device returned to normal wired USB identity `1A2C:B001` after a one-shot reset. Its normal keyboard interfaces were present in Windows, and the read-only OEM status query replied `AA 55 CC 33 0E 5A 03`. Physical keypress operation was not independently tested after the reset.

## Mask ROM capture update

A later guarded PC-and-cable session captured the complete `0x110000..0x1127FF`
mask-ROM range twice. Both 10,240-byte reads had the SHA-256 shown above, and
the reset returned the device to its exact normal wired USB identity. The owner
confirmed that cable typing worked afterward. The original session receipt,
two independent reads and command journal are in
`../research/safe-flash-20261020/live-rom-20261020/` under the
`target-rom-retry2` prefix. The session uploaded a fixed helper into volatile
RAM and read ROM; it did not program or erase flash. The one-time unlocked
runner copy was removed after the session; the retained source stays locked.

## Flash parameter capture update

A second guarded PC-and-cable session captured the chip's SFDP table twice,
byte-for-byte equal, then reset to the normal wired USB identity. The owner
again confirmed cable typing. The table reports a 512 KiB density and uniform
4 KiB erase using `20h`. It also reports a program buffer of at least 64 bytes,
but its nine-DWORD basic table does not explicitly give page-program size. It
says nothing about safe repeated programming or
interrupted-write behavior. The two reads, parsed report, receipt and command
journal are in `../research/safe-flash-20261020/live-sfdp-20261020/` under
`target-sfdp`. That session also made no flash-array or status write. Its
one-time unlocked runner copy was removed.

## Battery analysis update

The owner later reported that the display stayed at 90% even after wireless use
until the keyboard shut off. Reverse engineering found that both `+1` charging
and `-1` discharging updates call a routine that rounds the value and writes it
back to the same state byte. At 90%, either direction can be rounded back to 90.

`battery-fix-candidate-20261020/` is the **superseded upward-only candidate;
do not flash it**. `battery-fix-bidirectional-20261020/` is a separate offline
candidate that removes the rounding write-back. Its CRCs, SFC transform and
instruction bytes validate offline, but it has not been flashed or tested on
the device. No vetted write/recovery procedure exists yet for this keyboard.

`battery-fix-program-only-20261020/` is a newer **offline-only** candidate:
four bits in one flash page change the state write into a state read and balance
both recorded CRCs without erasing a sector. It has not been programmed. It
would report the stored percentage directly, including any unusual value
before battery state initialization; the display's response to such values is
unverified. The candidate and guarded writer remain locked because an
interrupted physical page program and app-independent PC-only recovery have not
been established for this flash/boot chain.

`battery-fix-32byte-program-only-20261020/` is a further **offline-only**
candidate whose six changed bytes all fit within one aligned 32-byte span. It
clears ten bits and preserves both stored CRCs. The live SFDP table establishes
a program buffer of at least 64 bytes, but does not specify exact page size or
power-failure behavior. Neither this candidate nor its sparse mask should be
sent to the updater; no live writer has been enabled for it.
