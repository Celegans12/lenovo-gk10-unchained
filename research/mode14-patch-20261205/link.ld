SECTIONS {
  . = BLOB_ADDR;
  .text : { stub.o(.text*) mode14.o(.text*) }
  isr_effect_tail = 0x1E1FD66;
  /DISCARD/ : { *(.comment) *(.note*) *(.ARM*) *(.debug*) }
}
