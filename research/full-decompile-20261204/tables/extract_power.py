"""Battery/power tables: level table, charge-full voltages, sleep tables, ADC calibration and the
thresholds used around them. Reads firmware/GK10-Lite-98-app.bin (offline only)."""
import struct
import gk10common as g

BAT_TABLE = 0x1E258E0          # app file 0x257C0, u8[663]; loaded at 0x1E1D540
BAT_LEN = 663
CHG_FULL = 0x1E25770           # u16[16] mV, indexed by charge_full_V config (chg_get_full_voltage_mv)
IDLE_TBL = 0x1E25F64           # u32[4] idle threshold per sleep level 1..4
SLEEP_TBL = 0x1E25F74          # u32[4] sleep timer (ms) per sleep level 1..4


def double_at(hi_site, lo_site=None):
    hi = g.mov_imm32(hi_site)
    lo = g.mov_imm32(lo_site) if lo_site else 0
    return struct.unpack('<d', struct.pack('<II', lo, hi))[0]


def main():
    tbl = g.rd(BAT_TABLE, BAT_LEN)
    bias = g.mov_imm32(0x1E1D5BC)                     # 0xF804 = -2044 (16-bit add)
    base = 0x10000 - bias
    thr_low = g.cmp_imm12(0x1E1D546)                  # 0x824: adjusted avg < this -> table[0]
    clamp_idx = g.mov_imm16(0x1E1D5C6)                # 0x295: index used when avg > 0xABA
    rows = []
    for i, v in enumerate(tbl):
        rows.append({'index': i, 'sum_div_100': base + i, 'adjusted_avg': base + i + 40, 'target_percent': v})
    g.write_csv('battery_level_table.csv', rows)
    runs = []
    start = 0
    for i in range(1, BAT_LEN + 1):
        if i == BAT_LEN or tbl[i] != tbl[start]:
            runs.append({'percent': tbl[start], 'index_from': start, 'index_to': i - 1,
                         'sum_div_100_from': base + start, 'sum_div_100_to': base + i - 1})
            start = i
    chg = [g.u16(CHG_FULL + 2 * i) for i in range(16)]
    idle = [g.u32(IDLE_TBL + 4 * i) for i in range(4)]
    sleep = [g.u32(SLEEP_TBL + 4 * i) for i in range(4)]
    adc_step = double_at(0x1E12ED4, 0x1E12ECE)
    adc_ref = double_at(0x1E12EF2)
    res = {
        'battery_level_table': {
            'address': hex(BAT_TABLE), 'file_offset': hex(BAT_TABLE - g.BASE), 'size': BAT_LEN,
            'format': 'u8 percent per index', 'runs': runs,
            'lookup': (f'avg = sum_of_100_samples/100 + 40 (stored at 0x76CC); '
                       f'if avg < {thr_low} ({thr_low:#x}): target = table[0]; if avg <= 999 as well: target 71, critical flag 0x76D4; '
                       f'else index = sum/100 - {base} ({bias:#x} added), clamped to {clamp_idx} when avg > 0xABA'),
            'code': 'kb_app_event_handler 0x1E1D532..0x1E1D5D0',
            'confidence': 'high (values); medium (unit of the averaged ADC value)',
        },
        'charge_full_voltage_mv': {'address': hex(CHG_FULL), 'size': 32, 'format': 'u16[16] mV',
                                   'values': chg, 'index': 'platform data byte (g_chg_platform_data + 2), 0..15',
                                   'confidence': 'high'},
        'sleep_levels': {
            'idle_threshold_table': {'address': hex(IDLE_TBL), 'format': 'u32[4]', 'values': idle},
            'sleep_timer_ms_table': {'address': hex(SLEEP_TBL), 'format': 'u32[4] ms (sys_timer_modify)', 'values': sleep,
                                     'minutes': [v / 60000 for v in sleep]},
            'index': 'pwr_set_sleep_level(level), level 1..4 -> entry level-1; other values -> 120000 / 900000',
            'confidence': 'high (values), medium (idle-threshold unit)',
        },
        'adc_calibration': {
            'function': 'adc_get_voltage 0x1E12E68',
            'formula': f'mV = raw * ({adc_ref:g} +/- trim5 * {adc_step:g}) / vbg_raw; trim5 = (boot_info.trim_value >> 4) & 0x1F, sign = bit 5 of (trim_value >> 4)',
            'constants': {'vbg_nominal_mV': adc_ref, 'trim_step_mV': adc_step,
                          'sites': ['0x1e12ece/0x1e12ed4 (3.2 as double)', '0x1e12ef2 (1168.0 high word)']},
            'vbat_channel': '0x50000F averages 16 samples from 0x7A0A; battery pin PC6 (ADC ch 0xB)',
            'confidence': 'high',
        },
        'thresholds': {
            'low_battery_set_at_or_below': g.cmp_imm12(0x1E1D76A),
            'low_battery_clear_at_or_above': g.cmp_imm12(0x1E1D688),
            'full_hold_count_limit': (g.u16(0x1E1D222) & 0xFFF),   # 4-byte 'if (r >= #imm12)' form
            'full_hold_reset_on_plug_in': g.mov_imm16(0x1E1D224),
            'sites': {'low set': '0x1e1d76a', 'low clear': '0x1e1d688', 'full hold': '0x1e1d220/0x1e1d224, 0x1e1cf96'},
            'note': 'counts are in battery-sample units (see wiki/subsystems/power-battery.md)',
        },
    }
    g.write_json('power_tables.json', res)
    g.write_csv('battery_level_runs.csv', runs)
    return res


if __name__ == '__main__':
    main()
