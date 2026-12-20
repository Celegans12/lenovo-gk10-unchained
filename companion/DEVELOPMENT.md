# Companion implementation contract

Native Tk/ttk Windows application, using the existing Python runtime at
`research/no-adapter-20261020/ble-tools/.venv/Scripts/python.exe`.
`hidapi==0.15.0` is installed there; WinRT Bluetooth dependencies already exist.
No server, firmware flasher, arbitrary command input, RGB streaming, bootloader
entry, reset or driver installation is part of this app. Default startup loads
saved observations and local profiles only. Explicit UI actions own live reads
and normal settings writes. Settings have no verified readback/acknowledgement.

## Ownership

- Protocol lane: protocol.py, hid_transport.py, test_protocol.py, test_hid_transport.py.
- Telemetry/storage lane: telemetry.py, store.py, test_telemetry.py, test_store.py.
- GUI lane: gui.py only, plus optional GUI-only test file.
- Root: service.py, app.py, launchers, README, integration tests and release.

Modules use local imports (`import protocol`, not a package installation).
They must import without enumerating, opening or reading any device.

## Protocol and HID API

`protocol.KEYS`: dict of integer HID usage to human-readable name.
`protocol.compile_action(action, values)` returns a dict:
`{action, summary, experimental, warnings, reports: [bytes65], delays_ms: [int]}`.
Each delay is the pause AFTER the corresponding report. All plans are normal
AA55CC33 configuration reports. Strictly reject unknown fields/actions/ranges,
RGB F0/F6, resets, firmware/raw output. Actions:

- remap: bank 1 or 2, source int, destination int.
- restore_remap: bank 1 or 2, source int (destination becomes source).
- macro: bank 1 or 2, trigger int, repeats 1..255, events list of
  `{hid:int, release:bool, delay_ms:int}`; at most60 balanced events.
- lighting: profile 1..3, mode 0..12, brightness/speed 0..4, color 0..7.
- power: sleep 1..4 and debounce 1..3 (either or both optional, at leastone).
- fn_mode: latch bool.
- status: no values. This is read-only status query command0E.

All except established bank1 remap/restore/status are experimental (static
support, limited live validation). Profile-selection command06 has a lighting
side effect and must be disclosed if included by a plan. Do not call it a
programming-unlock step. Macro buffers store124bytes, not162; chunk3 has16bytes.

`hid_transport.discover()` returns list of public device dicts:
`{id:str, name:str, transport:'usb'|'receiver', vid:int, pid:int, serial:str}`.
Keep native path private. Require VID1A2C, PIDB001/8FFF, vendor usageFF02/2,
correct interface; shared8FFF receiver also needs the recorded GK10 serial.
Use the installed hid API, no ctypes firmware/SCSI code. Enumeration is only
metadata. `hid_transport.send_plan(device_id, plan)` rechecks identity before
open, sends once with no retry, validates exact report shape/allowlist, and
returns `{status:'sent_unacknowledged', report_count:int, message:str}`.
On partial/uncertain writes stop the group and disclose how many completed.
`hid_transport.read_status(device_id)` sends only0E, then a bounded read;
returns parsed `{battery_percent, link_raw, charging_raw,...}` or an error.
No constructors/device imports perform I/O. Tests use fake HID APIs.

## Telemetry/storage API

`telemetry.read_once(confirm_bt:bool, confirm_unplugged:bool)` uses the existing
exact SHA-pinned wide reader plus standard Battery Level reader, in sequence,
with no writes/scans/pairing/subscriptions. Both confirmations required. Return
normalized record `{timestamp:ISO-UTC, source:'live', reported_percent:int|None,
target_percent:int|None, sensor_sample:int|None, direction:int|None,
sample_count:int|None, smoothing_count:int|None, reference:int|None,
fields:dict, warnings:list[str], raw:dict}`. Target != reported percentage;
sensor units != pack volts; fragmented snapshots != coherent averages.
`telemetry.saved_observations()` loads historical wide receipts, labels
`source:'saved'`, pairs standard Battery Level only with nearby timestamp (never
invents contemporaneous reported%). `telemetry.demo_observations()` is explicitly
demo data, never mixed into live history. `telemetry.extra_fields(payload_hex)`
may decode only evidence-backed brightness/idle fields in the384byte window.

`store.Store(directory)` has:
`append_history(record)`, `history(limit=120)`, `log(level,message,**details)`,
`activity(limit=200)`, `save_profile(name,data)`, `list_profiles()`,
`load_profile(id)`, `export_profile(id,path)`, `import_profile(path)`.
Profiles are plans, not a readback of the keyboard. Schema version1, fields:
`mappings:[{bank,source,destination}]`, `macros:[{bank,trigger,repeats,events}]`,
`lighting:{profile,mode,brightness,speed,color}`, `power:{sleep,debounce}`,
`fn_mode:{latch}`. Omitted sections allowed; unknown or malformed fields rejected.
Imported data is validated before saving and never applied automatically.
Return profile dict `{id,name,updated_at,schema_version:1,data}`.
Store operations never send device commands.

## Root service API consumed by GUI

`CompanionService(demo=False, data_dir=None)` exposes:

- discover() -> list of public device dicts.
- history(limit=120) -> normalized observation list (saved captures as fallback).
- read_bluetooth(confirm_bt,confirm_unplugged) -> normalized record, also saved.
- read_usb(device_id) -> parsed status, also logged.
- preview(action,values) -> plan with reports converted to hex strings.
- apply(action,values,device_id,allow_experimental=False) -> sent result, logged.
- list_profiles()/save_profile(name,data)/load_profile(id)/export_profile(id,path)/import_profile(path).
- activity(limit=200) -> entries.

Only service calls device operations; GUI work uses one background queue/worker
so native I/O never freezes Tk. No startup device access or auto-polling. If
polling is added, explicit opt-in, >=30sec interval, no overlap, stops on close.
Demo service never invokes live transport or Bluetooth APIs.

## GUI

`gui.CompanionApp(root, service)` constructs the window, no mainloop in import.
Tabs: Dashboard, Keys, Macros, Lighting, Power, Firmware Lab, Profiles, Activity.
Use a polished compact dark or neutral ttk theme, clear confidence badges and
inline feedback. Bluetooth reads require BT+USB-unplugged confirmations.
Settings need explicit selected USB/receiver and explicit Apply; never silently
apply an imported/loaded preset. Experimental writes require an explicit
session opt-in. UI must distinguish saved/demo/live and sent/unverified states.
Lighting includes an8-slot screen-only preview; RGB streaming is unavailable
because of the proven copy overlap. Knob/display/tap-hold/onboard animation
mods are inspectable proposals with clear firmware-required status, not fake
working Apply buttons. Provide local JSON profiles and operation logs.
