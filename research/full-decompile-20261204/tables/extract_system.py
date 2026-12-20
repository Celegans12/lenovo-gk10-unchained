"""System tables: FreeRTOS task table, IRQ registrations, syscfg (VM) item usage, settings block,
VM / USERIF storage layout. Reads firmware/GK10-Lite-98-app.bin plus the decompile text (for call
sites; the decompile is generated from the same .bin)."""
import os
import re
import gk10common as g

TASK_TABLE = 0x1E2586C        # struct task_info {const char *name; u8 prio; u8 core; u16 stack; u16 qsize;} (+2 pad)
VM_MAGIC_SITES = {'0x55AAAA55 (active area)': 0x1E16A20, '0xDDEEBB77 (defrag in progress)': 0x1E16AF6,
                  '0xDDEEAA55 (defrag copied)': 0x1E16BCA}

# Meanings of the items this app uses (project findings; SDK names come from syscfg_id.h).
ITEM_MEANING = {
    1: 'link bond record (14 B, magics 0xB35C/0x5CB3, link_bond_record_vm_sync)',
    2: 'lighting table g_cfg_lighting_table 0x8610 (500 B): per-profile colour/brightness/speed/direction',
    3: 'settings block g_cfg_settings 0x7A2A (32 B), layout in system.json',
    4: 'saved battery level g_bat_saved_level (1 B)',
    5: 'keymap record g_kb_keymap_record 0x8804 (500 B): header, macro-enable bitmaps, 3 remap banks',
    6: 'per-channel peer data, 6 B (link_save_peer_bond)', 7: 'per-channel peer data, 6 B (link_save_peer_bond)',
    8: 'per-channel peer data, 6 B (link_save_peer_bond)',
    9: 'per-channel record, 7 B (link_save_peer_bond / link_switch_channel)',
    10: 'per-channel record, 7 B (link_save_peer_bond / link_switch_channel)',
    11: 'per-channel record, 7 B (link_switch_channel)',
    12: 'per-channel record, 7 B (link_save_peer_bond / link_switch_channel)',
    13: 'per-channel address, 6 B (link_switch_channel)', 14: 'per-channel address, 6 B (link_switch_channel)',
    15: 'per-channel address, 6 B (link_switch_channel)', 16: 'per-channel address, 6 B (link_switch_channel)',
    28: '4-byte channel state (link_channel_vm_sync)',
    0x5D: 'BT RF calibration (29 B) used by btctl_rf_power_on_calibrate',
    0x66: 'BT MAC address (6 B)',
    0x6D: 'BLE local info: SMP key seed (0x22 B, magic 0x55A1)',
    0x6E: 'crystal frequency offset (6 B read, +/-200)',
    0x75: 'BLE bond index (remote_info_hdl, 14 B)',
    0x259: 'BT RF power (1 B, bin-only config)',
    0x25F: 'LRC / low-power clock config (9 B, bin-only config)',
}
DYNAMIC_IDS = {
    'DAT_00007571 + 0x1e': '0x1E + g_link_vm_id_base (per-link BLE address, 6 B)',
    'DAT_00007571 + 0x22': '0x22 + g_link_vm_id_base (peer address, 6 B)',
    'DAT_00007571 + 0x2b': '0x2B + g_link_vm_id_base (saved channel byte, 1 B)',
}


def sdk_names(path, prefix_re):
    names = {}
    if not os.path.exists(path):
        return names
    for line in open(path, encoding='utf-8', errors='replace'):
        m = re.match(r'\s*#define\s+(' + prefix_re + r'\w*)\s+(\d+|0x[0-9a-fA-F]+)\b', line)
        if m and not re.search(r'_(BEGIN|END)$', m.group(1)):
            v = int(m.group(2), 0)
            names[v] = names[v] + '/' + m.group(1) if v in names else m.group(1)
    return names


def c_char(s):
    s = s.strip()
    if s.startswith("'"):
        lit = s[1:-1]
        esc = {'\\0': 0, "\\'": 39, '\\a': 7, '\\b': 8, '\\t': 9, '\\n': 10, '\\v': 11, '\\f': 12, '\\r': 13}
        if lit in esc:
            return esc[lit]
        if lit.startswith('\\x'):
            return int(lit[2:], 16)
        return ord(lit)
    return int(s, 0)


def main():
    # ---- tasks ----
    tasks = []
    a = TASK_TABLE
    while True:
        p = g.u32(a)
        if p == 0:
            break
        prio, core, stack, q = g.u8(a + 4), g.u8(a + 5), g.u16(a + 6), g.u16(a + 8)
        tasks.append({'entry_address': hex(a), 'name': g.cstr(p), 'name_ptr': hex(p), 'priority': prio, 'core': core,
                      'stack_size_words': stack, 'stack_bytes': stack * 4, 'queue_size': q})
        a += 12
    g.write_csv('sys_tasks.csv', tasks)

    # ---- IRQs (decompile call sites) ----
    hwi = sdk_names(os.path.join(g.SDK_DIR, 'include_lib', 'driver', 'cpu', 'br23', 'asm', 'hwi.h'), 'IRQ_')
    irqs = []
    seen = set()
    for addr, fname, body in g.iter_decompile_functions():
        for m in re.finditer(r"request_irq\(('(?:[^'\\]|\\.)*'|\d+|0x[0-9a-f]+),('(?:[^'\\]|\\.)*'|\d+|0x[0-9a-f]+),([^,]+),", body):
            idx, prio = c_char(m.group(1)), c_char(m.group(2))
            handler = m.group(3).strip()
            handler = re.sub(r'^\(_func_void \*\)&?', '', handler)
            key = (idx, handler, addr)
            if key in seen:
                continue
            seen.add(key)
            irqs.append({'irq': idx, 'sdk_name': hwi.get(idx, ''), 'priority': prio, 'handler': handler,
                         'registered_in': f'{fname} {addr:#x}'})
    irqs.sort(key=lambda r: r['irq'])
    g.write_csv('sys_irqs.csv', irqs)

    # ---- syscfg / VM items ----
    sdk_ids = sdk_names(os.path.join(g.SDK_DIR, 'include_lib', 'system', 'syscfg_id.h'), '(?:CFG|VM)_')
    calls = []
    for addr, fname, body in g.iter_decompile_functions():
        for m in re.finditer(r'\b(syscfg_read|syscfg_write)\(([^;]*?)\);', body):
            args = [x.strip() for x in re.split(r',(?![^(]*\))', m.group(2))]
            if len(args) != 3:
                continue
            idx, buf, ln = args
            try:
                iid = int(idx, 0)
            except ValueError:
                iid = None
            try:
                n = int(ln, 0)
            except ValueError:
                n = ln
            calls.append({'op': m.group(1).split('_')[1], 'item': iid if iid is not None else idx,
                          'length': n, 'buffer': buf, 'function': f'{fname} {addr:#x}'})
    items = {}
    for c in calls:
        k = c['item'] if isinstance(c['item'], int) else DYNAMIC_IDS.get(c['item'], c['item'])
        e = items.setdefault(k, {'ops': set(), 'lengths': set(), 'functions': set(), 'buffers': set()})
        e['ops'].add(c['op'])
        e['lengths'].add(str(c['length']))
        e['functions'].add(c['function'].split()[0])
        e['buffers'].add(c['buffer'])
    rows = []
    for k in sorted(items, key=lambda x: (isinstance(x, str), x if isinstance(x, int) else 0, str(x))):
        e = items[k]
        if isinstance(k, int):
            sdk = sdk_ids.get(k, '')
            if 0x76 <= k <= 0x7F:
                sdk = sdk or 'VM_BLE_REMOTE_DB_xx'
        else:
            sdk = ''
        rows.append({'item': hex(k) if isinstance(k, int) else k, 'item_dec': k if isinstance(k, int) else '',
                     'sdk_name': sdk, 'ops': '/'.join(sorted(e['ops'])), 'length': '/'.join(sorted(e['lengths'])),
                     'meaning': ITEM_MEANING.get(k, ''), 'buffers': '; '.join(sorted(e['buffers']))[:120],
                     'functions': ' '.join(sorted(e['functions']))})
    # bond records written with computed ids 0x76 + i
    rows.append({'item': '0x76..0x7F', 'item_dec': '118..127', 'sdk_name': 'VM_BLE_REMOTE_DB_00..09', 'ops': 'write',
                 'length': '59', 'meaning': 'BLE bond records (0x3B B each, up to 10 bonds, smp_bonddb_*)',
                 'buffers': '', 'functions': 'smp_bonddb_*'})
    rows = [r for r in rows if r['item_dec'] != '' or r['item'] in DYNAMIC_IDS.values() or r['item'] == '0x76..0x7F']
    g.write_csv('sys_syscfg_items.csv', rows)

    # ---- settings block (names.tsv rows inside 0x7A2A..0x7A49) ----
    names_path = os.path.join(g.HERE, '..', 'naming', 'names.tsv')
    settings = []
    for line in open(names_path, encoding='utf-8'):
        p = line.rstrip('\n').split('\t')
        if len(p) >= 5 and re.fullmatch('[0-9a-f]{8}', p[0]):
            a = int(p[0], 16)
            if 0x7A2A <= a < 0x7A4A:
                settings.append({'offset': a - 0x7A2A, 'ram': hex(a), 'name': p[2], 'note': p[4][:150]})
    settings.sort(key=lambda r: r['offset'])

    sysinfo = {
        'task_table': {'address': hex(TASK_TABLE), 'format': 'struct task_info {char *name; u8 prio; u8 core; u16 stack_size (words); u16 qsize} + 2 pad = 12 B',
                       'tasks': tasks, 'confidence': 'high (matches SDK apps/hid/app_main.c values)'},
        'irqs': irqs,
        'vm': {
            'api': 'cfg_syscfg_read/write 0x1E0F750/0x1E0F81E -> cfg_vm_read/write 0x1E213D4/0x1E216B2',
            'record': '4-byte header (CRC16, id, length<<4) + data; ids < 0x80 indexed at 0x84B8 (u16 offsets)',
            'area_magics': {k: hex(g.mov_imm32(v)) for k, v in VM_MAGIC_SITES.items()},
            'defrag': 'when the write pointer passes 80% of the area (0x860C = 80)',
            'flash': 'VM banks at raw flash 0x31000..0x34FFF (wiki/device-and-access.md); app sizes VM <= 0x4000 per area',
            'item_ranges_sdk': '1..49 user, 50..99 VM only, 100..127 VM/BTIF, 512+ read from the bin config only',
        },
        'userif': {
            'file': g.cstr(0x1E26018 + 0) if g.rd(0x1E26013, 1) else '',
            'pages': {
                '0x0000..0xB000': 'macros: page = (bank-1)*4 + group, 32 x 124-byte slots per 4 KB page (macro_calc_slot_addr 0x1E19E5C; see kb_macro_slots.csv)',
                '0xC000': 'palettes: 3 profiles x 0x60 B (four 24-byte palettes each), rgb_build_default_palettes / rgb_load_profile_palette',
            },
            'ram_buffers': 'read buffer g_cfg_page_buf 0x5318, write buffer 0x6318 (4 KB each)',
        },
        'settings_block_item3': settings,
    }
    sysinfo['userif']['file'] = 'mnt/sdfile/app/USERIF'
    g.write_json('system.json', sysinfo)
    return sysinfo, rows


if __name__ == '__main__':
    main()
