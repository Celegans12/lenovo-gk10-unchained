"""Pure, allowlisted GK10 configuration compiler. No device or filesystem I/O.

Evidence: firmware/GK10-Lite-98-app.bin (SHA256 below), reverse table at
0x26649; research/firmware-mods-20261024/{controls,power-wireless,knob-fn-notes}.md;
research/usb-followup/driver/UsbDevice.disasm.txt, constructors 100022B0/10002530.
Commands F0/F6, resets, raw commands and firmware operations are not supported.
"""

APP_SHA256 = "68084a746b5ed74a1f05288e43e3198bca9b93f5014aca475d49c9d56d2d5275"
PREFIX = bytes.fromhex("00 AA 55 CC 33")
ALLOWED_COMMANDS = frozenset((0, 1, 2, 4, 6, 7, 0x0C, 0x0D, 0x0E, 0x10))
MACRO_RECORD_SIZE = 124
MAX_MACRO_EVENTS = 60

# Exact 256-byte HID/internal-code -> one-based matrix index table. Deliberately
# retain the complete evidence, while exposing only named ordinary keyboard keys.
_REVERSE_TABLE = bytes.fromhex(
    "000000000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c"
    "1d1e1f202122232425262728292a2b2c2d2e002f303132333435363738393a3b"
    "3c3d3e3f40416466656742434445464748494a4b4c4d4e4f5051525354555657"
    "58595a5b6e630000000000000000000000000000000000000000000000000000"
    "000000000000006f000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000068"
    "5c5d5e5f6061626d817b7c7a7e7d7f8079788272737475767783848586870000"
)
_KEY_NAMES = {i + 4: chr(65 + i) for i in range(26)}
_KEY_NAMES.update({i + 0x1E: c for i, c in enumerate("1234567890")})
_KEY_NAMES.update(dict(enumerate([
    "Enter", "Escape", "Backspace", "Tab", "Space", "Minus", "Equals",
    "Left bracket", "Right bracket", "Backslash", "Non-US hash", "Semicolon",
    "Apostrophe", "Grave", "Comma", "Period", "Slash", "Caps Lock",
], 0x28)))
_KEY_NAMES.update({i + 0x3A: f"F{i + 1}" for i in range(12)})
_KEY_NAMES.update(dict(enumerate([
    "Print Screen", "Scroll Lock", "Pause", "Insert", "Home", "Page Up",
    "Delete", "End", "Page Down", "Right", "Left", "Down", "Up", "Num Lock",
    "Keypad divide", "Keypad multiply", "Keypad minus", "Keypad plus",
    "Keypad Enter", "Keypad 1", "Keypad 2", "Keypad 3", "Keypad 4", "Keypad 5",
    "Keypad 6", "Keypad 7", "Keypad 8", "Keypad 9", "Keypad 0", "Keypad period",
    "Non-US backslash", "Application",
], 0x46)))
_KEY_NAMES[0x87] = "International 1"
_KEY_NAMES.update(dict(enumerate([
    "Left Ctrl", "Left Shift", "Left Alt", "Left GUI", "Right Ctrl",
    "Right Shift", "Right Alt", "Right GUI",
], 0xE0)))
KEYS = {hid: name for hid, name in _KEY_NAMES.items() if _REVERSE_TABLE[hid]}

_PROFILE_WARNING = (
    "Command 06 selects/reloads lighting profile 1 before this operation; "
    "it can change the current lighting. This follows the vendor sequence."
)
_UNVERIFIED_WARNING = "Host write completion does not confirm device acceptance or persistence."


class ProtocolError(ValueError):
    """An action or packet is outside the supported configuration surface."""


def _fields(values, required, optional=()):
    if type(values) is not dict:
        raise ProtocolError("Values must be an object.")
    missing = set(required) - values.keys()
    unknown = values.keys() - set(required) - set(optional)
    if missing or unknown:
        raise ProtocolError(f"Invalid fields; missing={sorted(missing)}, unknown={sorted(unknown, key=str)}")


def _integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ProtocolError(f"{name} must be an integer from {low} to {high}.")
    return value


def _key(value, name):
    _integer(value, name, 0, 255)
    if value not in KEYS:
        raise ProtocolError(f"{name} HID 0x{value:02X} is unsupported; Fn/internal codes are excluded.")
    return value


def quantize_delay(delay_ms):
    """Return (seven-bit delay code, nominal delay) using firmware scales.

    DLL 10002B00 supplies range cutoffs and floor quantization. Its 1551..3100
    branch divides by100 but sets scale01 (50); use the firmware's correct
    scale10 (100), confirmed at app1B2B8..1B2DC. No live timing claim is made.
    """
    _integer(delay_ms, "delay_ms", 0, 31000)
    if delay_ms <= 310:
        scale, quantum = 0, 10
    elif delay_ms <= 1550:
        scale, quantum = 1, 50
    elif delay_ms <= 3100:
        scale, quantum = 2, 100
    else:
        scale, quantum = 3, 1000
    amount = max(1, delay_ms // quantum)
    return (scale << 5) | amount, amount * quantum


def _events(events):
    if type(events) is not list or not 2 <= len(events) <= MAX_MACRO_EVENTS:
        raise ProtocolError("A macro requires 2..60 balanced key events.")
    held = set()
    data = bytearray()
    quantized = []
    for index, event in enumerate(events):
        _fields(event, ("hid", "release", "delay_ms"))
        hid = _key(event["hid"], f"Event {index + 1} key")
        if type(event["release"]) is not bool:
            raise ProtocolError("release must be a boolean.")
        if event["release"]:
            if hid not in held:
                raise ProtocolError(f"Event {index + 1} releases a key that is not held.")
            held.remove(hid)
        else:
            if hid in held:
                raise ProtocolError(f"Event {index + 1} presses an already held key.")
            held.add(hid)
            if len(held) > 10:
                raise ProtocolError("The firmware macro buffer supports at most 10 held keys.")
        encoded, actual = quantize_delay(event["delay_ms"])
        quantized.append(actual)
        data.extend((hid, encoded | (0x80 if event["release"] else 0)))
    if held:
        raise ProtocolError("Every macro key press must have a matching release.")
    return bytes(data), quantized


def _report(command, payload=b""):
    if command not in ALLOWED_COMMANDS or len(payload) > 54:
        raise ProtocolError("Unsupported configuration command or payload.")
    return PREFIX + bytes((command,)) + bytes(payload) + bytes(59 - len(payload))


def compile_action(action, values):
    """Validate a high-level action and return its previewable, immutable bytes."""
    if type(action) is not str:
        raise ProtocolError("Action must be a supported action name.")
    warnings = [_UNVERIFIED_WARNING]
    experimental = True
    if action in ("remap", "restore_remap"):
        _fields(values, ("bank", "source") if action == "restore_remap" else ("bank", "source", "destination"))
        bank = _integer(values["bank"], "bank", 1, 2)
        source = _key(values["source"], "source")
        destination = source if action == "restore_remap" else _key(values["destination"], "destination")
        reports = [_report(6, b"\x01"), _report(4, bytes((bank, source, destination)))]
        delays = [100, 50]
        summary = f"Bank {bank}: {KEYS[source]} → {KEYS[destination]}"
        experimental = bank != 1
        warnings.append(_PROFILE_WARNING)
        warnings.append("This replaces any macro assigned to this key in the selected bank.")
        if bank == 2:
            warnings.append("Fn bank 2 has static support; built-in Fn shortcuts can take precedence.")
    elif action == "macro":
        _fields(values, ("bank", "trigger", "repeats", "events"))
        bank = _integer(values["bank"], "bank", 1, 2)
        trigger = _key(values["trigger"], "trigger")
        repeats = _integer(values["repeats"], "repeats", 1, 255)
        data, quantized = _events(values["events"])
        record = bytes((bank, trigger, repeats, len(values["events"]))) + data
        record = record.ljust(MACRO_RECORD_SIZE, b"\x00")
        reports = [_report(6, b"\x01")] + [_report(i, record[i * 54:(i + 1) * 54]) for i in range(3)]
        delays = [100, 10, 10, 100]
        summary = f"Bank {bank}: {KEYS[trigger]}, {len(values['events'])} events × {repeats}"
        warnings.extend((_PROFILE_WARNING,
            "Macro timing is quantized; nominal delays (ms): " + ", ".join(map(str, quantized)) + ".",
            "Runtime timing and host rollover are unverified; text depends on the host keyboard layout.",
            "The 100ms scale follows firmware; the vendor DLL mislabels that scale as 50ms."))
    elif action == "lighting":
        _fields(values, ("profile", "mode", "brightness", "speed", "color"))
        profile = _integer(values["profile"], "profile", 1, 3)
        mode = _integer(values["mode"], "mode", 0, 12)
        brightness = _integer(values["brightness"], "brightness", 0, 4)
        speed = _integer(values["speed"], "speed", 0, 4)
        color = _integer(values["color"], "color", 0, 7)
        reports = [_report(6, bytes((profile,))), _report(7, bytes((mode, brightness, speed, 0, color)))]
        delays = [100, 50]
        summary = f"Lighting profile {profile}: mode {mode}, brightness {brightness}, speed {speed}, color {color}"
        warnings.extend((f"Command 06 selects/reloads lighting profile {profile} before applying settings.",
            "Earlier command 07 trials completed host writes without a visible lighting change."))
    elif action == "power":
        _fields(values, (), ("sleep", "debounce"))
        if not values:
            raise ProtocolError("Provide sleep, debounce, or both.")
        reports, parts = [], []
        for name, command, high in (("sleep", 0x0C, 4), ("debounce", 0x0D, 3)):
            if name in values:
                value = _integer(values[name], name, 1, high)
                reports.append(_report(command, bytes((value,))))
                parts.append(f"{name} preset {value}")
        delays = [50] * len(reports)
        summary = "; ".join(parts)
        warnings.append("Sleep values are raw presets, not verified minutes; preset 4 is finite. Debounce is not polling rate.")
    elif action == "fn_mode":
        _fields(values, ("latch",))
        if type(values["latch"]) is not bool:
            raise ProtocolError("latch must be a boolean.")
        reports, delays = [_report(0x10, bytes((int(values["latch"]),)))], [50]
        summary = "User Fn bank: " + ("latch" if values["latch"] else "hold")
        warnings.append("This selects user-bank hold/latch policy, clears the current latch, and is not universal F-row lock.")
    elif action == "status":
        _fields(values, ())
        reports, delays = [_report(0x0E)], [0]
        summary, experimental, warnings = "Read battery/link status (command 0E)", False, []
    else:
        raise ProtocolError(f"Unsupported action: {action!r}")
    return {"action": action, "summary": summary, "experimental": experimental,
            "warnings": warnings, "reports": reports, "delays_ms": delays}


def validate_plan(plan):
    """Validate the entire group before transport opens a handle.

    Enforce command order, exact lengths/zero padding, parameter bounds, macro
    balance, metadata classification and bounded pauses even for caller-built
    plans. Return a frozen report/delay snapshot to prevent caller mutation.
    """
    _fields(plan, ("action", "summary", "experimental", "warnings", "reports", "delays_ms"))
    if type(plan["summary"]) is not str or type(plan["experimental"]) is not bool:
        raise ProtocolError("Malformed plan metadata.")
    if type(plan["warnings"]) is not list or any(type(x) is not str for x in plan["warnings"]):
        raise ProtocolError("Malformed plan warnings.")
    reports, delays = plan["reports"], plan["delays_ms"]
    if type(reports) is not list or not 1 <= len(reports) <= 4:
        raise ProtocolError("Invalid report group length.")
    if type(delays) is not list or len(delays) != len(reports):
        raise ProtocolError("Each report requires a bounded post-write delay.")
    reports, delays = tuple(reports), tuple(delays)
    for report in reports:
        if type(report) is not bytes or len(report) != 65 or report[:5] != PREFIX:
            raise ProtocolError("Every report must be exactly 65 bytes with report ID 00 and AA55CC33 header.")
        if report[5] not in ALLOWED_COMMANDS:
            raise ProtocolError("Command is outside the normal configuration allowlist.")
    for delay in delays:
        _integer(delay, "Post-write delay", 0, 100)
    action = plan["action"]
    commands = tuple(r[5] for r in reports)
    if action in ("remap", "restore_remap") and commands == (6, 4):
        bank, source, destination = reports[1][6:9]
        values = {"bank": bank, "source": source}
        if action == "remap":
            values["destination"] = destination
        expected = compile_action(action, values)
    elif action == "macro" and commands == (6, 0, 1, 2):
        if reports[0] != _report(6, b"\x01") or any(reports[3][22:]):
            raise ProtocolError("Macro final chunk contains only 16 stored bytes; remaining bytes must be zero.")
        if any(reports[1][60:]) or any(reports[2][60:]):
            raise ProtocolError("Macro report padding must be zero.")
        record = reports[1][6:60] + reports[2][6:60] + reports[3][6:22]
        bank, trigger, repeats, count = record[:4]
        _integer(count, "Macro event count", 2, 60)
        if any(record[4 + count * 2:]):
            raise ProtocolError("Unused macro storage must be zero.")
        events = []
        for index in range(count):
            hid, code = record[4 + index * 2:6 + index * 2]
            amount = code & 31
            if amount == 0:
                raise ProtocolError("Macro delay amount must be nonzero.")
            nominal = amount * (10, 50, 100, 1000)[(code >> 5) & 3]
            events.append({"hid": hid, "release": bool(code & 128), "delay_ms": nominal})
        expected = compile_action("macro", {"bank": bank, "trigger": trigger, "repeats": repeats, "events": events})
        # Multiple representations can encode one nominal delay. Validation has
        # checked each representation; do not require re-quantized byte equality.
        expected["reports"] = list(reports)
    elif action == "lighting" and commands == (6, 7):
        profile = reports[0][6]
        mode, brightness, speed, _, color = reports[1][6:11]
        expected = compile_action(action, dict(profile=profile, mode=mode, brightness=brightness, speed=speed, color=color))
    elif action == "power" and commands in ((0x0C,), (0x0D,), (0x0C, 0x0D)):
        expected = compile_action(action, {"sleep" if r[5] == 0x0C else "debounce": r[6] for r in reports})
    elif action == "fn_mode" and commands == (0x10,):
        _integer(reports[0][6], "latch byte", 0, 1)
        expected = compile_action(action, {"latch": bool(reports[0][6])})
    elif action == "status" and commands == (0x0E,):
        expected = compile_action(action, {})
    else:
        raise ProtocolError("Report sequence does not match a supported action.")
    if tuple(expected["reports"]) != reports or tuple(expected["delays_ms"]) != delays:
        raise ProtocolError("Report fields, padding or delays do not match the supported action.")
    if expected["experimental"] != plan["experimental"]:
        raise ProtocolError("The plan has an incorrect experimental classification.")
    return reports, delays
