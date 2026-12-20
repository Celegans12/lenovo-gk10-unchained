// Apply curated names from naming/names.tsv (address, kind, name, confidence, evidence).
// Functions get the name plus a plate comment with confidence and evidence;
// data rows get a primary label and an end-of-line comment.
// Arg 0: names.tsv path. Writes a log next to it.
// @category GK10
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.CodeUnit;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.SourceType;
import ghidra.program.model.symbol.Symbol;
import java.io.File;
import java.io.PrintWriter;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

public class GK10ApplyNames extends GhidraScript {
    int typed;

    /** u8 s8 u16 s16 u32 s32 u64 s64 char bool ptr, optionally with [N] (array). */
    ghidra.program.model.data.DataType parseType(String t) {
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("^(\\w+)(?:\\[(\\d+)\\])?$").matcher(t);
        if (!m.matches()) return null;
        ghidra.program.model.data.DataType b;
        switch (m.group(1)) {
            case "u8": b = ghidra.program.model.data.UnsignedCharDataType.dataType; break;
            case "s8": b = ghidra.program.model.data.SignedCharDataType.dataType; break;
            case "char": b = ghidra.program.model.data.CharDataType.dataType; break;
            case "bool": b = ghidra.program.model.data.BooleanDataType.dataType; break;
            case "u16": b = ghidra.program.model.data.UnsignedShortDataType.dataType; break;
            case "s16": b = ghidra.program.model.data.ShortDataType.dataType; break;
            case "u32": b = ghidra.program.model.data.UnsignedIntegerDataType.dataType; break;
            case "s32": b = ghidra.program.model.data.IntegerDataType.dataType; break;
            case "u64": b = ghidra.program.model.data.UnsignedLongLongDataType.dataType; break;
            case "s64": b = ghidra.program.model.data.LongLongDataType.dataType; break;
            case "ptr": b = new ghidra.program.model.data.PointerDataType(); break;
            default: return null;
        }
        if (m.group(2) == null) return b;
        int n = Integer.parseInt(m.group(2));
        return new ghidra.program.model.data.ArrayDataType(b, n, b.getLength());
    }
    @Override
    public void run() throws Exception {
        File in = new File(getScriptArgs()[0]);
        List<String> lines = Files.readAllLines(in.toPath());
        int fn = 0, data = 0, skipped = 0;
        typed = 0;
        try (PrintWriter log = new PrintWriter(new File(in.getParentFile(), "apply-log.txt"), "UTF-8")) {
            for (String line : lines.subList(1, lines.size())) {
                if (line.isBlank()) continue;
                String[] c = line.split("\t", -1);
                if (c.length < 5) { log.println("BAD ROW: " + line); skipped++; continue; }
                Address a = toAddr(Long.parseLong(c[0], 16));
                String note = "[" + c[3] + "] " + c[4];
                if (c[1].equals("function")) {
                    Function f = getFunctionAt(a);
                    if (f == null) { log.println("NO FUNCTION at " + c[0] + " for " + c[2]); skipped++; continue; }
                    f.setName(c[2], SourceType.USER_DEFINED);
                    f.setComment(note);
                    fn++;
                } else {
                    Symbol s = createLabel(a, c[2], true, SourceType.USER_DEFINED);
                    currentProgram.getListing().setComment(a, CodeUnit.EOL_COMMENT, note);
                    if (s == null) { log.println("LABEL FAILED at " + c[0]); skipped++; } else data++;
                    if (c.length > 5 && !c[5].isBlank()) {
                        ghidra.program.model.data.DataType dt = parseType(c[5].trim());
                        if (dt == null) { log.println("BAD TYPE " + c[0] + " " + c[5]); continue; }
                        try {
                            Address end = a.add(dt.getLength() - 1);
                            if (currentProgram.getListing().getInstructions(new ghidra.program.model.address.AddressSet(a, end), true).hasNext()) {
                                log.println("TYPE SKIPPED (code) " + c[0]); continue; }
                            currentProgram.getListing().clearCodeUnits(a, end, false);
                            currentProgram.getListing().createData(a, dt);
                            typed++;
                        } catch (Exception e) { log.println("TYPE FAILED " + c[0] + " " + c[5] + ": " + e.getMessage()); }
                    }
                }
            }
            String s = "names applied: functions=" + fn + " data=" + data + " typed=" + typed + " skipped=" + skipped;
            log.println(s);
            println(s);
        }
    }
}
