# Glossary

| Term | Meaning |
|---|---|
| **AE10** | Bluetooth characteristic in JieLi's AE30 service. Our 2026-10-24 patch makes it return 384 bytes of RAM `0x7570–0x76EF` (read-only diagnostic) |
| **AE41** | Write characteristic in the AE40 service (ATT value handle `0x004C`). Writes to it are intercepted in the LE controller and run as vendor commands |
| **`AA 55 CC 33`** | Header of every vendor command, followed by a command byte and payload |
| **app area** | Encrypted flash region at raw `0x3000` holding `app_area_head`, `app.bin` and `cfg_tool.bin` |
| **BR23** | JieLi chip family (AC635N/AC6351 class) that this keyboard's SF11 chip answers as |
| **chip key** | 16-bit key (`8947` here) that seeds the SFC cipher of the app area |
| **CST event** | App event type with an ASCII tag; subtype 2 = one scan pass, 3 = vendor command, 4 = battery sample |
| **FB01 / FB04 / FD05 / FD07 / FB06 / FB08 / FC0A / FC0B / FC0C** | USB ROM / RAM-helper SCSI commands: erase, program 256 B, read flash, read RAM, upload RAM block, jump, flash ID (may touch status), flash ID cross-check, reset |
| **`FF EE DD CC`** | Vendor HID frame that reboots the keyboard into the mask ROM's USB download mode |
| **GSR record** | 64-byte flash status reply of the status/8A write helper (SR1 / SR2 with transfer evidence) |
| **HOLD** | Mode-14 writer state after a non-transport stop following an erase: keep the loader alive with read-only commands and allow one salvage |
| **LTO** | Link-time optimisation; the firmware was linked from LLVM bitcode, so SDK functions appear inlined or specialised |
| **mode 14** | The custom-palette lighting mode (Fn+Home, command `0B`) that had no renderer |
| **pass** | One run of the matrix scan and key processing; one per 750 Hz tick |
| **pi32v2** | JieLi's 32-bit CPU architecture (ELF machine `0xF1`); has parallel instruction pairs and `rep` hardware loops |
| **QE-bypass helper** | JieLi's official RAM loader with its quad-enable status-register write stubbed out (2 bytes) |
| **RCSP** | JieLi's companion-app protocol on the AE00 service (auth, OTA, device info) |
| **SFC** | Serial-flash controller; decrypts the app area on the fly for execute-in-place |
| **SLEIGH** | Ghidra's processor description language; our fixed JieLi module lives in `research/full-decompile-20261204/sleigh-modified/` |
| **tick** | One TIMER3 interrupt, 750 Hz (1.333 ms) |
| **USERIF** | Flash area `0x6F000` with palettes and macro pages |
| **uboot** | JieLi's second-stage bootloader (`uboot.boot`, stock) between the mask ROM and the app |
| **VM** | JieLi's settings log in flash (`0x31000`+), written as records (bond, keymap, lighting, settings, battery level…) |
| **XIP** | Execute in place: the app runs directly from flash at `0x1E00120` |
