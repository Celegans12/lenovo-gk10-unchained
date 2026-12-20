// Create functions at seed addresses (hex, one per line) gathered from the
// linear objdump: call targets and code pointers whose first instruction is a
// register push. Arg 0: seeds file. Skips seeds already inside instructions.
// @category GK10
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Listing;
import java.nio.file.Files;
import java.nio.file.Path;

public class GK10SeedFunctions extends GhidraScript {
    @Override
    public void run() throws Exception {
        Listing listing = currentProgram.getListing();
        int made = 0, skipped = 0;
        for (String line : Files.readAllLines(Path.of(getScriptArgs()[0]))) {
            line = line.trim();
            if (line.isEmpty()) continue;
            Address a = toAddr(Long.parseLong(line, 16));
            if (getFunctionAt(a) != null) continue;
            var cu = listing.getCodeUnitContaining(a);
            boolean insideOther = listing.getInstructionContaining(a) != null && listing.getInstructionAt(a) == null;
            if (insideOther || listing.getDefinedDataContaining(a) != null) { skipped++; continue; }
            new DisassembleCommand(a, null, true).applyTo(currentProgram, monitor);
            if (listing.getInstructionAt(a) != null && createFunction(a, null) != null) made++;
            else skipped++;
        }
        println("GK10 seeds: created " + made + ", skipped " + skipped);
    }
}
