# Wider AE10 diagnostic app-only candidate

2026-10-24. Offline diagnostic successor to the separate 24-byte-export
candidate. Its files remain unchanged. No firmware was written to a device.

`GK10-Lite-98-ae10-wide-diagnostic-app-only.bin` is 183340 bytes, SHA256
`f24e35372a41b0876d07f87f4de1a0e3a1cb27c181d46a36c89fcfdd48478edc`.
It starts from saved physically flashed app SHA256
`26a58178904957df5b91d91fbe5e6a956520145b53c3b925c5d564e71325c273`.
Only 21 byte positions change, entirely within the 22-byte AE10 handler at
app `2071C..20731`. All remaining app bytes are identical to that baseline.

AE10 value handle `5F` would now return 384 bytes from `[7570,76F0)`.
The normal Battery Level percentage, gauge behavior and neighboring ATT
cases remain unchanged. This wider export includes these diagnostic fields:

| Offset in response | RAM address | Existing field |
| --- | --- | --- |
| `006` | `7576` | Mode |
| `008` | `7578` | Target percentage |
| `01B` | `758B` | Main sample count |
| `01E` | `758E` | Smoothing counter |
| `070` | `75E0` | ADC reference |
| `08E` | `75FE` | Saved/startup battery value |
| `092` | `7602` | Startup counter |
| `096` | `7606` | Reporting guard |
| `158` | `76C8` | Latest calibrated measurement |
| `15C` | `76CC` | Partial measurement sum |
| `160` | `76D0` | Initialization flag |
| `164` | `76D4` | Low flag |
| `168` | `76D8` | Direction flag |
| `16C` | `76DC` | Latch flag |

Offsets are hexadecimal. Preserve the complete raw response and use the
previously audited field widths when decoding; flags can be byte-valued
inside four-byte slots. Do not infer pack-voltage units from the calibrated
measurement. This range also exposes intervening unrelated state. It does
not include the shared reported percentage at `4340`, trim at `521E`, or
raw ADC queue near `7DF4`. Standard Battery Level still supplies percentage.

## Exact code and bounds

The pinned manufacturer assembler produced 22 bytes:

```
2071C  44 E0 80 01       r4 = 384
20720  05 F8 BA 00       if (r5 == 0) goto 20898
20724  B4 E0 90 17       r1 = r9 + r7
20728  04 EC B6 10       if (r1 > r4) goto 20898
2072C  69 90             r1 = r6 + 16
2072E  99 1D             r1 = r1 + r7
20730  54 8E             goto 2088E
```

Unchanged prologue `20662: C6 FF 60 75 00 00` sets `r6=7560`.
The actual AE10 dispatch path `20668 -> 206CA -> 206CE -> 20714 -> 20718`
does not overwrite `r6` or call another function before entering this body.
Thus the source is `7570+offset`, not an assumed live register value.

The callback contract defines `r7` (offset) and `r9` (buffer size) as
unsigned 16-bit values. Their full 32-bit sum is at most 131070 and cannot
wrap. The unsigned sum guard confines every accepted nonempty access to
`[7570,76F0)`. Offset 384, size 0 is a zero-byte one-past-end copy; the existing
ROM copy routine returns without accessing memory for zero length.
The normal copy tail sets `r4=r9`, so a successful fragment returns its
actual fragment size. The unchanged final conversion returns unsigned 16
bits and therefore preserves the null-buffer length 384.

`build_app_only.py` pins saved raw/app and compiler/disassembler hashes,
assembles `ae10.S`, verifies every replacement instruction and branch target,
checks 466749 arithmetic boundary cases, and writes the app-only candidate,
analysis ELF, disassembly and exact manifest. Running it twice reproduced
identical artifacts. It has no transport, writer or raw-image output.

The two bytes `20732..20733` remain `54 8D`. The preceding unconditional
branch skips them. Verified original direct branches/calls, this callback's
32-entry TBH table, and full-width literal-pointer searches find no inbound
target to these bytes. Independent reviews agree. This bounded static audit
does not prove the absence of arbitrary computed-PC targets. No checksum
compensation is applied in this candidate.

## Primary long-read evidence

Saved official SDK commit `fdc018de81629e21e594d677cf05f87d288be0f0`,
`include_lib/btstack/le/att.h:123`, declares unsigned 16-bit callback
offset/size. The existing primary library IR is under
`research/persistent-extraction-20261020/gatt-read-bounds/`:

- `att_db.ll:2744` queries the dynamic full length with a null buffer.
- `att_db.ll:2777` calls the copier using `i16 zeroext` offset and size.
- `att_db.ll:1258..1282` limits READ to `min(length, MTU-1)`.
- `att_db.ll:1354..1393` rejects offsets greater than length and limits
  READ_BLOB to `min(length-offset, MTU-1)`; offset equal to length returns
  an empty response.
- `att_server.ll:202..208` uses initial MTU 23 and maximum at most 517.
  `l2cap.ll:54,2277..2285` initializes 517 and constrains its configuration
  to 23..517. The server has a 517-byte response buffer.

No literal enforced 512-byte attribute ceiling was found in those files;
512-valued permission masks are not length limits. The relevant positive
evidence is the uint16 dynamic length and bounded READ_BLOB flow, which
contains no identified 384-byte blocker. These are primary library/ABI
facts, not proof of complete byte-for-byte identity between every saved
SDK routine and the exact installed ATT stack.

At default MTU 23, 384 bytes require seventeen 22-byte fragments and a final
10-byte fragment. At MTU 247 they require 246+138 bytes. The local Bleak
Windows backend delegates uncached `ReadValueAsync` and preserves its returned
buffer, but does not expose the Windows internal long-read implementation.
Any future live trial must require exactly 384 response bytes before decoding;
it must not silently accept a first fragment as a full diagnostic record.

## Limits and status

The response is a sequence of live RAM reads, not an atomic snapshot.
Target, count, sample and direction may come from different moments,
especially over many ATT fragments. A field may also change during an
individual copy. Repeated complete reads and conservative interpretation
are required; this file does not claim a coherent frozen capture.

This is useful for cable-free observation because it avoids the immediate
USB power/mode transition, but it does not identify or fix the battery
fault. Actual long-read behavior, timing and non-interference with keyboard
operation remain untested on the device.

App CRC16 changes from `68C1` to `EB10`; container headers/checksums are
untouched. No encrypted raw image, sector payload or writer was created.
The previous direct32 program-only route cannot install this candidate.
Any later compensation, packaging or flash/recovery work requires separate
artifacts and review; this app-only file is not a prepared update.
