"""Lighting tables: effect dispatch, effect pattern/random tables, key->zone map, default
palettes, factory per-profile defaults, storage layout. Reads firmware/GK10-Lite-98-app.bin."""
import struct
import gk10common as g

EFFECT_JT = 0x1E1E82E          # 14 x s16, target = table + 2*entry (switch in sys_tick_timer_isr)
PAL1 = 0x1E2628C               # 63 B = 21 RGB triples; first 8 used by palette types 1, 3, 4
PAL2 = 0x1E262CB               # 63 B = 21 RGB triples; first 8 used by palette type 2
FX5_A, FX5_B, FX5_LEN = 0x1E2639C, 0x1E26400, 101
FX12_FWD, FX12_REV, FX12_LEN = 0x1E26158, 0x1E2617D, 37
FX13_FWD, FX13_REV, FX13_LEN = 0x1E25EA9, 0x1E25EB4, 11
KEY2ZONE = 0x1E26867
PROFILE_MODE_PTRS = 0x1E25B78  # 3 x u32 -> saved effect mode bytes (settings block)
# cfg_load_factory_defaults (0x1E17F42) immediates
FD_SITES = {'color_index': 0x1E17F62, 'brightness': 0x1E17F68, 'speed': 0x1E17F6C,
            'direction': 0x1E17F70, 'loop_count': 0x1E17F78}
KEYMAP_HDR_SITES = [0x1E17F4A, 0x1E17F52, 0x1E17F56, 0x1E17F5A, 0x1E17F5E]
EFFECT_TABLE_USE = {5: 'random slot tables 0x1E2639C/0x1E26400', 6: 'key->zone 0x1E26867 (ripple from pressed key)',
                    8: 'key->zone 0x1E26867', 12: '37-step slot bitmask 0x1E26158 / 0x1E2617D (direction)',
                    13: '11-step slot bitmask 0x1E25EA9 / 0x1E25EB4 (direction)'}


def triples(b, n):
    return ['%02X%02X%02X' % tuple(b[3 * i:3 * i + 3]) for i in range(n)]


def masks(b):
    return [f'{x:08b}' for x in b]


def main():
    jt = [EFFECT_JT + 2 * struct.unpack('<h', g.rd(EFFECT_JT + 2 * i, 2))[0] for i in range(14)]
    pal1, pal2 = g.rd(PAL1, 63), g.rd(PAL2, 63)
    fd = {k: g.mov_imm8(a)[0] for k, a in FD_SITES.items()}
    hdr = [g.mov_imm8(a)[0] for a in KEYMAP_HDR_SITES]
    mode_ptrs = [g.u32(PROFILE_MODE_PTRS + 4 * i) for i in range(3)]
    zone = g.rd(KEY2ZONE, 256)
    from extract_keyboard import load_tables
    kb = load_tables()
    zrows = []
    for code in range(256):
        if zone[code]:
            zrows.append({'keycode': g.hx(code), 'key': g.key_name(code), 'zone': zone[code],
                          'ripple_start_slot_9_minus_zone': 9 - zone[code],
                          'in_matrix': 'yes' if code in kb['matrix'] else 'no'})
    g.write_csv('rgb_key_zones.csv', zrows)
    per_zone = {}
    for r in zrows:
        if r['in_matrix'] == 'yes':
            per_zone.setdefault(r['zone'], []).append(r['key'])
    res = {
        'effects': [{'mode': i, 'code': hex(a), 'tables': EFFECT_TABLE_USE.get(i, '')} for i, a in enumerate(jt)],
        'effect_dispatch': {'address': hex(EFFECT_JT), 'format': 's16[14], target = table + 2*entry',
                            'note': 'mode 14 (Fn+Home / cmd 0B) is outside the switch: static custom palette, no animation code'},
        'frame_buffer': {'ram': '0x7964 g_rgb_frame', 'size': 24, 'format': '8 slots x (R,G,B); driver sends G,R,B',
                         'palette_ram': '0x794C g_rgb_palette, 8 x RGB (effect 14 / palette-edit)'},
        'zones': {'table': hex(KEY2ZONE), 'size': 256, 'format': 'u8[keycode] zone 1..8 (0 = none)',
                  'reading': 'zone 1 = left edge (Esc, Tab, Caps, Shift, Ctrl) ... 8 = numpad right column; effects 6/8 start a ripple at slot 9 - zone',
                  'keys_per_zone': {str(k): v for k, v in sorted(per_zone.items())},
                  'confidence': 'medium: zone values are left-to-right columns; whether slot n is physically zone n (or 9-n) is unproven'},
        'default_palettes': {
            'table1': {'address': hex(PAL1), 'size': 63, 'rgb': triples(pal1, 21), 'used_entries': 8},
            'table2': {'address': hex(PAL2), 'size': 63, 'rgb': triples(pal2, 21), 'used_entries': 8},
            'builder': 'rgb_build_default_palettes 0x1E18102 -> rgb_fill_default_palette(type, offset): type 1 @+0x00, 2 @+0x18, 3 @+0x30, 4 @+0x48; types 1,3,4 copy table1[0..7], type 2 copies table2[0..7] (tbb at 0x1E18044); each written for all three profiles (+0x00/+0x60/+0xC0)',
            'active_palette': 'rgb_load_profile_palette copies USERIF 0xC000 + (profile-1)*0x60 + 0x00 (24 B, type 1) to 0x794C',
        },
        'effect_tables': {
            'fx5_random_a': {'address': hex(FX5_A), 'size': FX5_LEN, 'values': list(g.rd(FX5_A, FX5_LEN))},
            'fx5_random_b': {'address': hex(FX5_B), 'size': FX5_LEN, 'values': list(g.rd(FX5_B, FX5_LEN)),
                             'note': 'last entry overlaps the first byte of 0x1E26464'},
            'fx12_fill_fwd': {'address': hex(FX12_FWD), 'size': FX12_LEN, 'slot_bitmasks': masks(g.rd(FX12_FWD, FX12_LEN))},
            'fx12_fill_rev': {'address': hex(FX12_REV), 'size': FX12_LEN, 'slot_bitmasks': masks(g.rd(FX12_REV, FX12_LEN))},
            'fx13_pattern_fwd': {'address': hex(FX13_FWD), 'size': FX13_LEN, 'slot_bitmasks': masks(g.rd(FX13_FWD, FX13_LEN))},
            'fx13_pattern_rev': {'address': hex(FX13_REV), 'size': FX13_LEN, 'slot_bitmasks': masks(g.rd(FX13_REV, FX13_LEN))},
            'bitmask_reading': 'bit 0 = slot 0 (frame bytes 0..2) ... bit 7 = slot 7',
        },
        'colour_index': {'0': 'red', '1': 'green', '2': 'blue', '3': 'red+green', '4': 'red+blue', '5': 'green+blue',
                         '6': 'white', '7': 'multicolour (cycles 0..6)', 'source': 'rgb_color_index_to_full_rgb 0x1E1E402 (code)'},
        'brightness_levels': '0 off, 1..3 = value >> 3 / >> 2 / >> 1, 4 = full (rgb_send_pixel_brightness_scaled, RAM code 0x2000A9E)',
        'profile_storage': {
            'syscfg_item_2': 'g_cfg_lighting_table 0x8610, 500 B: +0x04 colour[3][20], +0x40 brightness[3][20], +0x7C speed[3][20], +0xB8 direction[3][20] (indexed [profile-1][mode])',
            'saved_mode_per_profile': [hex(p) for p in mode_ptrs],
            'palettes': 'USERIF page 0xC000: profile p at (p-1)*0x60, four 24-byte palettes at +0x00/+0x18/+0x30/+0x48',
        },
        'factory_defaults': {
            'per_mode_values': {k: fd[k] for k in ('color_index', 'brightness', 'speed', 'direction')},
            'entries_written_per_table': fd['loop_count'],
            'note': f'the loop writes {fd["loop_count"]} of the 60 entries per table, so profile 3 modes {fd["loop_count"] - 40}..19 stay 0',
            'live_settings': 'profile 1, effect mode 0, colour 7, brightness 4, speed 2, direction 0, lights on, knob media mode, OS mode 0, Win lock off, debounce 1, sleep level 1, Fn policy 0',
            'keymap_header': g.hexs(bytes(hdr)),
            'source': 'cfg_load_factory_defaults 0x1E17F42',
        },
        'host_limits': 'vendor cmd 07 accepts mode 0..12, brightness/speed 0..4, colour 0..7 (lighting.md); knob/Fn+Enter reach 0..13; Fn+Home reaches 14',
    }
    g.write_json('lighting.json', res)
    return res


if __name__ == '__main__':
    main()
