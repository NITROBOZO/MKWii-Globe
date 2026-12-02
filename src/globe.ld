ENTRY(globe_draw)
SECTIONS {
 . = 0x80002000;
 .text : { *(.text.entry) *(.text*) }
 .rodata : { *(.rodata*) }
 .data : { *(.data*) }
 .bss : { *(.bss*) *(COMMON) }
 . = ALIGN(32);
 end = .;
 ASSERT(end <= 0x80003000, "Payload exceeds reserved test area")
 /DISCARD/ : { *(.comment) *(.eh_frame*) }
}
