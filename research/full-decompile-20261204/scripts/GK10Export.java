// Post-analysis export: function list, full decompile, coverage stats.
// Arg 0: output directory.
// @category GK10
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileOptions;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.AddressSetView;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;
import ghidra.program.model.listing.InstructionIterator;
import ghidra.program.model.mem.MemoryBlock;
import java.io.File;
import java.io.PrintWriter;

public class GK10Export extends GhidraScript {
    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        File root = new File(args.length > 0 ? args[0] : ".");
        root.mkdirs();
        DecompInterface ifc = new DecompInterface();
        ifc.setOptions(new DecompileOptions());
        ifc.openProgram(currentProgram);
        int fc = 0, ok = 0;
        try (PrintWriter fo = new PrintWriter(new File(root, "functions.tsv"), "UTF-8");
             PrintWriter co = new PrintWriter(new File(root, "GK10-Lite-98-app.decompiled.c"), "UTF-8");
             PrintWriter so = new PrintWriter(new File(root, "stats.txt"), "UTF-8");
             PrintWriter cg = new PrintWriter(new File(root, "callgraph.tsv"), "UTF-8")) {
            fo.println("entry\tname\tbytes\tcallers\tcallees\tdecompiled");
            co.println("/* Ghidra decompile of firmware/GK10-Lite-98-app.bin at runtime base 0x1E00120.");
            co.println("   Pseudo-C for reading only; it does not compile back into firmware. */");
            FunctionIterator fi = currentProgram.getFunctionManager().getFunctions(true);
            while (fi.hasNext() && !monitor.isCancelled()) {
                Function f = fi.next();
                fc++;
                DecompileResults r = ifc.decompileFunction(f, 30, monitor);
                boolean good = r.decompileCompleted() && r.getDecompiledFunction() != null;
                if (good) {
                    ok++;
                    co.printf("%n/* ===== %s %s ===== */%n%s%n", f.getEntryPoint(), f.getName(),
                        r.getDecompiledFunction().getC());
                } else {
                    co.printf("%n/* ===== %s %s FAILED: %s ===== */%n", f.getEntryPoint(), f.getName(),
                        r.getErrorMessage());
                }
                fo.printf("%s\t%s\t%d\t%d\t%d\t%s%n", f.getEntryPoint(), f.getName(),
                    f.getBody().getNumAddresses(), f.getCallingFunctions(monitor).size(),
                    f.getCalledFunctions(monitor).size(), good ? "yes" : "no");
                StringBuilder sb = new StringBuilder();
                for (Function c : f.getCalledFunctions(monitor)) sb.append(c.getEntryPoint()).append(' ');
                cg.printf("%s\t%s%n", f.getEntryPoint(), sb.toString().trim());
            }
            MemoryBlock flash = currentProgram.getMemory().getBlock("flash_code0");
            long codeBytes = 0;
            InstructionIterator ii = currentProgram.getListing().getInstructions(true);   // all code: flash, RAM, ROM views
            try (PrintWriter io = new PrintWriter(new File(root, "instructions.tsv"), "UTF-8")) {
                while (ii.hasNext()) {
                    var in = ii.next();
                    if (flash.contains(in.getAddress())) codeBytes += in.getLength();
                    io.printf("%s\t%d\t%s%n", in.getAddress(), in.getLength(), in.toString());
                }
            }
            String s = String.format("functions=%d decompiled=%d flash_bytes=%d flash_bytes_as_code=%d (%.1f%%)%n",
                fc, ok, flash.getSize(), codeBytes, 100.0 * codeBytes / flash.getSize());
            so.print(s);
            println(s);
        } finally {
            ifc.dispose();
        }
    }
}
