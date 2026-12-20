/* Offline app-only diagnostic: AE10 exposes [0x7570, 0x76f0).
 * Section offset zero maps to app 0x2071c. r6 is set to 0x7560 by the
 * unchanged callback prologue; offset and buffer_size are uint16_t.
 */
.text
.globl diagnostic_ae10
diagnostic_ae10:
    r4 = 384
    if (r5 == 0) goto existing_return
    r1 = r9 + r7
    if (r1 > r4) goto existing_return
    r1 = r6 + 16
    r1 += r7
    goto existing_copy
.globl diagnostic_body_end
diagnostic_body_end:
.org 0x2088e - 0x2071c
existing_copy:
.org 0x20898 - 0x2071c
existing_return:
