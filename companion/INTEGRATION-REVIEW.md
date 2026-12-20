# GK10 Companion integration review

Reviewed on 2026-10-24. **No blocking correctness issue remains in the reviewed scope.** This is an offline code and behavior review, not validation of device acceptance or persistence.

## Scope and result

Read `DEVELOPMENT.md`, `service.py`, `protocol.py`, `hid_transport.py`, `telemetry.py`, `store.py`, `app.py`, and `gui.py`. A second reviewer audited and ran the five unit-test modules. No implementation file was changed by this reviewer.

| Boundary | Evidence and conclusion |
| --- | --- |
| Startup and demo | Imports and constructors do not call HID discovery/read/write or live Bluetooth functions. GUI startup queues history, profile, and activity reads only. Demo branches return simulated devices/results. A withdrawn demo GUI run with forbidden-device sentinels passed. Local data-directory creation is expected filesystem activity, not a keyboard write. |
| Device identity | `hid_transport._qualified` requires VID `1A2C`, PID `B001` or `8FFF`, usage page `FF02`, usage `2`, interface `0`, and a nonempty byte path. Receiver `8FFF` additionally requires the receiver serial from `local/device.json`. `_open_verified` resolves the opaque identity before and after opening the exact path and checks the receiver handle serial before sending. |
| Allowlist | `protocol.validate_plan` validates the complete report group before transport opens a handle: exact 65-byte framing, supported sequence, parameter bounds, padding, bounded delays, macro balance, and experimental classification. Only commands `00/01/02/04/06/07/0C/0D/0E/10` are accepted. F0/F6, raw reports, reset, bootloader, and flash actions are absent. |
| Preview and Apply | GUI Apply requires a matching action/value preview and explicit selected device. A missing or stale preview compiles a preview and returns without applying. Editor and target changes invalidate it. Experimental opt-in defaults off and is checked again by the service. Command 06 lighting side effects appear in previews. |
| Partial writes and success claims | Each report is written once. Short, non-integer, or exceptional writes stop the group with completed/attempted counts and no retry. Successful settings return `sent_unacknowledged`; GUI labels them `SENT · UNVERIFIED`. Local logging failure does not turn a completed write into a retry. Closing waits for the current operation to finish and cancels queued work. |
| Failed Bluetooth receipt | An unsuccessful wide receipt produces no decoded sensor/target fields. Service marks it `ok: false`, `read_incomplete`, and logs a warning. GUI displays the incomplete message and missing sensor value. A nearby independently successful Battery Level result can still be retained with its separate timestamp/provenance. |
| Local profiles | Save/import/load use schema validation and local storage only. GUI loading fills editors/staged data and invalidates previews; it never calls Apply. Import does not load or apply automatically. Profiles are described as intended settings rather than device readback. |

## Verification performed

- **70 unit tests passed in 2.578 seconds**, exit code 0, using the existing Python runtime. The audit wrapper blocked real HID enumeration/device creation, native Bluetooth/registry imports, and real preserved-reader loading. Tests used fake APIs and temporary persistence directories; no outer saved-observation patch was needed on the final run.
- Meaningful cases cover malformed/forbidden plans before handle access, identity changes, partial and uncertain writes without retries, unacknowledged success, confirmation/USB-presence gates, incomplete BLE receipts, profile validation, and local storage behavior.
- A separate **withdrawn Tk demo integration check passed** using temporary data and sentinels on `hid_transport._get_hid_api`, `telemetry._load_readers`, and `telemetry.read_once`. It exercised: startup with no selected device and opt-in off; preview-only first Apply; one simulated second Apply; editor invalidation; experimental blocking; local profile save/load; an injected partial-write error; and an injected failed Bluetooth record. All sentinels remained untouched. This used no computer-use tools, screenshots, or browser.

## Resolved finding

The original service startup test reached the production saved-history decoder loader. The owner updated `test_service.py:19` to stub `telemetry.saved_observations` and trap `hid_transport.read_status`, in addition to the existing device-operation traps. The final full test run passed with this isolation fix.

## Limits

- This reviewer did not enumerate, open, read, or write a real device and did not invoke the preserved native/Bluetooth readers. The owner's separate live read-only integration check is outside this review's independently observed evidence.
- The normal startup saved-history decoder path was stubbed in the isolated service test. Its pinned-reader execution and underlying reader internals were not exercised here.
- No settings, macro timing, Fn behavior, lighting effect, persistence, or firmware modification was tested on hardware. Host write completion remains insufficient evidence of device acceptance.
- The review checked identity and packet constraints against the companion contract; it did not independently rederive the approved receiver identity, firmware protocol, or RAM field meanings from the research sources. HID test fixtures reuse implementation identity constants, so those tests establish filter consistency rather than independent provenance.
- Store unit tests substitute a compiler for storage/schema isolation. Actual compiler integration is additionally exercised by service tests and the demo profile smoke, but those checks are not exhaustive for every possible profile combination.
- The withdrawn GUI check verifies behavior and construction, not visual layout. Subsequent GUI-only session-checkbox or animation scheduling edits should retain the established preview/apply boundaries; final owner validation applies to those later edits.
