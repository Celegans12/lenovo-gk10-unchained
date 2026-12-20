# Safety

Rules for anyone (person or agent) who touches a GK10 Lite 98 with these tools. The full, dated rule set and every
action ever taken on our unit are in [wiki/device-and-access.md](wiki/device-and-access.md#safety-rules); this page is the
short version. When the two disagree, the wiki page wins and this page gets fixed.

## The one thing to understand first

The only proven PC-and-cable way into the chip is the `FF EE DD CC` command, and it needs **a running app with a working
USB stack**. A patched app that crashes, hangs or reset-loops before USB starts, or an interrupted erase that leaves a
hole in the app, cannot be recovered with a PC and a cable. Recovery would need a JieLi USB_KEY dongle and a forced
chip reset (opening the case to disconnect the battery). Details: [boot-and-recovery](wiki/boot-and-recovery.md).

## Rules

1. **Every write needs the owner's explicit go-ahead for that exact write.** That includes flash, settings (remaps,
   lighting, debounce), and anything sent over Bluetooth. An approval covers one named operation, not the next one.
2. **Read before you write.** Two complete, equal 512 KiB reads before any flash write, and two after. Build the patch from
   the fresh read; refuse if any byte you expect to replace differs.
3. **One attempt per reviewed script.** Live tools carry a one-use claim file, a journal of every command and a receipt.
   No automatic retry, no automatic rollback; an indeterminate transfer stops the sequence.
4. **Only the reviewed helper and commands.** Use the QE-bypass RAM helper (`9b93bd58…`; the stock helper may write the
   flash status registers) or the reviewed status/8A helper for writes. Never send `FC0D`, `FC12` (chip-key burn),
   status-register writes, chip or sector erases outside a reviewed plan, or unknown opcodes and sweeps.
5. **Never interrupt an erase.** Keep the cable in and the PC awake between an erase and its program. Don't press Ctrl+C.
6. **Hooks out of the boot path.** Patches should act only on a user action (a key, the knob, a command), never in code that
   runs before USB enumeration or in an interrupt at boot, so a bad patch still leaves time to enter ROM mode.
7. **Test offline first**: CRCs kept, the decoder round-trips, JieLi objdump of every changed instruction, the Ghidra
   decompile of touched functions, the emulator bench, and an independent review of the byte plan.
8. **Returning from ROM mode**: unplug the cable for at least 60 s, replug, confirm typing.

## Never do

- Flash images or run updaters meant for other keyboards (AK820/Ajazz/Royuan and similar JieLi boards).
- Send an OTA loader or RCSP `E1`/`E3` just to probe: staging erases flash before it rejects anything.
- Re-run the October 54-byte `F0` frame scripts (they overrun into USB descriptor callbacks).
- Short pads or use a programmer "unlock" (it may erase the chip).

## What never goes into git

Firmware dumps, decoded firmware, decompiled vendor code, patched images and patch plans (`firmware/`, `output/`, `*.bin`,
plans with firmware bytes), the vendor SDK and toolchains, raw device journals, photos, and this unit's identifiers
(`local/device.json`). `.gitignore` enforces it; check `git status` before every commit.
