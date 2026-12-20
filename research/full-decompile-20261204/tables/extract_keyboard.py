"""Keyboard tables: matrix, HID/bitmap maps, keymap banks, Fn shortcuts, consumer keys, knob,
macro slots, key->LED zone. Reads firmware/GK10-Lite-98-app.bin (offline only)."""
import re
import gk10common as g

# ---- table locations (runtime addresses; see wiki/data-tables.md) ----
T_MATRIX = 0x1E26612        # 8 rows x 20 columns: scan position -> internal keycode
ROWS, COLS = 8, 20
T_HID2IDX = 0x1E26769       # 256 B: keycode -> 1-based bitmap index (0 = unsupported)
T_IDX2HID = 0x1E25B84       # 136 B: bitmap index -> HID usage put in keyboard reports
T_SLOT2SRC = 0x1E26464      # 136 B: keymap slot -> source key cleared when a remap is applied
T_REACT2KEY = 0x1E264EC     # 136 B: bitmap index -> key code queued for reactive lighting
T_MODBITS = 0x1E25790       # 8 x u32: modifier bit for E0..E7
T_KEY2ZONE = 0x1E26867      # 256 B: keycode -> lighting zone 1..8 (0 = none)
BITMAP_RAM = 0x78FD         # g_kb_matrix_bitmap (S+925), 17 bytes
NBITS = 136

# Code sites (pi32v2 'mov r0,#imm8' feeding kb_set_key_bit) and compare thresholds.
KNOB = {
    'hold_threshold_sites': [0x1E1A476, 0x1E1A49C],
    'media_cw_site': 0x1E1A512, 'media_ccw_site': 0x1E1A52A, 'media_press_site': 0x1E1A4F2,
}
FN_HOLD_SITES = [0x1E1A600, 0x1E1ACDC, 0x1E1AD4A, 0x1E1AEA4]   # 'if (counter < #N)'

# Built-in shortcuts. src = (bitmap byte, bit) tested by the code; emit = code sites whose
# immediates are the injected keycodes. Text describes the action (decompile/disassembly).
FN = [
    # --- Fn held, any OS (block 0x1E1A5C2..0x1E1AF58, requires physical Fn) ---
    dict(layer='Fn', os='any', src=(4, 5), site=0x1E1A5C6, act='hold >= 2001 scan passes: posts CST event 6 = factory reset (proto_cmd_08_factory_reset)', conf='high'),
    dict(layer='Fn', os='any', src=(4, 6), site=0x1E1A62E, act='toggle all lighting off/on (g_rgb_lights_off 0x7589), saved (FLA 7)', conf='high'),
    dict(layer='Fn', os='any', src=(4, 4), site=0x1E1A68A, act='next lighting effect 0..13 (wraps after 13), lights on, saved', conf='high'),
    dict(layer='Fn', os='any', src=(5, 1), site=0x1E1A710, act='effect direction := 0 (ignored in effects 1,4,5,9)', conf='medium'),
    dict(layer='Fn', os='any', src=(5, 2), site=0x1E1A73E, act='effect direction := 1 (ignored in effects 1,4,5,9)', conf='medium'),
    dict(layer='Fn', os='any', src=(5, 5), site=0x1E1A770, act='next colour index 0..7 (not in effect 1)', conf='high'),
    dict(layer='Fn', os='any', src=(9, 1), site=0x1E1A7C4, act='brightness +1 (max 4); in palette-edit mode: cycle colour of selected slot', conf='high'),
    dict(layer='Fn', os='any', src=(9, 0), site=0x1E1A850, act='brightness -1 (min 0); in palette-edit mode: cycle colour of selected slot (other direction)', conf='high'),
    dict(layer='Fn', os='any', src=(8, 6), site=0x1E1A8CE, act='speed +1 (max 4, not effect 3); in palette-edit mode: next slot 0..7', conf='high'),
    dict(layer='Fn', os='any', src=(8, 7), site=0x1E1A920, act='speed -1 (min 0, not effect 3); in palette-edit mode: previous slot', conf='high'),
    dict(layer='Fn', os='win', src=(11, 6), site=0x1E1AA7C, act='toggle Win-key lock (g_kb_win_lock 0x7587; filters LGUI/RGUI/App)', conf='high'),
    dict(layer='Fn', os='any', src=(2, 2), site=0x1E1AAB6, act='OS mode 0 (Windows), saved', conf='high'),
    dict(layer='Fn', os='any', src=(0, 0), site=0x1E1AB06, act='OS mode 2 (Mac: swaps Alt/GUI, Mac F-row), saved', conf='high'),
    dict(layer='Fn', os='any', src=(8, 1), site=0x1E1AB5C, act='select effect 14 (static custom palette); if already 14: toggle palette-edit mode (exit saves palette, FLA 9)', conf='medium'),
    dict(layer='Fn', os='any (BT mode)', src=(3, 2), site=0x1E1ABF0, act='Bluetooth: switch to BT channel 1 on release; hold >= 2001 passes: new pairing on BT1', conf='medium'),
    dict(layer='Fn', os='any (BT mode)', src=(3, 3), site=0x1E1AC4E, act='Bluetooth: switch to BT channel 2 on release; hold >= 2001 passes: new pairing on BT2', conf='medium'),
    dict(layer='Fn', os='any (2.4G mode)', src=(3, 4), site=0x1E1AE48, act='2.4G: reconnect dongle channel on release; hold >= 2001 passes: 2.4G pairing', conf='medium'),
    # --- Windows (OS mode 0): Fn + key injects other keys ---
    dict(layer='Fn', os='win', src=(1, 3), emit=[0x1E1B99E], conf='high'),
    dict(layer='Fn', os='win', src=(6, 5), emit=[0x1E1B9CA], conf='high'),
    dict(layer='Fn', os='win', src=(6, 6), emit=[0x1E1B9F4], conf='high'),
    dict(layer='Fn', os='win', src=(6, 7), emit=[0x1E1BE18], conf='high'),
    dict(layer='Fn', os='win', src=(7, 0), emit=[0x1E1BE46], conf='high'),
    dict(layer='Fn', os='win', src=(7, 1), emit=[0x1E1BE70], conf='high'),
    dict(layer='Fn', os='win', src=(7, 2), emit=[0x1E1BE9A], conf='high'),
    dict(layer='Fn', os='win', src=(7, 3), emit=[0x1E1BEC4], conf='high'),
    dict(layer='Fn', os='win', src=(7, 4), emit=[0x1E1BEEE], conf='high'),
    dict(layer='Fn', os='win', src=(7, 5), emit=[0x1E1BF18], conf='high'),
    dict(layer='Fn', os='win', src=(7, 6), emit=[0x1E1BF42], conf='high'),
    dict(layer='Fn', os='win', src=(7, 7), emit=[0x1E1BF6E, 0x1E1BF76], conf='high'),
    dict(layer='Fn', os='win', src=(8, 0), emit=[0x1E1BFA4], conf='high'),
    dict(layer='Fn', os='win', src=(1, 0), emit=[0x1E1BFCE], conf='high'),
    dict(layer='Fn', os='win', src=(1, 6), emit=[0x1E1BFF4], conf='high'),
    dict(layer='Fn', os='win', src=(1, 7), emit=[0x1E1C01A], conf='high'),
    dict(layer='Fn', os='win', src=(1, 2), emit=[0x1E1C042], conf='high'),
    # --- Mac (OS mode 2): F-row without Fn is media; Fn keeps F1..F12 ---
    dict(layer='no Fn', os='mac', src=(6, 5), emit=[0x1E1B542], conf='high'),
    dict(layer='no Fn', os='mac', src=(6, 6), emit=[0x1E1B698], conf='high'),
    dict(layer='no Fn', os='mac', src=(6, 7), emit=[0x1E1B6C8, 0x1E1B6D0, 0x1E1B6D8], conf='high'),
    dict(layer='no Fn', os='mac', src=(7, 0), emit=[0x1E1B706, 0x1E1B70E], conf='high'),
    dict(layer='no Fn', os='mac', src=(7, 1), emit=[0x1E1B740, 0x1E1B748], conf='high', note='held: repeats after a 300-pass counter'),
    dict(layer='no Fn', os='mac', src=(7, 2), emit=[0x1E1B77E, 0x1E1B786, 0x1E1B78E], conf='high'),
    dict(layer='no Fn', os='mac', src=(7, 3), emit=[0x1E1B7BC], conf='high'),
    dict(layer='no Fn', os='mac', src=(7, 4), emit=[0x1E1B7EA], conf='high'),
    dict(layer='no Fn', os='mac', src=(7, 5), emit=[0x1E1B818], conf='high'),
    dict(layer='no Fn', os='mac', src=(7, 6), emit=[0x1E1B846], conf='high'),
    dict(layer='no Fn', os='mac', src=(7, 7), emit=[0x1E1B874], conf='high'),
    dict(layer='no Fn', os='mac', src=(8, 0), emit=[0x1E1B8A2], conf='high'),
    dict(layer='Fn', os='mac', src=(1, 0), emit=[0x1E1B94C], conf='high'),
    dict(layer='Fn', os='mac', src=(1, 6), emit=[0x1E1B976], conf='high'),
    dict(layer='Fn', os='mac', src=(1, 7), emit=[0x1E1BC4A], conf='high'),
    dict(layer='Fn', os='mac', src=(1, 2), emit=[0x1E1BC74], conf='high'),
    dict(layer='Fn', os='mac', src=(1, 3), emit=[0x1E1BC9E], conf='high'),
]


def load_tables():
    return {
        'matrix': g.rd(T_MATRIX, ROWS * COLS),
        'hid2idx': g.rd(T_HID2IDX, 256),
        'idx2hid': g.rd(T_IDX2HID, NBITS),
        'slot2src': g.rd(T_SLOT2SRC, NBITS),
        'react2key': g.rd(T_REACT2KEY, NBITS),
        'key2zone': g.rd(T_KEY2ZONE, 256),
        'modbits': [g.u32(T_MODBITS + 4 * i) for i in range(8)],
    }


def gpio_name(n):
    return f'P{"ABCD"[n // 16]}{n % 16}'


def matrix_pins():
    """Column inputs from kb_matrix_read_columns and row drives from the scan sequence in
    kb_app_event_handler (decompile text, generated from the same .bin)."""
    body = g.decompile_function('kb_matrix_read_columns')
    cols = {}
    for m in re.finditer(r'gpio2reg\((0x[0-9a-f]+|\d+)\);(?:(?!gpio2reg).)*?uVar3 \| (0x[0-9a-f]+|\d+)', body, re.S):
        n = int(m.group(1), 0)
        bit = int(m.group(2), 0).bit_length() - 1
        cols[bit] = gpio_name(n)
    cols.setdefault(0, gpio_name(0))   # first column is assigned via the literal 1
    handler = g.decompile_function('kb_app_event_handler')
    rows = []
    for m in re.finditer(r'gpio2reg\((0x[0-9a-f]+|\d+)\);(?:(?!gpio2reg).)*?kb_debounce_scan_row\(\);', handler, re.S):
        rows.append(gpio_name(int(m.group(1), 0)))
    return rows[:ROWS], cols


def parse_consumer_map(t):
    """hid_build_consumer_report: bitmap byte/bit -> 16-bit consumer usage."""
    body = g.decompile_function('hid_build_consumer_report')
    names = {'g_kb_media_key_bits': 0x790B}
    out = {}

    def cval(s):
        s = s.strip()
        if s.startswith("'"):
            lit = s[1:-1]
            esc = {"\\0": 0, "\\'": 0x27, '\\a': 7, '\\b': 8, '\\t': 9, '\\n': 10, '\\v': 11, '\\f': 12, '\\r': 13}
            if lit in esc:
                return esc[lit]
            if lit.startswith('\\x'):
                return int(lit[2:], 16)
            return ord(lit)
        return int(s, 0) & 0xFF

    pat = re.compile(r'if \(\(?\(?(?:\(char\))?(\w+)(?: & (0x[0-9a-f]+|\d+)\) != 0| < \'\\0\')\)? \{\s*'
                     r'DAT_00007639 = ([^;]+);\s*DAT_0000763a = ([^;]+);')
    for m in pat.finditer(body):
        var, mask = m.group(1), m.group(2)
        addr = names.get(var) or int(var.split('_')[-1], 16)
        bit = int(mask, 0).bit_length() - 1 if mask else 7
        usage = cval(m.group(3)) | (cval(m.group(4)) << 8)
        out[(addr - BITMAP_RAM, bit)] = usage
    return out


def macro_slot(bank, hid):
    """Transcription of macro_calc_slot_addr (0x1E19E5C): -> (USERIF page, byte offset) or None."""
    if not (1 <= bank <= 3) or hid <= 3:
        return None
    page = (bank - 1) * 4
    if hid < 0x24:
        return page, hid * 0x7C - 0x1F0
    if hid < 0x44:
        return page | 1, hid * 0x7C - 0x1170
    if hid < 100:
        return page | 2, hid * 0x7C - 0x20F0
    if hid | 1 == 0x65:
        return page | 3, hid * 0x7C - 0x3070
    if hid == 0x85:
        return page | 3, 0xF8
    if ((hid + 0x79) & 0xFF) < 5:
        return page | 3, hid * 0x7C - 0x3FF0
    if hid | 1 == 0x91:
        return page | 3, hid * 0x7C - 0x41E0
    if ((hid + 0x21) & 0xFF) <= 8:
        return page | 3, (hid * 0x7C - 0x672C) & 0xFFFF
    return None


def main():
    t = load_tables()
    consumer_bits = parse_consumer_map(t)
    idx_of = lambda c: t['hid2idx'][c]                              # 1-based
    bit_of = lambda c: ((idx_of(c) - 1) >> 3, (idx_of(c) - 1) & 7) if idx_of(c) else None
    consumer = {}
    for c in range(256):
        bb = bit_of(c)
        if bb and bb in consumer_bits:
            consumer[c] = consumer_bits[bb]
    name = lambda c: g.key_name(c, consumer)

    def src_code(byte, bit):
        return t['idx2hid'][byte * 8 + bit]

    # ---- Fn shortcuts ----
    fn_rows = []
    fn_by_src = {}
    for e in FN:
        src = src_code(*e['src'])
        if e.get('emit'):
            codes = [g.mov_imm8(a)[0] for a in e['emit']]
            act = ' + '.join(name(c) for c in codes)
            emitted = ' '.join(f'{c:02X}' for c in codes)
            ev = ' '.join(f'{a:#x}' for a in e['emit'])
        else:
            act, emitted, ev = e['act'], '', f'{e["site"]:#x}'
        if e.get('note'):
            act += f' ({e["note"]})'
        trig = f'Fn+{name(src)}' if e['layer'] == 'Fn' else name(src)
        row = {'trigger': trig, 'os_mode': e['os'], 'layer': e['layer'], 'source_hid': g.hx(src),
               'bitmap_byte_bit': f'{e["src"][0]}.{e["src"][1]}', 'action': act,
               'emitted_codes': emitted, 'code_sites': ev, 'confidence': e['conf']}
        fn_rows.append(row)
        fn_by_src.setdefault(src, []).append(f'[{e["os"]}{"" if e["layer"] == "Fn" else ", no Fn"}] {act}')
    g.write_csv('kb_fn_shortcuts.csv', fn_rows)
    holds = {f'{a:#x}': g.cmp_imm12(a) for a in FN_HOLD_SITES}

    # ---- consumer map ----
    crow = []
    for c, u in sorted(consumer.items()):
        bb = bit_of(c)
        crow.append({'internal_code': g.hx(c), 'bitmap_index': idx_of(c), 'bitmap_byte_bit': f'{bb[0]}.{bb[1]}',
                     'consumer_usage': f'0x{u:04X}', 'usage_name': g.CONSUMER_NAMES.get(u, '?')})
    for (byte, bit), u in sorted(consumer_bits.items()):
        if not any(bit_of(c) == (byte, bit) for c in consumer):
            crow.append({'internal_code': '(none maps here)', 'bitmap_index': byte * 8 + bit + 1,
                         'bitmap_byte_bit': f'{byte}.{bit}', 'consumer_usage': f'0x{u:04X}',
                         'usage_name': g.CONSUMER_NAMES.get(u, '?')})
    g.write_csv('kb_consumer_keys.csv', crow)

    # ---- knob ----
    knob = {
        'mode_toggle_hold_threshold_passes': [g.cmp_imm12(a) for a in KNOB['hold_threshold_sites']],
        'media_mode': {
            'rotate_direction_plus1': {'code': g.hx(g.mov_imm8(KNOB['media_cw_site'])[0]),
                                       'name': name(g.mov_imm8(KNOB['media_cw_site'])[0]), 'site': hex(KNOB['media_cw_site'])},
            'rotate_direction_minus1': {'code': g.hx(g.mov_imm8(KNOB['media_ccw_site'])[0]),
                                        'name': name(g.mov_imm8(KNOB['media_ccw_site'])[0]), 'site': hex(KNOB['media_ccw_site'])},
            'press': {'code': g.hx(g.mov_imm8(KNOB['media_press_site'])[0]),
                      'name': name(g.mov_imm8(KNOB['media_press_site'])[0]), 'site': hex(KNOB['media_press_site'])},
            'pulse_length_passes': 6,
        },
        'lighting_mode': {'rotate': 'brightness +1/-1 within 0..4 (saved, FLA 5)',
                          'press': 'next effect 0..13 (13 wraps to 0), saved (FLA 7)'},
        'default_mode': 'media (cfg_load_factory_defaults sets g_knob_media_mode = 1)',
        'source': 'kb_process_keys 0x1E1A420 knob block 0x1E1A468..0x1E1A57E',
    }

    # ---- matrix and layout ----
    rows_pins, cols_pins = matrix_pins()
    mtx = t['matrix']
    seen = {}
    mrows = []
    for r in range(ROWS):
        for c in range(COLS):
            code = mtx[r * COLS + c]
            seen.setdefault(code, []).append((r, c))
    for r in range(ROWS):
        for c in range(COLS):
            code = mtx[r * COLS + c]
            i1 = idx_of(code)
            mrows.append({
                'row': r, 'col': c, 'scan_pos': r * COLS + c,
                'row_pin': rows_pins[r] if r < len(rows_pins) else '', 'col_pin': cols_pins.get(c, ''),
                'keycode': g.hx(code), 'key': name(code) if code else '',
                'bitmap_index': i1 or '', 'report_hid': g.hx(t['idx2hid'][i1 - 1]) if i1 else '',
                'duplicate_of': '' if not code or seen[code][0] == (r, c) else 'r%dc%d' % seen[code][0],
            })
    g.write_csv('kb_matrix.csv', mrows)

    layout = []
    for m in mrows:
        code = int(m['keycode'], 16)
        if not code or m['duplicate_of']:
            continue
        i1 = idx_of(code)
        zone = t['key2zone'][code]
        layout.append({
            'key': name(code), 'keycode': m['keycode'],
            'hid_usage': ('none (Fn, handled in firmware)' if code == 0xDF else f'Keyboard {g.hx(code)}' if code <= 0xE7 else
                          (f'Consumer 0x{consumer[code]:04X}' if code in consumer else 'internal')),
            'row': m['row'], 'col': m['col'], 'row_pin': m['row_pin'], 'col_pin': m['col_pin'],
            'also_at': ' '.join('r%dc%d' % p for p in seen[code][1:]),
            'bitmap_index': i1 or '',
            'keymap_slot': (i1 - 1) if i1 else '',
            'fn_function': ' | '.join(fn_by_src.get(code, [])),
            'led_zone': zone or '',
            'macro_page_offset_bank1': '%d:%#x' % macro_slot(1, code) if macro_slot(1, code) else '',
        })
    layout.sort(key=lambda x: (x['row'], x['col']))
    g.write_csv('kb_layout.csv', layout)

    # per-code table (all 256 internal codes)
    codes = []
    for code in range(256):
        i1 = idx_of(code)
        if not i1 and not t['key2zone'][code] and code not in seen:
            continue
        codes.append({'keycode': g.hx(code), 'name': name(code), 'bitmap_index': i1 or '',
                      'report_hid': g.hx(t['idx2hid'][i1 - 1]) if i1 else '',
                      'in_matrix': ' '.join('r%dc%d' % p for p in seen.get(code, [])),
                      'consumer_usage': f'0x{consumer[code]:04X}' if code in consumer else '',
                      'led_zone': t['key2zone'][code] or ''})
    g.write_csv('kb_keycodes.csv', codes)

    # keymap slot table (banks)
    slots = []
    for s in range(NBITS):
        slots.append({'slot': s, 'bitmap_index': s + 1, 'report_hid': g.hx(t['idx2hid'][s]),
                      'report_key': name(t['idx2hid'][s]) if t['idx2hid'][s] else '',
                      'remap_source_code': g.hx(t['slot2src'][s]), 'remap_source_key': name(t['slot2src'][s]),
                      'reactive_lighting_code': g.hx(t['react2key'][s]),
                      'bank1_offset': 92 + s, 'bank2_offset': 228 + s, 'bank3_offset': 364 + s,
                      'note': ('report table and remap-source table disagree' if t['slot2src'][s] not in (t['idx2hid'][s], 0xFF) and t['idx2hid'][s] else '')})
    g.write_csv('kb_keymap_slots.csv', slots)

    # macro storage slots (USERIF pages), per trigger key and bank
    mslots = []
    for code in range(256):
        if not idx_of(code):
            continue
        row = {'trigger': g.hx(code), 'key': name(code)}
        for bank in (1, 2, 3):
            s = macro_slot(bank, code)
            row[f'bank{bank}'] = f'page {s[0]} (USERIF {s[0] << 12:#06x}) + {s[1]:#05x}' if s else 'unsupported (page 15)'
        mslots.append(row)
    g.write_csv('kb_macro_slots.csv', mslots)

    tables = {
        'matrix_pos_to_keycode': {'address': hex(T_MATRIX), 'file_offset': hex(T_MATRIX - g.BASE),
                                  'size': ROWS * COLS, 'format': 'u8[8][20], index = row*20 + col',
                                  'rows': [g.hexs(mtx[r * COLS:(r + 1) * COLS]) for r in range(ROWS)]},
        'keycode_to_bitmap_index': {'address': hex(T_HID2IDX), 'size': 256, 'format': 'u8[256], 1-based bit index into g_kb_matrix_bitmap 0x78FD (0 = unsupported)',
                                    'data': g.hexs(t['hid2idx'])},
        'bitmap_index_to_report_hid': {'address': hex(T_IDX2HID), 'size': NBITS, 'format': 'u8[136]', 'data': g.hexs(t['idx2hid'])},
        'keymap_slot_to_source_key': {'address': hex(T_SLOT2SRC), 'size': NBITS, 'format': 'u8[136] (slots 0..111 used)', 'data': g.hexs(t['slot2src'])},
        'bitmap_index_to_reactive_key': {'address': hex(T_REACT2KEY), 'size': NBITS, 'format': 'u8[136] (indexes 0..111 used)', 'data': g.hexs(t['react2key'])},
        'modifier_bits': {'address': hex(T_MODBITS), 'size': 32, 'format': 'u32[8] for E0..E7', 'data': t['modbits']},
        'keycode_to_led_zone': {'address': hex(T_KEY2ZONE), 'size': 256, 'format': 'u8[256], 1..8', 'data': g.hexs(t['key2zone'])},
        'matrix_pins': {'rows_driven': rows_pins, 'columns_read': [cols_pins.get(c, '') for c in range(COLS)],
                        'source': 'kb_matrix_read_columns 0x1E194EE; row sequence in kb_app_event_handler'},
        'fn_hold_thresholds': holds,
        'knob': knob,
        'keymap_record': {
            'ram': '0x8804 (g_kb_keymap_record), syscfg item 5, 500 bytes',
            'header': '12 34 56 78 66 written by cfg_load_factory_defaults 0x1E17F42, rest zero (so no remaps by default)',
            'layout': {'0..4': 'header', '41/58/75': 'macro-enable bitmaps for banks 1/2/3 (17 B each)',
                       '92/228/364': 'remap banks 1/2/3 (136 B each, value 0 = no remap)'},
            'bank_select': 'bank 1 (base 92) normally, bank 2 (base 228) while Fn is held or the Fn latch is set (policy byte 0x7A40); bank 3 is written by cmd 04 but never selected by kb_process_keys',
        },
    }
    g.write_json('kb_tables.json', tables)

    # summary
    pop = [m for m in mrows if m['keycode'] != '0x00' and not m['duplicate_of']]
    print(f'  matrix: {len(pop)} unique non-zero codes, {sum(1 for m in mrows if m["duplicate_of"])} duplicate positions')
    return {'layout': layout, 'fn': fn_rows, 'consumer': crow, 'knob': knob, 'holds': holds,
            'pins': (rows_pins, cols_pins)}


if __name__ == '__main__':
    main()
