/* Replace only 12C0C..12C19; preserve the stock send/chunk loop at 12C1A.
 * Callee must preserve r4/r6/r7/r9/r10/r11 used by that existing dispatcher.
 */
.section .hook,"ax",@progbits
.global fd05_hook
fd05_hook:
    r0 = r11
    r1 = r9
    r2 = r4
    r3 = r7
    call fd05_selector
    nop
