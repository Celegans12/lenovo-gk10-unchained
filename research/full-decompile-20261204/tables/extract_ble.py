"""BLE GATT/ATT database, static characteristic values, report references, advertising data.
Reads firmware/GK10-Lite-98-app.bin (offline only)."""
import struct
import gk10common as g

ATT_DB = 0x1E26967            # profile_data pointer stored by 0x1E0D890 (mov r0,#0x1e26967)
UUID16 = {
    0x1800: 'GAP Service', 0x1801: 'GATT Service', 0x180A: 'Device Information', 0x180F: 'Battery Service',
    0x1812: 'Human Interface Device', 0x2800: 'Primary Service', 0x2803: 'Characteristic',
    0x2902: 'CCCD', 0x2908: 'Report Reference', 0x2A00: 'Device Name', 0x2A01: 'Appearance',
    0x2A04: 'Peripheral Preferred Connection Parameters', 0x2A05: 'Service Changed',
    0x2A19: 'Battery Level', 0x2A23: 'System ID', 0x2A24: 'Model Number String',
    0x2A25: 'Serial Number String', 0x2A26: 'Firmware Revision String',
    0x2A27: 'Hardware Revision String', 0x2A28: 'Software Revision String',
    0x2A29: 'Manufacturer Name String', 0x2A2A: 'IEEE 11073-20601 Regulatory', 0x2A50: 'PnP ID',
    0x2A4A: 'HID Information', 0x2A4B: 'Report Map', 0x2A4C: 'HID Control Point',
    0x2A4D: 'Report', 0x2A4E: 'Protocol Mode', 0x2A22: 'Boot Keyboard Input Report',
    0x2A32: 'Boot Keyboard Output Report', 0x2A33: 'Boot Mouse Input Report',
    0xAE00: 'JieLi vendor service AE00', 0xAE01: 'vendor write AE01', 0xAE02: 'vendor notify AE02',
    0xAE30: 'JieLi vendor service AE30', 0xAE40: 'vendor service AE40', 0xAE41: 'vendor AE41',
    0xAE42: 'vendor AE42', 0xAE03: 'vendor AE03', 0xAE04: 'vendor AE04', 0xAE05: 'vendor AE05',
    0xAE10: 'vendor AE10',
}
FLAG_BITS = [(0x01, 'BROADCAST'), (0x02, 'READ'), (0x04, 'WRITE_WITHOUT_RESPONSE'), (0x08, 'WRITE'),
             (0x10, 'NOTIFY'), (0x20, 'INDICATE'), (0x40, 'AUTH_SIGNED_WRITE'), (0x80, 'EXTENDED'),
             (0x100, 'DYNAMIC'), (0x200, 'UUID128'), (0x400, 'AUTHENTICATION_REQUIRED'),
             (0x800, 'AUTHORIZATION_REQUIRED')]

# Values served by ble_att_read_callback (0x1E2076C) for dynamic handles: handle -> (source, length).
READ_CB = {
    0x03: ('ram', 0x4322, None, 'strlen of RAM name buffer (.data default below; link_switch_channel uses "Lenovo GK10 Lite")'),
    0x05: ('ram', 0x4342, 2, '.data default; app_keyboard_init stores 0x03C1 (keyboard) at 0x1E182D4'),
    0x07: ('flash', 0x1E26040, 8, 'first tuple of link_ble_conn_param_table'),
    0x0E: ('flash', None, 8, 'string literal "SHINETEK"'),
    0x10: ('flash', None, 12, 'string literal "hid_keyboard"'),
    0x12: ('flash', 0x1E25E0C, 6, ''),
    0x14: ('flash', 0x1E25DFA, 5, ''), 0x16: ('flash', 0x1E25DFA, 5, ''), 0x18: ('flash', 0x1E25DFA, 5, ''),
    0x1A: ('flash', 0x1E25E36, 8, ''),
    0x1E: ('flash', 0x1E25E13, 7, ''),
    0x21: ('ram', 0x4340, 1, 'g_battery_level (live)'),
    0x42: ('flash', 0x1E266B2, 0xB7, 'report map, decoded in hid_report_descriptors.txt'),
    0x47: ('flash', 0x1E25DA7, 4, ''),
    0x5F: ('flash', 0x1E25DA3, 4, 'AE10 value in the original app (installed app exports diagnostics)'),
}
CCCD_READ = [0x0B, 0x22, 0x28, 0x2C, 0x33, 0x37, 0x3B, 0x3F, 0x4F]   # att_ccc_get in read callback
STRING_LITERALS = {0x0E: b'SHINETEK', 0x10: b'hid_keyboard'}
REPORT_HANDLES = 0x1E25C5C   # u16[6] used by hid_ble_notify_report


def flags_text(f):
    return '|'.join(n for b, n in FLAG_BITS if f & b)


def parse_db():
    rows = []
    a = ATT_DB
    while True:
        size, flags, handle = struct.unpack('<HHH', g.rd(a, 6))
        if size == 0:
            break
        uuid_len = 16 if flags & 0x200 else 2
        raw = g.rd(a + 6, size - 6)
        uuid = raw[:uuid_len]
        val = raw[uuid_len:]
        u = int.from_bytes(uuid, 'little') if uuid_len == 2 else uuid[::-1].hex()
        rows.append({'address': a, 'handle': handle, 'flags': flags, 'uuid': u, 'value': val})
        a += size
    return rows, a


def main():
    db, end = parse_db()
    out = []
    service = ''
    decl_props = {}
    for e in db:
        u, v = e['uuid'], e['value']
        desc = ''
        if u in (0x2800, 0x2801):
            su = int.from_bytes(v, 'little')
            service = f'{su:#06x} {UUID16.get(su, "")}'
            desc = service
        elif u == 0x2803:
            props, vh = v[0], v[1] | v[2] << 8
            cu = int.from_bytes(v[3:], 'little')
            decl_props[vh] = props
            desc = f'value handle {vh:#06x}, uuid {cu:#06x} {UUID16.get(cu, "")}, props {flags_text(props)}'
        elif u == 0x2908:
            desc = f'report ID {v[0]}, type {{1: "input", 2: "output", 3: "feature"}}[{v[1]}]'
            desc = f'report ID {v[0]}, type ' + {1: 'input', 2: 'output', 3: 'feature'}.get(v[1], str(v[1]))
        name = UUID16.get(u, '') if isinstance(u, int) else ''
        static = ''
        src = READ_CB.get(e['handle'])
        if src and u not in (0x2800, 0x2803):
            kind, addr, ln, note = src
            if e['handle'] in STRING_LITERALS:
                lit = STRING_LITERALS[e['handle']]
                found = g.fw().find(lit + b'\0')
                b = lit
                where = f'flash {found + g.BASE:#x}'
            elif kind == 'flash':
                b = g.rd(addr, ln)
                where = f'flash {addr:#x}'
            else:
                b = g.ram_data(addr, ln or 32)
                if ln is None:
                    b = b.split(b'\0', 1)[0]
                where = f'RAM {addr:#x} (.data image)'
            static = f'{where}: {g.hexs(b) if e["handle"] not in (0x42,) else "(183 B report map)"}'
            if all(32 <= c < 127 for c in b) and b:
                static += f' = "{b.decode()}"'
            if note:
                static += f' [{note}]'
        elif e['handle'] in CCCD_READ:
            static = 'CCCD (att_ccc_get)'
        out.append({'handle': f'{e["handle"]:#06x}', 'service': service,
                    'type': f'{u:#06x}' if isinstance(u, int) else u, 'type_name': name,
                    'att_flags': f'{e["flags"]:#06x} {flags_text(e["flags"])}',
                    'value_in_db': g.hexs(v), 'decoded': desc, 'read_callback_value': static,
                    'entry_address': f'{e["address"]:#x}'})
    g.write_csv('ble_gatt_db.csv', out)

    report_handles = [g.u16(REPORT_HANDLES + 2 * i) for i in range(7)]
    refs = [r for r in out if r['type'] == '0x2908']
    pnp = g.rd(0x1E25E13, 7)
    hidinfo = g.rd(0x1E25DA7, 4)
    adv = {
        'built_by': 'link_ble_build_adv_data 0x1E18B88 (code, not a table)',
        'adv_data': ['02 01 06  (Flags: LE General Discoverable, BR/EDR not supported)',
                     '03 03 12 18  (Complete 16-bit UUIDs: 0x1812 HID)',
                     '03 19 C1 03  (Appearance 0x03C1 keyboard, from RAM 0x4342)',
                     'NN 09 <name>  (Complete Local Name, only if strlen(name) <= 17; otherwise sent in scan response)'],
        'adv_interval_units_0p625ms': '0x3C (37.5 ms) or 0x20 (20 ms) when 0x7754 == 0',
        'device_name_default_data': g.ram_data(0x4322, 32).split(b'\0', 1)[0].decode(),
        'device_name_runtime': [s for s in ('Lenovo GK10 Lite', 'wireless') if g.fw().find(s.encode()) >= 0],
        'appearance_default_data': f'{struct.unpack("<H", g.ram_data(0x4342, 2))[0]:#06x}',
    }
    ble = {
        'att_db': {'address': hex(ATT_DB), 'file_offset': hex(ATT_DB - g.BASE), 'end': hex(end),
                   'size': end + 2 - ATT_DB, 'entries': len(db), 'format': 'u16 size, u16 flags, u16 handle, uuid16/128, value (btstack/JieLi profile_data)'},
        'hid_report_notify_handles': {'address': hex(REPORT_HANDLES), 'values': {f'index {i}': f'{h:#06x}' for i, h in enumerate(report_handles)},
                                      'note': 'u16[7]; hid_ble_notify_report uses index 1..6 (index 0 unused = 0)'},
        'report_references': [{'handle': r['handle'], 'ref': r['decoded']} for r in refs],
        'hid_information': {'address': '0x1e25da7', 'bcdHID': f'{hidinfo[0] | hidinfo[1] << 8:#06x}',
                            'country': hidinfo[2], 'flags': f'{hidinfo[3]:#04x}'},
        'pnp_id': {'address': '0x1e25e13', 'vendor_id_source': pnp[0], 'vendor_id': f'{pnp[1] | pnp[2] << 8:#06x}',
                   'product_id': f'{pnp[3] | pnp[4] << 8:#06x}', 'version': f'{pnp[5] | pnp[6] << 8:#06x}'},
        'connection_parameter_table': {'address': '0x1e26040',
                                       'tuples_min_max_latency_timeout': [list(struct.unpack('<4H', g.rd(0x1E26040 + 8 * i, 8))) for i in range(3)],
                                       'units': 'interval 1.25 ms, timeout 10 ms'},
        'advertising': adv,
    }
    g.write_json('ble.json', ble)
    return ble, out


if __name__ == '__main__':
    main()
