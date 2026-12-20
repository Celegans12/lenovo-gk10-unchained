"""Shared helpers for the GK10 Lite 98 table extractors (offline, read-only).

All extractors read firmware/GK10-Lite-98-app.bin. Locations (addresses, code sites) are
evidence pointers taken from the 2026-12-04 decompile; every value is read from the .bin.
Runtime address = app-file offset + 0x1E00120. The RAM .data image starts at file offset
0x286FC and is copied to RAM 0x0 (so RAM X -> file 0x286FC + X).
"""
import csv
import hashlib
import json
import os
import re
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
BIN_PATH = os.path.join(ROOT, 'firmware', 'GK10-Lite-98-app.bin')
DECOMP_DIR = os.path.normpath(os.path.join(HERE, '..', 'output'))
DECOMP_C = os.path.join(DECOMP_DIR, 'GK10-Lite-98-app.decompiled.c')
SDK_DIR = os.path.join(ROOT, 'research', 'sdk-ac63', 'src-v2.4.0')

BASE = 0x1E00120
DATA_FILE_OFF = 0x286FC
EXPECTED_SHA256 = '68084a746b5ed74a1f05288e43e3198bca9b93f5014aca475d49c9d56d2d5275'

_bin = None


def fw():
    global _bin
    if _bin is None:
        with open(BIN_PATH, 'rb') as f:
            _bin = f.read()
        h = hashlib.sha256(_bin).hexdigest()
        if h != EXPECTED_SHA256:
            raise SystemExit(f'unexpected app image {h}; these extractors expect the original app')
    return _bin


def off(addr):
    """Flash runtime address -> file offset."""
    if addr >= BASE:
        return addr - BASE
    raise ValueError(hex(addr))


def rd(addr, n):
    o = off(addr)
    return fw()[o:o + n]


def ram_data(ram_addr, n):
    o = DATA_FILE_OFF + ram_addr
    return fw()[o:o + n]


def u8(addr):
    return rd(addr, 1)[0]


def u16(addr):
    return struct.unpack('<H', rd(addr, 2))[0]


def u32(addr):
    return struct.unpack('<I', rd(addr, 4))[0]


def cstr(addr, maxlen=64):
    b = rd(addr, maxlen)
    return b.split(b'\0', 1)[0].decode('latin-1')


def hexs(b):
    return ' '.join(f'{x:02X}' for x in b)


# --- pi32v2 immediate decoders (encodings checked against instructions.tsv) -----------------
def mov_imm8(addr):
    """2-byte 'mov rN,#imm8' (rN = r0..r7): b0 = 01hh hrrr, b1 = 001h llll;
    imm = hhh:h:llll. Returns (imm, reg)."""
    b0, b1 = rd(addr, 2)
    if (b0 & 0xC0) != 0x40 or (b1 >> 5) != 1:
        raise ValueError(f'no mov #imm8 at {addr:#x}: {b0:02x} {b1:02x}')
    hi = (((b0 >> 3) & 7) << 1) | ((b1 >> 4) & 1)
    return (hi << 4) | (b1 & 0xF), b0 & 7


_listing = None


def listing_imm(addr):
    """Immediate printed by the Ghidra listing (output/instructions.tsv) at addr, or None."""
    global _listing
    if _listing is None:
        _listing = {}
        path = os.path.join(DECOMP_DIR, 'instructions.tsv')
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                for line in f:
                    p = line.rstrip('\n').split('\t')
                    if len(p) >= 3 and re.fullmatch('[0-9a-f]{8}', p[0]):
                        _listing[int(p[0], 16)] = p[2]
    t = _listing.get(addr)
    if t is None:
        return None
    m = re.findall(r'#(-?0x[0-9a-f]+)', t)
    return int(m[-1], 16) if m else None


def _checked(addr, v):
    ref = listing_imm(addr)
    if ref is not None and ref != v:
        raise ValueError(f'decoded {v:#x} at {addr:#x} but the listing shows {ref:#x}')
    return v


def mov_imm16(addr):
    """4-byte 'mov rN,#imm16' (xx E0 lo hi)."""
    b = rd(addr, 4)
    if b[1] != 0xE0:
        raise ValueError(f'no mov #imm16 at {addr:#x}: {hexs(b)}')
    return _checked(addr, b[2] | (b[3] << 8))


def mov_imm32(addr):
    """6-byte 'mov rN,#imm32' (Cx FF imm32le)."""
    b = rd(addr, 6)
    if b[1] != 0xFF or (b[0] & 0xF0) != 0xC0:
        raise ValueError(f'no mov #imm32 at {addr:#x}: {hexs(b)}')
    return struct.unpack('<I', b[2:6])[0]


def cmp_imm12(addr):
    """6-byte compare-and-branch with 12-bit immediate (xx FF imm16 ...)."""
    b = rd(addr, 6)
    if b[1] != 0xFF:
        raise ValueError(f'no cmp #imm at {addr:#x}: {hexs(b)}')
    return _checked(addr, (b[2] | (b[3] << 8)) & 0xFFF)


# --- output helpers ----------------------------------------------------------------------------
def out_path(name):
    return os.path.join(HERE, name)


def write_csv(name, rows, fields=None):
    if fields is None:
        fields = list(rows[0].keys()) if rows else []
    with open(out_path(name), 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        for r in rows:
            w.writerow(r)
    print(f'  wrote {name} ({len(rows)} rows)')


def write_json(name, obj):
    with open(out_path(name), 'w', encoding='utf-8') as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write('\n')
    print(f'  wrote {name}')


def write_text(name, text):
    with open(out_path(name), 'w', encoding='utf-8') as f:
        f.write(text)
    print(f'  wrote {name}')


def hx(v, w=2):
    return f'0x{v:0{w}X}'


# --- decompile helpers ---------------------------------------------------------------------------
_dec = None


def decompile_text():
    global _dec
    if _dec is None:
        with open(DECOMP_C, encoding='utf-8', errors='replace') as f:
            _dec = f.read()
    return _dec


def decompile_function(name):
    """Return the body text of the first decompiled function called `name`."""
    t = decompile_text()
    m = re.search(r'^[^\n]*\b' + re.escape(name) + r'\([^\n]*\)\s*\n\{', t, re.M)
    if not m:
        raise KeyError(name)
    i = m.end()
    depth = 1
    j = i
    while depth and j < len(t):
        c = t[j]
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
        j += 1
    return t[m.start():j]


def iter_decompile_functions():
    """Yield (address, name, body) for each '/* ===== addr name ===== */' section."""
    t = decompile_text()
    heads = list(re.finditer(r'^/\* ===== ([0-9a-f]{8}) (\S+) ===== \*/', t, re.M))
    for k, m in enumerate(heads):
        end = heads[k + 1].start() if k + 1 < len(heads) else len(t)
        yield int(m.group(1), 16), m.group(2), t[m.end():end]


# --- HID usage names (USB HID Usage Tables 1.5, keyboard page 0x07) -----------------------------
_KB = {
    0x00: '(none)', 0x01: 'ErrorRollOver', 0x02: 'POSTFail', 0x03: 'ErrorUndefined',
    0x28: 'Enter', 0x29: 'Esc', 0x2A: 'Backspace', 0x2B: 'Tab', 0x2C: 'Space', 0x2D: '-',
    0x2E: '=', 0x2F: '[', 0x30: ']', 0x31: '\\', 0x32: 'NonUS #', 0x33: ';', 0x34: "'",
    0x35: '`', 0x36: ',', 0x37: '.', 0x38: '/', 0x39: 'CapsLock',
    0x46: 'PrintScreen', 0x47: 'ScrollLock', 0x48: 'Pause', 0x49: 'Insert', 0x4A: 'Home',
    0x4B: 'PageUp', 0x4C: 'Delete', 0x4D: 'End', 0x4E: 'PageDown', 0x4F: 'Right', 0x50: 'Left',
    0x51: 'Down', 0x52: 'Up', 0x53: 'NumLock', 0x54: 'KP /', 0x55: 'KP *', 0x56: 'KP -',
    0x57: 'KP +', 0x58: 'KP Enter', 0x59: 'KP 1', 0x5A: 'KP 2', 0x5B: 'KP 3', 0x5C: 'KP 4',
    0x5D: 'KP 5', 0x5E: 'KP 6', 0x5F: 'KP 7', 0x60: 'KP 8', 0x61: 'KP 9', 0x62: 'KP 0',
    0x63: 'KP .', 0x64: 'NonUS \\', 0x65: 'Application', 0x66: 'Power', 0x67: 'KP =',
    0x85: 'KP ,', 0x87: 'Intl1 (Ro)', 0x88: 'Intl2 (Kana)', 0x89: 'Intl3 (Yen)',
    0x8A: 'Intl4 (Henkan)', 0x8B: 'Intl5 (Muhenkan)', 0x90: 'Lang1 (Hangul)',
    0x91: 'Lang2 (Hanja)',
    0xE0: 'LCtrl', 0xE1: 'LShift', 0xE2: 'LAlt', 0xE3: 'LGUI', 0xE4: 'RCtrl', 0xE5: 'RShift',
    0xE6: 'RAlt', 0xE7: 'RGUI',
}
for _i in range(26):
    _KB[0x04 + _i] = chr(ord('A') + _i)
for _i, _c in enumerate('1234567890'):
    _KB[0x1E + _i] = _c
for _i in range(12):
    _KB[0x3A + _i] = f'F{_i + 1}'
for _i in range(12):
    _KB[0x68 + _i] = f'F{_i + 13}'

# Firmware-internal codes 0xDF..0xFD (not HID keyboard usages): Fn and consumer keys.
INTERNAL_NAMES = {0xDF: 'Fn (internal)'}

CONSUMER_NAMES = {
    0x006F: 'Display Brightness Up', 0x0070: 'Display Brightness Down', 0x00B5: 'Next Track',
    0x00B6: 'Previous Track', 0x00B7: 'Stop', 0x00CD: 'Play/Pause', 0x00CF: 'Voice Command',
    0x00E2: 'Mute', 0x00E9: 'Volume Up', 0x00EA: 'Volume Down',
    0x0183: 'AL Consumer Control Config (media player)', 0x018A: 'AL Email Reader',
    0x0192: 'AL Calculator', 0x0194: 'AL Local Machine Browser (This PC)',
    0x0221: 'AC Search', 0x0223: 'AC Home', 0x0224: 'AC Back', 0x0225: 'AC Forward',
    0x0226: 'AC Stop', 0x0227: 'AC Refresh', 0x022A: 'AC Bookmarks',
    0x029F: 'AC Desktop Show All Windows', 0x02A0: 'AC Desktop Show All Applications',
}


def key_name(code, consumer_map=None):
    if code in _KB:
        return _KB[code]
    if consumer_map and code in consumer_map:
        u = consumer_map[code]
        return f'[{CONSUMER_NAMES.get(u, "consumer")} {u:#06x}]'
    if code in INTERNAL_NAMES:
        return INTERNAL_NAMES[code]
    if 0x04 <= code <= 0xE7:
        return f'HID {code:#04x}'
    return f'internal {code:#04x}'


# --- HID report descriptor decoder ------------------------------------------------------------------
_MAIN = {0x8: 'Input', 0x9: 'Output', 0xB: 'Feature', 0xA: 'Collection', 0xC: 'End Collection'}
_GLOBAL = {0x0: 'Usage Page', 0x1: 'Logical Minimum', 0x2: 'Logical Maximum',
           0x3: 'Physical Minimum', 0x4: 'Physical Maximum', 0x5: 'Unit Exponent', 0x6: 'Unit',
           0x7: 'Report Size', 0x8: 'Report ID', 0x9: 'Report Count', 0xA: 'Push', 0xB: 'Pop'}
_LOCAL = {0x0: 'Usage', 0x1: 'Usage Minimum', 0x2: 'Usage Maximum'}
_PAGES = {0x01: 'Generic Desktop', 0x07: 'Keyboard/Keypad', 0x08: 'LED', 0x0C: 'Consumer',
          0xFF01: 'Vendor 0xFF01', 0xFF02: 'Vendor 0xFF02'}
_COLL = {0: 'Physical', 1: 'Application', 2: 'Logical'}
_GD = {0x01: 'Pointer', 0x02: 'Mouse', 0x06: 'Keyboard', 0x80: 'System Control',
       0x81: 'System Power Down', 0x82: 'System Sleep', 0x83: 'System Wake Up'}


def _main_flags(v):
    bits = ['Data' if not v & 1 else 'Const', 'Array' if not v & 2 else 'Var',
            'Abs' if not v & 4 else 'Rel']
    return ','.join(bits)


def hid_report_parse(desc):
    """Return (items, end_offset, reports). Stops after the last top-level End Collection
    once a following byte is 0 or the buffer ends."""
    items = []
    i = 0
    depth = 0
    page = 0
    state = {'size': 0, 'count': 0, 'id': 0, 'page': 0}
    reports = {}
    local_usages = []
    while i < len(desc):
        b = desc[i]
        if b == 0 and depth == 0 and items:
            break
        size = [0, 1, 2, 4][b & 3]
        typ = (b >> 2) & 3
        tag = b >> 4
        data = desc[i + 1:i + 1 + size]
        val = int.from_bytes(data, 'little') if size else 0
        sval = int.from_bytes(data, 'little', signed=True) if size else 0
        text = ''
        if typ == 0:
            name = _MAIN.get(tag, f'Main {tag:#x}')
            if tag == 0xA:
                text = f'{name} ({_COLL.get(val, hex(val))})'
                depth += 1
            elif tag == 0xC:
                text = name
                depth -= 1
            else:
                text = f'{name} ({_main_flags(val)})'
                key = (state['id'], name)
                rep = reports.setdefault(key, {'report_id': state['id'], 'kind': name, 'bits': 0,
                                               'fields': []})
                rep['bits'] += state['size'] * state['count']
                rep['fields'].append({'page': state['page'], 'size': state['size'],
                                      'count': state['count'], 'flags': _main_flags(val),
                                      'usages': list(local_usages)})
            local_usages = []
        elif typ == 1:
            name = _GLOBAL.get(tag, f'Global {tag:#x}')
            if tag == 0x0:
                state['page'] = val
                text = f'{name} ({_PAGES.get(val, hex(val))})'
            else:
                v = sval if tag in (1, 3) else val
                if tag in (1, 2) and size == 1 and tag == 2 and val > 0x7F:
                    v = val
                text = f'{name} ({v})'
                if tag == 0x7:
                    state['size'] = val
                elif tag == 0x8:
                    state['id'] = val
                elif tag == 0x9:
                    state['count'] = val
        elif typ == 2:
            name = _LOCAL.get(tag, f'Local {tag:#x}')
            label = hex(val)
            if state['page'] == 1 and val in _GD:
                label = f'{_GD[val]} {val:#x}'
            elif state['page'] == 0x0C and val in CONSUMER_NAMES:
                label = f'{CONSUMER_NAMES[val]} {val:#x}'
            text = f'{name} ({label})'
            local_usages.append((name, val))
        else:
            text = f'reserved {b:#x}'
        items.append({'offset': i, 'bytes': hexs(desc[i:i + 1 + size]), 'item': text,
                      'depth': depth if not (typ == 0 and tag == 0xA) else depth - 1})
        i += 1 + size
        if depth == 0 and typ == 0 and tag == 0xC:
            if i >= len(desc) or desc[i] == 0:
                break
    for r in reports.values():
        r['bytes'] = (r['bits'] + 7) // 8
    return items, i, list(reports.values())


def hid_report_text(title, addr, desc):
    items, end, reports = hid_report_parse(desc)
    lines = [f'## {title}', f'address {addr:#x} (file {addr - BASE:#x}), {end} bytes', '']
    for it in items:
        lines.append(f'  {it["offset"]:3d}  {it["bytes"]:<12} {"  " * max(it["depth"], 0)}{it["item"]}')
    lines.append('')
    lines.append('  reports: ' + '; '.join(
        f'ID {r["report_id"]} {r["kind"]} {r["bits"]} bits ({r["bytes"]} B)' for r in reports))
    lines.append('')
    return '\n'.join(lines), end, reports
