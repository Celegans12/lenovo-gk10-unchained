// Pre-analysis script: give the GK10 app image its real runtime memory map.
// Flash app is imported raw at 0x1E00120 (code0 in the JieLi BR23 linker map).
// Startup at 0x1E00188 copies 0x4508 bytes from flash 0x1E2881C to RAM 0x0,
// zeroes 0x5240..0xB168, and sets sp = 0x51F0. MMIO lives at 0x1E0000..0x1EFFFF.
// Mask ROM dump (0x110000..0x1127FF) is optional, passed as script arg 0.
// @category GK10
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.SourceType;
import java.io.File;
import java.io.FileInputStream;

public class GK10SetupMemory extends GhidraScript {
    static final long FLASH_BASE = 0x1E00120L;
    static final long DATA_LMA = 0x1E2881CL;
    static final int DATA_LEN = 0x4508;
    static final long RAM_SIZE = 0x30000L;

    @Override
    public void run() throws Exception {
        Memory mem = currentProgram.getMemory();
        MemoryBlock flash = mem.getBlock(toAddr(FLASH_BASE));
        if (flash == null) throw new IllegalStateException("app not loaded at 0x1E00120");
        flash.setName("flash_code0");
        flash.setWrite(false);
        flash.setExecute(true);

        // RAM: zero-initialised, then .data image copied in like the startup loop does.
        MemoryBlock ram = mem.createInitializedBlock("ram0", toAddr(0), RAM_SIZE, (byte) 0, monitor, false);
        ram.setRead(true); ram.setWrite(true); ram.setExecute(true);
        byte[] data = new byte[DATA_LEN];
        mem.getBytes(toAddr(DATA_LMA), data);
        mem.setBytes(toAddr(0), data);
        createLabel(toAddr(0), "ram_data_start", true, SourceType.ANALYSIS);
        createLabel(toAddr(DATA_LEN), "ram_data_end", true, SourceType.ANALYSIS);
        createLabel(toAddr(0x5240), "ram_bss_start", true, SourceType.ANALYSIS);
        createLabel(toAddr(0x5240 + 0x5F28), "ram_bss_end", true, SourceType.ANALYSIS);
        createLabel(toAddr(0x51F0), "initial_sp", true, SourceType.ANALYSIS);
        createLabel(toAddr(DATA_LMA), "data_load_image", true, SourceType.ANALYSIS);

        // Peripheral registers: volatile so the decompiler keeps every access.
        MemoryBlock sfr = mem.createUninitializedBlock("sfr", toAddr(0x1E0000), 0x10000, false);
        sfr.setRead(true); sfr.setWrite(true); sfr.setExecute(false); sfr.setVolatile(true);
        // High-speed peripherals (SFC, PSRAM, EQ, ...) and CPU core registers (MMU, debug, q32DSP core
        // file at 0x10F000: ICFGxx, IPMASK). Bases from the JieLi SDK headers br23.h / csfr.h.
        for (long[] blk : new long[][] {{0x1F0000L, 0x10000L}, {0x100000L, 0x10000L}}) {
            MemoryBlock b = mem.createUninitializedBlock(blk[0] == 0x1F0000L ? "sfr_hs" : "csfr", toAddr(blk[0]), blk[1], false);
            b.setRead(true); b.setWrite(true); b.setExecute(false); b.setVolatile(true);
        }

        String[] args = getScriptArgs();
        if (args.length > 0 && new File(args[0]).isFile()) {
            File rom = new File(args[0]);
            try (FileInputStream in = new FileInputStream(rom)) {
                MemoryBlock mr = mem.createInitializedBlock("mask_rom", toAddr(0x110000), in, rom.length(), monitor, false);
                mr.setRead(true); mr.setWrite(false); mr.setExecute(true);
                // Instruction-bus alias of the ROM (calls to 0x21127A8.. are ROM 0x1127A8..).
                MemoryBlock ra = mem.createByteMappedBlock("mask_rom_ibus", toAddr(0x2110000), toAddr(0x110000), rom.length(), false);
                ra.setRead(true); ra.setExecute(true);
            }
        }

        // Instruction-bus alias of RAM: code copied in with .data runs at 0x2000000 + ram offset
        // (e.g. 0x20000E2 -> RAM 0xE2, which starts with a register push).
        MemoryBlock rc = mem.createByteMappedBlock("ram0_ibus", toAddr(0x2000000), toAddr(0), RAM_SIZE, false);
        rc.setRead(true); rc.setWrite(false); rc.setExecute(true);

        Address entry = toAddr(FLASH_BASE);
        currentProgram.getSymbolTable().addExternalEntryPoint(entry);
        createLabel(entry, "reset_entry", true, SourceType.ANALYSIS);
        disassemble(entry);
        createFunction(entry, "reset_entry");
        println("GK10 memory map applied");
    }
}
