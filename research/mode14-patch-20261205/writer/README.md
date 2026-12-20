# Guarded two-block writer for the mode-14 patch (built and tested offline 2026-12-05; NOT run)

`windows_br23_patch_writer.py` (SHA-256 `ef300843693c9e14e1207c04930b1fa99e782858b78ddc106840626d91b1d839`) installs the
reviewed pad variant (`../plan-pad.json`, `04cb6a6f…1ab3`): two 512-byte blocks, raw `0x2FC00` then `0x21800`. Nothing
else in flash changes; the current VM settings (≥ `0x31000`) are read fresh and preserved.

Default run (no arguments) = offline plan only: it checks every pin, decodes the patched app with the pinned JieLi
decoder (CRC `68C1`, change = hook + pad only), and prints the six mutation CDBs, the token and the live command line.
No Windows API, no enumeration, no device I/O. `test_writer.py` runs the same sequence against a simulated loader + NOR
(`test-output.txt`: 27 tests OK).

Revision 2 (after the independent review, 2026-12-05): HOLD + one-shot salvage after an erase, exclusive open,
October VM coherence as evidence, background baseline write, honest token wording.

## What a live run does (one sequence, no retry)

1. Pins: plan, status/8A helper plaintext `3bf41760…f97f`, stock decoded/encrypted helpers (the upload cipher must
   reproduce `9b93bd58…13ea`), mask ROM, readback `6c0400dc…831e` (+ its `[0:0x31000]` SHA `21803325…a68f`), decoder
   `99b6fab7…eec3`. The copied October functions (`cipher`, config normalization, `parse_idle_status`) are AST-compared
   with their pinned sources. The October VM parser (`coherent_vm`, `host_contract.py` `24d05a98…c6f9`) is compiled from
   its pinned bytes (named pure definitions only) and checked against the readback.
2. `--script-sha256` and `--plan-sha256` must match; a one-use claim `patch-attempt-<script sha>.claim.json` is created
   here with `open('x')` before anything touches Windows. Any stop consumes it; a re-run needs a new reviewed revision.
3. Identity (as the 2026-12-05 acquire): `PhysicalDrive1`, disk PnP `…\6&234B13D3&0`, USB parent
   `USB\VID_4C4A&PID_2342\5&9D65A2E&0&5`, volume `\\.\D:`, checked before and after open; LUN 0. The volume is opened
   **exclusively (share mode 0)** like the October writer; if that fails the run stops before any command (no fallback).
4. INQUIRY BR23/UBOOT1.00 → 22 × (`FB06` 512 B + `FD07` readback) of the encrypted helper → native marker → two equal
   snapshots of the ROM config slots `0x14C00`/`0x15C00` → config normalization if needed (see below) → `FB08` once →
   INQUIRY, `FC0B` (`CD70`) → helper (plaintext), mask ROM ×2, predicted config and fixed runtime words read back.
5. SR1/SR2 idle (tagged GSR records, status 00) → two full 512 KiB reads, equal; `[0:0x31000]` must equal the readback
   page by page; both target blocks must match `blocks_before_sha256`; expected image = fresh read with the two blocks
   replaced. The October VM coherence result is recorded as evidence only (it blocks nothing; the two equal reads are the
   enforced condition). Baselines are written and fsynced on a background thread while keepalive reads continue; the
   token is not accepted until that write succeeded.
6. Token printed; the script waits ≤ 180 s, sending SR1/SR2 + four target-page reads every 0.5 s (the loader resets the
   chip after ~3 s without a command).
7. Per block (`0x2FC00`, then `0x21800`): SR1/SR2 idle → `FB01` (helper sends SPI `8A`, 512 B) → poll SR1/SR2 until
   ready (≤ 4096 pairs / 120 s, 50 ms apart) → both pages read back all `FF` → `FB04` page 0 → poll → page read back →
   `FB04` page 1 → poll → page read back → whole block = `blocks_after` (and its SHA).
8. Two full reads, both = expected image → helper read back → final SR1/SR2 idle → receipt. **No `FC0C` reset.**

### HOLD and salvage (only after an erase)

Before any erase, every refusal stops (closes the handle). After the first `FB01` has been sent, a refusal that is
**not** a transport failure (policy/parse/mismatch, unexpected status word, journal write or fsync error, print error)
does not close the handle: the script enters **HOLD**. It sends the read-only keepalive (SR1/SR2 + the four target
pages, every 0.5 s, same allowlist), prints and journals the block states and the cause, and waits up to **30 min** for
a file `<output>/SALVAGE` whose content is exactly `SALVAGE <first 16 hex of the script SHA>` (for this revision:
`SALVAGE ef300843693c9e14`). A file that already exists when HOLD starts, or has the wrong content, is ignored. stdin is
not used (it is the token pipe, at EOF).

The salvage runs **once**: wait for ready status → read both target blocks → a block that this session erased and that
reads all `FF` gets exactly its two plan pages (same `FB04` builder, status poll, page read back, block = `blocks_after`);
a block already = `blocks_after` is left; a block never erased that still holds its original bytes is left (patch
inert if that is the hook block). Inside an erased block the check is **per 256-B page**: a page equal to its plan page
is left, an all-`FF` page gets its plan page; **any page with other bytes (torn program, foreign data) or busy status → no
write at all**, stay in HOLD. So salvage helps after a benign host-side stop (status word, journal/fsync/print error, a
stop between the two pages); it does **not** help a torn/wrong program or an erase that did not read back all FF — then
HOLD only keeps the loader alive for 30 min. Salvage never erases (`HoldPolicy` admits only `FD05` reads and those plan `FB04`s). After a salvage,
two full reads must equal the resulting image, then final SR1/SR2 idle, then exit without reset (exit code 2, receipt
outcome `SALVAGED_after_hold…`). A **transport failure** (ok=False, WinError, sense, SCSI status, short transfer,
disconnect) always stops at once, HOLD or not: nothing else is possible. If the 30 min pass, the run stops as before.
Ctrl+C after an erase goes to HOLD, and Ctrl+C during HOLD is ignored. Still: don't press it. A verified install whose
evidence files then fail to save also lands in HOLD; its receipt can read STOPPED although both blocks verified — check
`block_states` in the receipt / journal before concluding anything.

Timing: the loader resets the chip after ~3 s without a command. October's live journal (2026-10-24) shows its largest
gap between device commands was 19 ms (just before `FB01`, including its baseline fsyncs); gaps around its `FB01`/`FB04`
were 2.4–5.5 ms. In a simulated run of this script with a real on-disk journal (fsync) and the real background baseline
write, the largest gaps are the deliberate 0.5 s keepalive spacing (token wait, HOLD); around `FB01`/`FB04` ≤ 7.6 ms.

Every command is journaled (`journal.jsonl`: step, CDB, direction, size, payload SHA, transport status, sense,
response SHA, response hex ≤ 64 B; fsync before and after each `FB01`/`FB04`). `receipt.json` is written on success
and on any stop, with the state of each block. A static allowlist (`allowlisted()`) runs before the finite plan for
every command: only INQUIRY, `FB06` (helper slices / the two config addresses), `FD07` (fixed RAM/ROM windows),
`FB08`, `FC0B`, `FD05` (SR1/SR2 or 256-B page), `FB01` at `0x2FC00`/`0x21800` only, `FB04` at the four plan pages with the
plan's exact bytes only. There is no builder for `FB00/FB02/FB42/FC0A/FC0C/FC0D/FC12/FC41` or status writes.

### Decisions

- **Config normalization: kept, decided at run time exactly as on 2026-10-24.** The helper's startup decrypts the
  selected config slot in place and parses byte 34; values 1..16 take an unreviewed branch. The October code reads both
  slots twice and, only if needed, writes the selected slot (`0x14C00`/`0x14E00`, 2 × 512 B RAM) so that startup restores
  the original bytes; the October install journal shows those 2 writes happened (row 28). The test feeds October's
  journal snapshot into this code and gets October's two writes byte for byte.
- **No `FC0A`.** The October install with this helper used `FC0B` only (its policy forbids `FC0A`, which runs ioctl 13
  and may write SR1/SR2). ID cross-check here = `FC0B` `00 CD 70` + runtime words `0x16130` = `CD7013`, `0x16134` = 512 KiB.
- **Order**: pad block `0x2FC00` first (inert until the hook changes), hook block `0x21800` last.
- **Status**: October rules. Idle = GSR tag, result 1, SR1 = SR2 = 00, controller/CS/route words consistent; while
  polling SR1 may be 01/03 (WIP), SR2 must be 00; anything else (WEL-only, protection bits, all-FF) stops.
- Erase readback happens right after the erase (October read the full image in between; this keeps the FF window short).

## Owner steps

1. Wired mode: switch **OFF**, 2.4G receiver **unplugged**, cable on the **same USB port as the 2026-12-05 readback**
   (port `…&0&5`). Typing works.
2. Boot entry (PowerShell):
   `powershell -NoProfile -ExecutionPolicy Bypass -File <project root>\research\persistent-extraction-20261020\sf09-software-entry\probe-boot.ps1 -OutputPath <project root>\research\mode14-patch-20261205\writer\boot-entry-receipt-install.json`
   Check that the ROM disk appears as `D:` / PhysicalDrive1 (receipt observations).
3. Then, in **Git Bash** (PowerShell pipes add a BOM and the script refuses):

```
cd <project root>/research/mode14-patch-20261205/writer
printf '%s\n' 'INSTALL MODE14 2FC00 21800 plan 04cb6a6f088999ca image ac73673c9c04233e' | py -3 -u windows_br23_patch_writer.py --execute --script-sha256 ef300843693c9e14e1207c04930b1fa99e782858b78ddc106840626d91b1d839 --plan-sha256 04cb6a6f088999ca3eaf6dcf30dfebbfad1b57214b4e5b9e6978658525d91ab3 --output <project root>/research/mode14-patch-20261205/writer/live-install-01
```

   The token is a fixed **statement of intent** (plan + expected-image prefix), known in advance so it can be piped; it
   is not a review. The human approval is the owner's explicit go-ahead in chat for this exact write, given before
   launch. The real pre-write gates are automatic: pins, identity, helper/config/ROM checks, idle status, two equal full
   reads matching the readback below `0x31000`, and both target blocks matching `blocks_before`. The script reads the
   token only after all of them passed. To type it instead, omit the `printf … |` part and enter the printed token.
4. Do not touch the cable during the run (about 30 s of reads + < 1 s of writes).
5. After `DONE`: unplug the cable for **≥ 60 s**, replug, confirm typing.
6. Test mode 14 **only with Fn+Home** (not saved). Never command `0B` for the first test.

If it stops: read `receipt.json` → `block_states`. "untouched" for both = nothing was written; unplug ≥ 60 s as
above. If it prints **HOLD**: do not unplug; leave the keyboard connected and decide (with a review of the printed
states) whether to create `<output>/SALVAGE`, e.g. in Git Bash
`printf 'SALVAGE ef300843693c9e14' > <project root>/research/mode14-patch-20261205/writer/live-install-01/SALVAGE`.
Any other final state = do not guess; keep the files and review before anything else.

## Remaining risks

- **Power or cable loss between an erase and its program** (either block) leaves 512 B of `FF` in the app: the app
  will most likely crash at boot, and there is **no PC-and-cable recovery for a boot crash**
  ([boot-and-recovery.md](../../../wiki/boot-and-recovery.md) §5). HOLD/salvage cover a host-side refusal after an
  erase, not a transport failure, a torn/wrong page, or 30 min without a decision; there is
  still no automatic retry, re-erase or rollback.
- The `8A` 512-B erase on this chip was proven once (2026-10-24, `0x23800`); the timing bounds are host policy, not
  silicon maxima.
- Exclusive open was used in October (other port/disk); on this PC only the shared open was exercised (2026-12-05). If
  Windows refuses the exclusive open, the run stops before any command and the claim is consumed.
- HOLD/salvage are tested only in the simulator; whether the loader keeps answering for 30 min of keepalive has not
  been measured on the device (the October/December sessions lasted < 1 min).
- Offline tests simulate the loader and NOR; they do not execute PI32 code or prove the patched app boots (that rests on
  the emulator tests and the independent review in `../README.md`).
