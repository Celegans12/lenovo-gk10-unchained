# GK10 Companion

A small native Windows companion for this Lenovo GK10 Lite. It uses Tk/ttk
and the existing Python runtime; it has no local web server or browser shell.

Double-click **Launch.cmd** for the real app, or **Demo.cmd** to explore
the interface with simulated devices. Both launch without a console window.

## What it does

- Shows saved or live Bluetooth battery diagnostics with clearly labelled
  target percentage, reported percentage, raw sensor units and sampling state.
- Maintains local observation history and an operation log.
- Builds and previews onboard normal/Fn remaps and bounded macros.
- Sends supported normal settings through the selected USB keyboard or
  verified 2.4 GHz receiver, only after an explicit Apply action.
- Offers native lighting, sleep/debounce/Fn options with confidence labels.
- Previews eight-slot lighting on screen without sending RGB frames.
- Saves, imports and exports local profile drafts. Loading a draft never
  applies it to the keyboard.
- Explains knob, display, tap/hold and custom onboard-effect proposals that
  still require a firmware modification.

Startup loads saved observations and drafts only. Refresh devices reads HID
metadata. Live Bluetooth reads require BT mode and unplugged USB; settings
writes need USB or the receiver. The app does not provide Bluetooth
configuration, firmware flashing, resets, bootloader entry or raw commands.

## Using it

1. On **Dashboard**, distinguish saved history from a new live observation.
   For a battery read leave the switch at BT and unplug the cable, confirm
   those two facts, then choose the read action.
2. To configure, connect the cable or the recorded receiver and refresh the
   interface list. Select the exact target. Cable settings may require the
   switch at OFF; keep that separate from an unplugged battery experiment.
3. Choose settings, inspect the preview, and Apply explicitly. Static-only
   features require the experimental-settings opt-in. The log says sent and
   unverified because these commands have no established settings readback.
4. Export useful drafts from Profiles. A profile describes intended settings,
   not a backup read from the keyboard.

Macro records support at most **60 press/release events** (normally 30 complete
taps); modifiers consume events too. Delays are quantized to firmware-supported
values. Preserve balanced releases. Onboard lighting command 07 exists but
previous visible tests were inconclusive. Fn bank 2 and timing options have
code evidence with limited hardware testing. Sleep presets deliberately avoid
inventing calibrated minute labels. Debounce is not polling rate.

The RGB streaming handler has a verified 54-byte copy overlapping adjacent
USB state after a 24-byte active color buffer. Streaming is therefore absent
from this app. The on-screen preview sends nothing. New knob/display/effect
patches are research items until separately implemented and reviewed.

The telemetry window is a fragmented, non-atomic RAM read. A target is not
the reported percentage; accessor sensor units are not validated battery-pack
volts. Never derive an average from the separately changing count and sum.

## Files and dependencies

Live data, drafts and logs stay under `data/live/`; demo data is separate under
`data/demo/`. The application needs this workspace's preserved reader/identity
files and SHA pins. Moving only the companion folder elsewhere will not carry
those dependencies. A later standalone package would need a reviewed export
of those dependencies.

Runtime: `../research/no-adapter-20261020/ble-tools/.venv/Scripts/pythonw.exe`.
The only newly added dependency is **hidapi 0.15.0** (a 67 KiB Windows wheel).
Existing WinRT packages perform the already-reviewed Bluetooth reads.
HID API reference: <https://github.com/trezor/cython-hidapi>.

From this folder, using the same Python runtime, `-m unittest discover -v`
runs offline tests with fake transports. `app.py --smoke-test` constructs the
native window withdrawn with a demo-only service. Neither test applies settings.

Validation on 2026-10-24: all 77 offline and GUI tests passed, the demo window
constructed successfully, and one live read-only Bluetooth observation was
saved. The real window launched and responded normally. Hardware configuration
changes were not applied during development. Details: `qa/validation-20261024.json`.

Firmware analysis: `../research/firmware-mods-20261024/FINDINGS.md`.
