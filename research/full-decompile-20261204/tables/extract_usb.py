"""USB descriptors and HID report descriptors (USB + the BLE report map), decoded.
Reads firmware/GK10-Lite-98-app.bin (offline only)."""
import gk10common as g

DEVICE_DESC = 0x1E25FB5        # 18 B, returned for GET_DESCRIPTOR(device) at 0x1E14CC8
CONFIG_HEADER = 0x1E257BC      # 9 B, copied by the config builder, totals patched at runtime
INTERFACES = [                 # (name, address, size, endpoints, report descriptor)
    ('boot keyboard', 0x1E25C14, 25, 'EP 0x81 IN', 0x1E2630A),
    ('composite (report IDs 1,2,3,4,6)', 0x1E25C2D, 25, 'EP 0x83 IN', 0x1E26574),
    ('vendor (AA 55 CC 33 protocol)', 0x1E2608E, 32, 'EP 0x84 IN / 0x04 OUT', 0x1E26110),
]
STRINGS = [  # (index, address or None, note)
    (0, None, 'built in code at 0x1E14DBE: 04 03 09 04 (English US)'),
    (1, 0x1E261A2, 'device_desc + 0x1ED at 0x1E14E0A, 0x28 bytes'),
    (2, 0x1E260AE, 'device_desc + 0xF9 at 0x1E14E18, 0x20 bytes'),
    (3, None, 'built in code at 0x1E14E26: 16 hex digits of 8 bytes at RAM 0x7B3C (per-device value)'),
]
BLE_REPORT_MAP = 0x1E266B2     # served for ATT handle 0x42 (read callback length 0xB7)

DT = {1: 'DEVICE', 2: 'CONFIGURATION', 3: 'STRING', 4: 'INTERFACE', 5: 'ENDPOINT', 0x21: 'HID',
      0x22: 'REPORT'}


def decode_std(b):
    out = []
    i = 0
    while i + 2 <= len(b) and b[i]:
        ln, ty = b[i], b[i + 1]
        d = b[i:i + ln]
        e = {'offset': i, 'type': DT.get(ty, hex(ty)), 'bytes': g.hexs(d)}
        if ty == 1:
            e.update(bcdUSB=f'{d[2] | d[3] << 8:#06x}', bDeviceClass=d[4], bMaxPacketSize0=d[7],
                     idVendor=f'{d[8] | d[9] << 8:#06x}', idProduct=f'{d[10] | d[11] << 8:#06x}',
                     bcdDevice=f'{d[12] | d[13] << 8:#06x}', iManufacturer=d[14], iProduct=d[15],
                     iSerialNumber=d[16], bNumConfigurations=d[17])
        elif ty == 2:
            e.update(wTotalLength=d[2] | d[3] << 8, bNumInterfaces=d[4], bConfigurationValue=d[5],
                     iConfiguration=d[6], bmAttributes=f'{d[7]:#04x}', bMaxPower_mA=d[8] * 2,
                     note='wTotalLength/bNumInterfaces are 0 in flash and filled by usb_build_config_desc')
        elif ty == 4:
            e.update(bInterfaceNumber=d[2], bAlternateSetting=d[3], bNumEndpoints=d[4],
                     bInterfaceClass=d[5], bInterfaceSubClass=d[6], bInterfaceProtocol=d[7],
                     note='interface number patched at runtime')
        elif ty == 0x21:
            e.update(bcdHID=f'{d[2] | d[3] << 8:#06x}', bCountryCode=d[4], bNumDescriptors=d[5],
                     wReportLength=d[7] | d[8] << 8, note='report length 0 in flash, patched at runtime')
        elif ty == 5:
            e.update(bEndpointAddress=f'{d[2]:#04x}', bmAttributes=f'{d[3]:#04x} (interrupt)' if d[3] == 3 else f'{d[3]:#04x}',
                     wMaxPacketSize=d[4] | d[5] << 8, bInterval=d[6])
        out.append(e)
        i += ln
    return out


def main():
    res = {'device': {'address': hex(DEVICE_DESC), 'file_offset': hex(DEVICE_DESC - g.BASE),
                      'decoded': decode_std(g.rd(DEVICE_DESC, 18))},
           'configuration_header': {'address': hex(CONFIG_HEADER), 'decoded': decode_std(g.rd(CONFIG_HEADER, 9))},
           'interfaces': [], 'strings': [], 'report_descriptors': []}
    text = ['# GK10 Lite 98 HID report descriptors (decoded from the original app)', '']
    for name, addr, size, eps, rep in INTERFACES:
        res['interfaces'].append({'name': name, 'address': hex(addr), 'size': size, 'endpoints': eps,
                                  'report_descriptor': hex(rep), 'decoded': decode_std(g.rd(addr, size))})
    # lengths: 0x41 / 0x9E are stored next to the descriptor pointers in app_keyboard_init
    # (decompile: DAT_00007730 = 0x41, DAT_00007740 = 0x9e); 0x22 from hid_vendor_desc_config;
    # 0xB7 from ble_att_read_callback (handle 0x42).
    for name, addr, length in [('USB boot keyboard (no report ID)', 0x1E2630A, 0x41),
                               ('USB composite keyboard/system/consumer/vendor', 0x1E26574, 0x9E),
                               ('USB vendor interface (usage page FF02)', 0x1E26110, 0x22),
                               ('BLE HID-over-GATT report map (ATT handle 0x42)', BLE_REPORT_MAP, 0xB7)]:
        raw = g.rd(addr, length)
        t, end, reports = g.hid_report_text(name, addr, raw)
        if raw[end - 1] != 0xC0 or raw[end:].strip(bytes(1)):
            raise SystemExit(f'report descriptor at {addr:#x} does not end with End Collection')
        text.append(t)
        res['report_descriptors'].append({'name': name, 'address': hex(addr), 'length': end,
                                          'bytes': g.hexs(raw[:end]), 'reports': [
                                              {k: v for k, v in r.items() if k != 'fields'} for r in reports]})
    for idx, addr, note in STRINGS:
        if addr is None:
            res['strings'].append({'index': idx, 'address': '', 'value': '', 'note': note})
            continue
        ln = g.u8(addr)
        s = g.rd(addr + 2, ln - 2).decode('utf-16le')
        res['strings'].append({'index': idx, 'address': hex(addr), 'bLength': ln, 'value': s, 'note': note})
    g.write_json('usb_descriptors.json', res)
    g.write_text('hid_report_descriptors.txt', '\n'.join(text))
    g.write_csv('usb_strings.csv', res['strings'], ['index', 'address', 'bLength', 'value', 'note'])
    return res


if __name__ == '__main__':
    main()
