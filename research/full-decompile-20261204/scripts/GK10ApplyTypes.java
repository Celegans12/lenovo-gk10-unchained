// Apply SDK function prototypes (from the archive written by GK10SdkTypesExport) to firmware functions whose
// name is an SDK name (also for _dbus / _flash_copy / _<addr> variants). Only functions named from the SDK
// (plate comment mentions "JieLi SDK") or whose name exists in the archive are touched; names are kept.
// Arg 0: .gdt path. Writes types-log.txt next to the archive.
// @category GK10
import ghidra.app.cmd.function.ApplyFunctionSignatureCmd;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;
import ghidra.program.model.symbol.SourceType;
import java.io.File;
import java.io.PrintWriter;

public class GK10ApplyTypes extends GhidraScript {
    @Override
    public void run() throws Exception {
        File gdt = new File(getScriptArgs()[0]);
        FileDataTypeManager arch = FileDataTypeManager.openFileArchive(gdt, false);
        CategoryPath cat = new CategoryPath("/SDK_FUNCS");
        int applied = 0, missing = 0, failed = 0;
        try (PrintWriter log = new PrintWriter(new File(gdt.getParentFile(), "types-log.txt"), "UTF-8")) {
            FunctionIterator fi = currentProgram.getFunctionManager().getFunctions(true);
            while (fi.hasNext()) {
                Function f = fi.next();
                String n = f.getName();
                if (n.startsWith("FUN_")) continue;
                String base = n.replaceAll("_(dbus|flash_copy)$", "").replaceAll("_[0-9a-f]{8}$", "");
                DataType dt = arch.getDataType(cat, base);
                if (!(dt instanceof FunctionDefinition)) { missing++; continue; }
                FunctionDefinition def = (FunctionDefinition) currentProgram.getDataTypeManager()
                        .resolve(dt, DataTypeConflictHandler.KEEP_HANDLER);
                ApplyFunctionSignatureCmd cmd = new ApplyFunctionSignatureCmd(f.getEntryPoint(), def,
                        SourceType.IMPORTED, false, false);
                if (cmd.applyTo(currentProgram, monitor)) {
                    applied++;
                    if (!f.getName().equals(n)) f.setName(n, SourceType.USER_DEFINED);   // keep our name
                    log.println("OK   " + f.getEntryPoint() + " " + n + " : " + def.getPrototypeString());
                } else { failed++; log.println("FAIL " + f.getEntryPoint() + " " + n + " " + cmd.getStatusMsg()); }
            }
            String s = "SDK prototypes applied=" + applied + " failed=" + failed + " (no SDK prototype for " + missing + " named functions)";
            // global variables: apply the SDK's DWARF type to firmware labels with the same (sanitised) name
            int gapplied = 0, gskip = 0;
            File gt = new File(gdt.getParentFile(), "sdk-global-types.tsv");
            if (gt.isFile()) {
                java.util.Map<String, String[]> types = new java.util.HashMap<>();
                for (String line : java.nio.file.Files.readAllLines(gt.toPath())) {
                    String[] c = line.split("\t");
                    if (c.length == 3) types.put(c[0].replaceAll("[^A-Za-z0-9_]", "_"), c);
                }
                ghidra.program.model.symbol.SymbolIterator si = currentProgram.getSymbolTable().getAllSymbols(true);
                java.util.List<ghidra.program.model.symbol.Symbol> labels = new java.util.ArrayList<>();
                while (si.hasNext()) { ghidra.program.model.symbol.Symbol sy = si.next();
                    if (sy.getSymbolType() == ghidra.program.model.symbol.SymbolType.LABEL) labels.add(sy); }
                for (ghidra.program.model.symbol.Symbol sy : labels) {
                    String[] c = types.get(sy.getName());
                    if (c == null) continue;
                    DataType dt = arch.getDataType(c[1]);
                    var blk = currentProgram.getMemory().getBlock(sy.getAddress());
                    if (dt == null || blk == null || blk.isVolatile() || blk.isExecute() && !blk.getName().equals("ram0")) { gskip++; continue; }
                    DataType rdt = currentProgram.getDataTypeManager().resolve(dt, DataTypeConflictHandler.KEEP_HANDLER);
                    try {
                        var end = sy.getAddress().add(Math.max(rdt.getLength(), 1) - 1);
                        if (currentProgram.getListing().getInstructions(new ghidra.program.model.address.AddressSet(sy.getAddress(), end), true).hasNext()) { gskip++; continue; }
                        currentProgram.getListing().clearCodeUnits(sy.getAddress(), end, false);
                        currentProgram.getListing().createData(sy.getAddress(), rdt);
                        gapplied++; log.println("GLOBAL " + sy.getAddress() + " " + sy.getName() + " : " + rdt.getDisplayName());
                    } catch (Exception e) { gskip++; log.println("GLOBAL-FAIL " + sy.getName() + " " + e.getMessage()); }
                }
            }
            s += "; global types applied=" + gapplied + " skipped=" + gskip;
            log.println(s); println(s);
        } finally { arch.close(); }
    }
}
