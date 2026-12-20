# GK10 Lite 98 keyboard firmware project

Start every session by reading `wiki/README.md`, then `wiki/status.md` and the pages for the task.

- The wiki is the project's memory. When you find, verify, decide or rule something out, update the page
  that owns that fact and add a dated line to `wiki/log.md` in the same session. Follow the evidence
  rules in `wiki/README.md` (`[device]`, `[static]`, `[notes]`, `[hypothesis]`, with sources).
- If the firmware, decompile or a fresh measurement disagrees with the wiki or an older note, follow the
  evidence and correct the page.
- Never write to the keyboard (flash, settings, lighting, remap) without the user's explicit go-ahead for
  that specific write. Read `wiki/device-and-access.md` before any device interaction.
- Decompile work: `research/full-decompile-20261204/` (rebuild with `run-ghidra.ps1`; names go in
  `naming/*.tsv`, never in the Ghidra GUI). After any change to Ghidra's JieLi language files, rerun the
  checks listed in `wiki/decompile.md`.
- This folder is the git repo `Celegans12/gk10-re` with an **allowlist** `.gitignore`: nothing is tracked unless listed
  there. Never commit firmware, decoded/decompiled vendor code, patched images or plans, the SDK/toolchains, raw device
  journals, photos or this unit's identifiers (they live in `local/device.json`). Check `git status` before committing;
  no AI attribution lines in commits or PRs. Repo homepage: `README.md`; summaries: `FINDINGS.md`, `SAFETY.md`.
