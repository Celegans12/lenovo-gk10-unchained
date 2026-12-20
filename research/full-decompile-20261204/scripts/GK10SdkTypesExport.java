// Run on the analysed SDK build (sdk.elf, with DWARF): write a Ghidra data-type archive holding every data type
// plus one FunctionDefinition per function (category /SDK_FUNCS, named after the function).
// Arg 0: output .gdt path.
// @category GK10
import ghidra.app.script.GhidraScript;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;
import java.io.File;
import java.util.Iterator;

public class GK10SdkTypesExport extends GhidraScript {
    @Override
    public void run() throws Exception {
        File out = new File(getScriptArgs()[0]);
        if (out.exists()) out.delete();
        FileDataTypeManager arch = FileDataTypeManager.createFileArchive(out);
        int tx = arch.startTransaction("export");
        int types = 0, funcs = 0;
        try {
            DataTypeManager dtm = currentProgram.getDataTypeManager();
            Iterator<DataType> it = dtm.getAllDataTypes();
            while (it.hasNext()) {
                DataType dt = it.next();
                if (dt instanceof BuiltInDataType) continue;
                arch.resolve(dt, DataTypeConflictHandler.KEEP_HANDLER); types++;
            }
            CategoryPath cat = new CategoryPath("/SDK_FUNCS");
            FunctionIterator fi = currentProgram.getFunctionManager().getFunctions(true);
            while (fi.hasNext()) {
                Function f = fi.next();
                if (f.getSignatureSource() == ghidra.program.model.symbol.SourceType.DEFAULT) continue;
                FunctionDefinitionDataType def = new FunctionDefinitionDataType(f, false);
                try { def.setNameAndCategory(cat, f.getName()); } catch (Exception e) { continue; }
                arch.resolve(def, DataTypeConflictHandler.KEEP_HANDLER); funcs++;
            }
        } finally {
            arch.endTransaction(tx, true);
        }
        arch.save(); arch.close();
        // global variables with a DWARF data type: name \t datatype path \t length
        int globals = 0;
        try (java.io.PrintWriter gw = new java.io.PrintWriter(new File(out.getParentFile(), "sdk-global-types.tsv"), "UTF-8")) {
            ghidra.program.model.symbol.SymbolIterator si = currentProgram.getSymbolTable().getAllSymbols(true);
            while (si.hasNext()) {
                ghidra.program.model.symbol.Symbol s = si.next();
                if (s.getSymbolType() != ghidra.program.model.symbol.SymbolType.LABEL || !s.isPrimary()) continue;
                ghidra.program.model.listing.Data d = currentProgram.getListing().getDataAt(s.getAddress());
                if (d == null || !d.isDefined() || d.getDataType() instanceof Undefined) continue;
                gw.printf("%s\t%s\t%d%n", s.getName(), d.getDataType().getDataTypePath().getPath(), d.getLength());
                globals++;
            }
        }
        println("SDK types exported: types=" + types + " function signatures=" + funcs + " globals=" + globals + " -> " + out);
    }
}
