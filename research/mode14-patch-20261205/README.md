# Mode-14 renderer patch (built and reviewed offline 2026-12-05; NOT installed)

Gives lighting mode 14 (custom palette, Fn+Home / command 0B) a renderer: each effect step copies the 24-byte palette
`g_rgb_palette` (0x794C) into the frame `g_rgb_frame` (0x7964). Other modes are untouched.

- Code: `mode14.c` (copy loop) + `stub.S` (`if (r0 != 14) goto 0x1E1FD66; call mode14_render; goto 0x1E1FD66`), built with
  JieLi clang/ld (`build.sh <addr>`), 38 bytes; uses r0–r3 and rets only, no stack (ISR saves all registers).
- Hook: `if (r0 > 13) goto 0x1E1FD66` at 0x1E1E812 (`08 ff 0d 00 a7 0a`) → last halfword retargeted to the blob.
- **Preferred: pad variant** (`build_patch_pad.py`, `plan-pad.json`): blob in app.bin's unused 40-byte FF pad
  (0x1E2CD24, raw 0x2FD24; decrypts like the app), last 2 pad bytes `1e ba` keep app CRC 68C1 / area CRC F2A7.
  40 raw bytes change; two 512-B erase+reprogram blocks: 0x21800 (hook, `…86 72`) and 0x2FC00 (pad; .data tail and
  cfg_tool start rewritten unchanged). Built from readback `6c0400dc…831e` → image `a2cbbae1…d013`.
- Tail variant (`build_patch.py`, `plan.json`): blob at 0x1E2D100 (raw 0x30100, program-only) + 4 pad bits; one erase
  (0x21800). Not used: XIP decryption of the tail after 0x300E0 is unproven (static check ~70 % "continuous keystream";
  uboot writes only the SFCENC key, nothing sets LENC; the app's unencrypted window starts at VM 0x31000).
  No tail address makes the hook change 1→0-only (bit 0x40 of raw 0x36 is 0), so an erase of 0x21800 is unavoidable.
- Emulator (`run-emu-patched*.ps1`, `mode14-test.txt`): from 0x1E1E80E with r8 = 0x7560, mode 14 copies the palette,
  mode 15 leaves the frame, mode 13 still uses the effect table — both variants pass (the "returns: FAIL" lines are
  runs cut by maxsteps).
- Independent review (2026-12-05): PASS for the pad variant (hook decode by JieLi objdump, ISR contract, copy layout,
  CRCs, block contents, pad unreferenced except the zero-length copy at 0x1E00134). Boot safety: the patched path runs
  at boot only if the saved mode is ≥14; the readback shows mode 0 in all three profiles. First device test must use
  Fn+Home (not saved), never command 0B.
- Writer (2026-12-05, offline only, not run): `writer/windows_br23_patch_writer.py` (rev 2, SHA `2f5e9a24…1c7b`; HOLD + one-shot salvage after an erase) erases and
  programs 0x2FC00 then 0x21800 through the USB loader with the October status/8A helper; transport and identity pins from
  today's acquire. Simulated-NOR tests pass (`writer/test-output.txt`). Install needs the user's explicit approval;
  procedure and risks in `writer/README.md`.
