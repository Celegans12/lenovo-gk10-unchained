ENTRY(fd05_hook)
stock_flash_read = 0x1360E;
SECTIONS {
    .hook 0x12C0C : { KEEP(*(.hook)) }
    .selector 0x14978 : { *(.text*) *(.rodata*) *(.data*) }
    .bss (NOLOAD) : { *(.bss*) *(COMMON) }
    /DISCARD/ : { *(.comment) }
}
ASSERT(SIZEOF(.hook)==14,"only the fixed FD05 read call site may change")
ASSERT(SIZEOF(.selector)<=0x288,"selector/status exceeds proven zero padding")
ASSERT(SIZEOF(.bss)==0,"no uninitialized global state")
