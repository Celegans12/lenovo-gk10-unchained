/* Entered by the patched out-of-range branch at 0x1E1E812 (mode > 13) with r0 = mode, r8 = 0x7560. */
.text
.globl mode14_stub
mode14_stub:
    if (r0 != 14) goto isr_effect_tail
    call mode14_render
    goto isr_effect_tail
