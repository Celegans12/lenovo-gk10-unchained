# Fixed FD05 status selector and prospective 512-byte erase helper

Offline analysis only. No device access, encrypted helper, uploader, active host,
raw firmware output, reset/release integration, or live flash permit is supplied.
The plaintext helper **contains reachable stock mutation handlers**. It has no
target-side mutation hardlock and must not be described as an inert target image.
`HOST_ACTUAL_WRITE_PERMIT = False` is asserted by the file-only builder; it is
not a claim that an uploaded helper would reject mutation commands.

The build starts from the saved QE-bypassed helper with SHA-256
`841d46c3030e8a3ad0f830b4b2e88b4f3dc55225106e3f2a53ffa6b05dd38e7a`.
It preserves existing FB01/FB04 handlers and ordinary read code. Its three allowed
changes are the 14-byte FD05 call hook at RAM `0x12C0C`, a 450-byte selector/status
overlay in previously zero padding at `0x14978..0x14B3A`, and the prospective
erase-opcode byte at decoded offset `0x1E46` (RAM `0x13E46`). There are 198 bytes of
unused padding left. `build/manifest.json` pins sources, tools and emitted files.

## Request contract and invalid responses

The hook passes the existing `r11` native header, fixed `r9` 256-byte scratch
buffer, and current `r4/r7` address/length to `fd05_selector`. The 23-byte native
header must have:

- bytes 0..3: little-endian wire count equal to the exact requested length;
- byte 4: `80` (DATA_IN), byte 5: `00` (LUN), byte 6: `10` (16-byte CDB);
- bytes 7..8: `FD 05`;
- bytes 9..12: big-endian address, equal to the current chunk address;
- bytes 13..14: big-endian length, equal to the current chunk length;
- bytes 15..22: eight `FF` bytes.

Only these whole-command forms dispatch:

| Length | Address | Action |
| --- | --- | --- |
| 64 | 0 | Read SR1 with literal SPI opcode `05`, return GSR1 record |
| 64 | 1 | Read SR2 with literal SPI opcode `35`, return GSR2 record |
| 256 | 0 through `0x7FF00`, inclusive | Invoke native flash read at `0x1360E` |

Ordinary reads may be unaligned but cannot extend past the 512 KiB array.
Whole-header/current-chunk equality rejects longer FD05 requests before their
first read and prevents their final short chunk from becoming a status query.
No request parameter selects an arbitrary SPI opcode.

Before validation, all 256 scratch bytes become `FF`. Invalid forms return with
those bytes unchanged and perform no SPI operation or native read call. The
unchanged outer FD05 dispatcher still sends its chunk and may report SCSI
success. **This is data-level refusal, not a transport-level error.** The host
must require the correct status magic, completion result, poll counts, profile,
and sampled status; all-FF or all-zero responses are invalid status records.
For ordinary reads, all-FF can also be legitimate erased data. A readback alone
cannot authenticate that a malformed request was accepted: exact request
construction, helper identity and transport evidence remain required.

## Status ABI

The first 64 bytes are 16 little-endian unsigned 32-bit words. Remaining scratch
bytes are `FF` and are not part of a 64-byte response. The status C source is
byte-identical to the existing combined direct32 probe with SHA-256
`93c6b49f87514488d9ec45eb211f00c5e7dc1b326dba588d2662a28a7ce0aaef`.

| Word | Meaning |
| --- | --- |
| 0 | `31525347` for GSR1; `32525347` for GSR2 |
| 1 | 1 complete; 2 precondition refusal; 3 command timeout; 4 receive timeout |
| 2 | Original SPI CON |
| 3 | Sampled status byte, valid only for result 1 |
| 4, 5 | Command and receive completion poll counts, each 1..65536 on success |
| 6 | CS route, 0 or 1 on success |
| 7 | Original CS-port GPIO output |
| 8 | `FFFFFFFF`: BAUD is unavailable, not read from its write-only register |
| 9 | Cached controller index |
| 10 | Cached transfer mode |
| 11 | Cached continuous-read byte |
| 12 | Full IOMAP value |
| 13 | CS-port direction register |
| 14 | Second IOMAP value |
| 15 | Cached controller configuration |

Result 1 means two controller byte transfers completed and a status byte was
sampled. A nonzero status is still a completed *read*, not an idle/ready result.
The probe performs only `05 FF` or `35 FF`. It does not issue WREN, erase,
program, or status writes. It preserves CON and CS on success. On a byte timeout
it raises CS and disables SPI; a future host must stop after that failure.
Its 65536-poll bound is not a measured wall-clock deadline.

## Native ABI and prospective erase change

The original call at `0x12C16` invokes adapter `0x12926`, which dispatches the
ops-table read at `0x1360E` after rearranging the arguments. The fixed fallback
uses that exact driver ABI: `r0=0` (unused by the driver), `r1=out`, `r2=256`,
`r3=raw address`. It does not use similarly named SDK implementations. The
emitted selector saves/restores `rets,r4..r9` (28 bytes), leaves `r10/r11`
untouched, and returns to the existing send at `0x12C1A`. `bounded_wait` is a
leaf using `r0..r2`. Native read code and its original adapter remain unchanged.
The original adapter retained a 12-byte frame, so the fallback now adds 16
stack bytes at corresponding nested depths. Available physical stack headroom
has not been measured.

The instruction at `0x13E42` is a six-byte immediate load:
`C1 FF C7 D8 20 81`, loading `0x8120D8C7`. The one-byte substitution produces
`C1 FF C7 D8 8A 81`, loading `0x818AD8C7`. It changes erase kind 2 from `20`
to `8A`; instruction size, branches and addresses are unchanged.

FB01 decodes its byte address at `0x12CA6..0x12CCE`, selects ioctl 200, reaches
kind 2 at `0x13ED6`, and forwards the address unchanged through `0x1405A` to
`0x13E12`. There is no 4 KiB rounding, address scaling, partition offset, or
multiple-erase loop on this exact path. Address writer `0x133C8` emits three
bytes when cached four-byte-address flag `0x1612C` is zero. A prospective fixed
`0x23800` request would therefore emit `8A 02 38 00`, selecting the containing
512-byte range `[0x23800,0x23A00)` under the documented command semantics.
The callback entry at raw `0x23250` lies outside that range; this does not mean
the callback's entire body is unchanged.

The substitution is global to erase kind 2. Besides FB01/ioctl 200, the
FB02/ioctl 202 magic argument `AFD3B653` path at `0x1404E..0x14056` uses kind 2
at `capacity-4096`; its behavior changes too. Any future fixed host must exclude
FB02. The other known erase calls use kind 0 (`C7`), kind 1 (`D8`), or kind 3
(`81`) and retain their opcodes. All stock mutation handlers remain reachable.

The saved target SFDP advertises `09 8A` (512-byte erase) at offsets `52..53`.
The saved TH25D-40UB manufacturer PDF documents `8A` in Table 2 and section
7.12/Figure 13, requiring WREN, a 24-bit address and proper CS byte boundaries;
WIP must indicate completion and protection/suspend restrictions apply. Its
numeric tSE table explicitly says 4 KiB, so it does not supply an unambiguous
numeric 512-byte erase deadline. The PDF's RDID `CD6013` differs from saved
target `CD7013`; matching SFDP and the official part table support applicability
but do not establish silicon identity or an executed erase result.

FB01 acknowledgement does not provide post-erase completion verification.
Stock controller waits, USB receive/send behavior, native read/program logic,
watchdog and timeout semantics remain unchanged. Neither erase operation nor
the two proposed 256-byte programs were executed by this task.

## Reproduction and evidence

Run `py -3 build_offline.py` from this directory to reproduce analysis output;
all command-line arguments are rejected. Run `py -3 test_selector.py` for
actual-C host execution with fake MMIO and a native-read stub. These tests do
not execute PI32 or emulate the real native flash driver.

The independent binary review, actual-C tests, and host policy model are
separate evidence. No passed offline check grants live erase/program or reset
permission. No active host is provided here.

The build was reproduced with identical plaintext hash
`3bf41760aa3872fe136b8ef9a44aab1d403599ecca4119b519f3bdefda4bb97f`.
`build/same-c-selector-tests.json` records 22,994 actual-C fake-MMIO cases and
4,098 checks using the two existing pure status parsers, including rejection of
all-FF64. Independent review matched all 153 emitted overlay instruction rows
to the binary and found no selector/header/native-fallback ABI defect. These
are offline results and retain the hardware and native-driver limits above.
