/* Fixed, bounded SPI0 status-register-1/2 capture. RAM helper only.
 * No opcode parameter, WREN, program, erase, status write, DMA or timer call.
 * Only controller direction/ACK, its byte FIFO, and the observed CS bit change.
 * A timeout deasserts CS and disables SPI0; host must stop, not retry.
 */
typedef unsigned int u32;
typedef unsigned char u8;
#ifdef PROBE_HOST_TEST
extern u32 probe_rd(u32 address);
extern void probe_wr(u32 address, u32 value);
extern u8 probe_rd8(u32 address);
#else
#define probe_rd(a) (*(volatile u32 *)(a))
#define probe_wr(a,v) (*(volatile u32 *)(a) = (v))
#define probe_rd8(a) (*(volatile u8 *)(a))
#endif
#define CON 0x1e1c00u
#define BUF (CON + 8u)
#define LIMIT 65536u

static u32 bounded_wait(void) {
    u32 n;
    for (n = 1; n <= LIMIT; ++n) {
        if (probe_rd(CON) & 0x8000u) {
            probe_wr(CON, probe_rd(CON) | 0x4000u);
            return n;
        }
    }
    return 0;
}

void status_probe(u32 *out, u32 address, u32 length) {
    u32 con, route, cs, bit, gpio, tx, rx, i;
    /* Fixed call contract checked again before any MMIO access. */
    if (address > 1 || length != 64) return;
    for (i = 0; i < 16; ++i) out[i] = 0;
    out[0] = 0x31525347u + (address << 24); /* bytes GSR1 or GSR2 */
    out[1] = 2;           /* refused precondition */
    con = probe_rd(CON);
    out[12] = probe_rd(0x1e5118u);
    route = (out[12] >> 16) & 3;
    out[2] = con;
    out[6] = route;
    /* Official cpu.h declares BAUD write-only; do not pretend it reads back. */
    out[8] = 0xffffffffu;
    out[9] = probe_rd(0x16108u);
    out[10] = probe_rd(0x16110u);
    out[11] = probe_rd8(0x16144u);
    out[14] = probe_rd(0x1e511cu);
    out[15] = probe_rd(0x1613cu);
    if (out[9] != 0 || probe_rd(0x14720u) != CON ||
        out[11] != 0 || route > 1 ||
        (con & 0xffffe000u) != 0 ||
        ((con & 0xfffu) != 0x21u && (con & 0xfffu) != 0x29u)) return;
    cs = route ? 0x1e5000u : 0x1e50c0u;
    bit = route ? 0x2000u : 8u;
    gpio = probe_rd(cs);
    out[7] = gpio;
    out[13] = probe_rd(cs + 8u);
    if (!(gpio & bit) || (out[13] & bit)) return;
    probe_wr(cs, probe_rd(cs) & ~bit);
    probe_wr(CON, probe_rd(CON) & ~0x1000u);
    probe_wr(BUF, address ? 0x35u : 0x05u);
    tx = bounded_wait();
    out[4] = tx;
    out[1] = 3; /* command-byte timeout; SR1 invalid */
    if (tx) {
        probe_wr(CON, probe_rd(CON) | 0x1000u);
        probe_wr(BUF, 0xffu);
        rx = bounded_wait();
        out[5] = rx;
        out[1] = 4; /* receive-byte timeout; SR1 invalid */
        if (rx) {
            out[3] = probe_rd(BUF) & 0xffu;
            out[1] = 1; /* complete physical SR1 byte */
        }
    }
    probe_wr(cs, probe_rd(cs) | bit);
    if (out[1] == 1) probe_wr(CON, con);
    else probe_wr(CON, probe_rd(CON) & ~1u);
}
