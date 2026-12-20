/* OFFLINE ANALYSIS ONLY. No transport or activation path is supplied.
 * Native FB01/FB04 remain present and callable in this analysis image.
 * This selector is NOT a target-side mutation guard or a flash permit.
 */
typedef unsigned char u8;
typedef unsigned int u32;
_Static_assert(sizeof(u8)==1 && sizeof(u32)==4,"fixed native widths");
extern void status_probe(u32 *out,u32 selector,u32 length);
/* Exact existing driver ABI at 0x1360E, after the stock 0x12926 adapter:
 * r0=device (unused by that driver), r1=out, r2=length, r3=raw address.
 * Linker binding is absolute to the pinned helper, never an SDK function.
 */
extern u32 stock_flash_read(u32 device,u8 *out,u32 length,u32 address);

/* The injected hook supplies r11's 23-byte native command header and r9's
 * existing 256-byte scratch at 0x16000. This function has no USB send callback.
 * The unchanged outer FD05 dispatcher still sends its current chunk even on
 * refusal. Refusal therefore emits all-FF scratch, not a SCSI error status.
 * Whole-header/chunk equality prevents a longer request's final 64-byte chunk
 * from being misinterpreted as a fresh status query.
 */
void fd05_selector(const u8 *header,u8 *out,u32 address,u32 length) {
    u32 i,wire,declared;
    for(i=0;i<256;i++) out[i]=0xff;
    wire=(u32)header[0]|((u32)header[1]<<8)|((u32)header[2]<<16)|((u32)header[3]<<24);
    declared=((u32)header[9]<<24)|((u32)header[10]<<16)|((u32)header[11]<<8)|header[12];
    if(wire!=length || header[4]!=0x80 || header[5]!=0 || header[6]!=16 ||
       header[7]!=0xfd || header[8]!=5 || declared!=address ||
       (((u32)header[13]<<8)|header[14])!=length) return;
    for(i=15;i<23;i++) if(header[i]!=0xff) return;
    if(length==64 && address<2) {
        status_probe((u32 *)out,address,64);
    } else if(length==256 && address<=0x7ff00u) {
        (void)stock_flash_read(0,out,256,address);
    }
}
