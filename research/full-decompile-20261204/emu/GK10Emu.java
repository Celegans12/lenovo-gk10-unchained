// GK10 offline test bench: runs firmware functions in Ghidra's p-code emulator (PcodeEmulator).
// Usage (headless, read-only, see emu\run-emu.ps1):
//   analyzeHeadless <proj> GK10Full -process GK10-Lite-98-app.bin -noanalysis -readOnly
//       -scriptPath <emu> -postScript GK10Emu.java <spec.txt> [<out.txt>]
// The spec file format is documented in wiki\emulation.md and at the top of tests\*.txt.
//
// Memory: every initialised or byte-mapped block of the program is copied into the emulator
// (flash 0x1E00120, RAM 0x0 with .data from the load image + zeroed .bss, mask ROM 0x110000 and the
// instruction-bus aliases 0x2000000 / 0x2110000). Stores to RAM are mirrored into the 0x2000000 alias.
// MMIO (0x100000-0x1FFFFF): reads return the last written / preset value (0 by default) and are logged;
// writes are logged. A small model of the CRC16 peripheral (JL_CRC_FIFO 0x1E3500 / JL_CRC_REG 0x1E3504)
// can be enabled per test with "crcmodel".
// Calls: rets = SENTINEL; execution stops when the counter reaches it. Stubbed functions return
// immediately (r0 = ret value, logged with r0-r3 and optional buffer dumps).
//
// Modes: "raw" = the JieLi SLEIGH semantics exactly as Ghidra emulates them.
//        "fixed" = bench semantics; every instruction is decoded with the all-zero (default) context and
//          the bench itself implements the constructs the SLEIGH gets wrong (see wiki\emulation.md):
//          1. rep blocks (register and immediate count) really repeat; count 0 skips the block;
//          2. parallel pairs ("X #" + delay-slot Y) both read the pre-pair register values;
//          3. if/else blocks are counted in issue slots (a parallel pair is one slot); a taken branch
//             inside a block ends it.
//        "both" (default) runs fixed then raw and reports any difference. Expectations count in fixed mode.
// @category GK10
import ghidra.app.script.GhidraScript;
import ghidra.pcode.emu.PcodeEmulationCallbacks;
import ghidra.pcode.emu.PcodeEmulator;
import ghidra.pcode.emu.PcodeThread;
import ghidra.pcode.exec.PcodeArithmetic;
import ghidra.pcode.exec.PcodeArithmetic.Purpose;
import ghidra.pcode.exec.PcodeExecutorState;
import ghidra.pcode.exec.PcodeExecutorStatePiece.Reason;
import ghidra.pcode.exec.PcodeFrame;
import ghidra.pcode.exec.PcodeProgram;
import ghidra.pcode.exec.PcodeUseropLibrary;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSpace;
import ghidra.program.model.lang.Language;
import ghidra.program.model.lang.Register;
import ghidra.program.model.listing.Instruction;
import ghidra.program.model.listing.Listing;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.pcode.PcodeOp;
import ghidra.program.model.scalar.Scalar;
import ghidra.program.model.symbol.Symbol;
import ghidra.program.model.lang.RegisterValue;
import ghidra.app.util.PseudoDisassembler;
import ghidra.app.util.PseudoDisassemblerContext;
import ghidra.app.util.PseudoInstruction;

import java.io.*;
import java.nio.file.*;
import java.util.*;

public class GK10Emu extends GhidraScript {

    static final long SENTINEL = 0x0FFFFFF0L;
    static final long MMIO_LO = 0x100000L, MMIO_HI = 0x200000L;
    static final long RAM_SIZE = 0x30000L, RAM_IBUS = 0x2000000L;

    PrintWriter out;
    Language lang;
    AddressSpace ram;
    Listing listing;

    // ---------------------------------------------------------------- spec model
    static class Stub { long addr; String name; long ret; List<String[]> dumps = new ArrayList<>(); }
    static class Call { long addr; String name; Map<String, Long> regs = new LinkedHashMap<>(); List<Object[]> pre = new ArrayList<>(); }
    static class Test {
        String name; String mode = "both"; long maxSteps = 200000; boolean trace = false, crcModel = false;
        long stackTop = 0x2B000L;
        List<Call> calls = new ArrayList<>();
        List<Object[]> mems = new ArrayList<>();        // {addr, byte[]}
        Map<Long, long[]> mmio = new LinkedHashMap<>(); // addr -> sequence of read values
        Map<Long, Stub> stubs = new LinkedHashMap<>();
        List<String[]> expects = new ArrayList<>();     // {"reg", name, value} / {"mem", addr, hex}
        List<long[]> dumps = new ArrayList<>();
    }

    // ---------------------------------------------------------------- per-run state
    static class Run {
        Test t; String mode; boolean fixed;
        PcodeEmulator emu; PcodeThread<byte[]> th; PcodeArithmetic<byte[]> ar;
        TreeMap<Long, Integer> origByte = new TreeMap<>();   // RAM addr -> byte before first write
        TreeMap<Long, Integer> newByte = new TreeMap<>();
        List<String> mmioLog = new ArrayList<>();
        List<String> stubLog = new ArrayList<>();
        List<String> fixLog = new ArrayList<>();
        List<String> userops = new ArrayList<>();
        Map<Long, Integer> mmioSeqPos = new HashMap<>();
        Deque<long[]> loops = new ArrayDeque<>();  // {start, end, remaining, regIndex or -1, repAddr}
        long steps = 0; String stop = ""; long crc = 0;
        long curPc = 0;
        IfState ifs;
        List<String> traceLog = new ArrayList<>();
        Map<String, Long> results = new LinkedHashMap<>();
    }
    Run cur;

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length < 1) throw new IllegalArgumentException("usage: GK10Emu.java <spec> [out]");
        File spec = new File(args[0]);
        File outFile = args.length > 1 ? new File(args[1])
            : new File(spec.getParentFile(), "../results/" + spec.getName().replace(".txt", ".out.txt"));
        outFile.getParentFile().mkdirs();
        out = new PrintWriter(new OutputStreamWriter(new FileOutputStream(outFile), "UTF-8"), true);
        lang = currentProgram.getLanguage();
        ram = lang.getDefaultSpace();
        listing = currentProgram.getListing();
        List<Test> tests = parse(spec);
        int pass = 0, fail = 0, diff = 0;
        for (Test t : tests) {
            int[] r = runTest(t);
            pass += r[0]; fail += r[1]; diff += r[2];
        }
        String sum = String.format("SUMMARY %s: %d tests, expectations %d pass / %d fail, raw-vs-fixed differences in %d tests",
            spec.getName(), tests.size(), pass, fail, diff);
        log(sum);
        out.close();
        println("results written to " + outFile.getCanonicalPath());
    }

    void log(String s) { out.println(s); println(s); }

    // ---------------------------------------------------------------- parsing
    long num(String s) {
        s = s.trim();
        boolean neg = s.startsWith("-");
        if (neg) s = s.substring(1);
        long v;
        if (s.startsWith("0x") || s.startsWith("0X")) v = Long.parseUnsignedLong(s.substring(2), 16);
        else if (s.matches("\\d+")) v = Long.parseLong(s);
        else {
            int plus = s.indexOf('+');
            if (plus > 0) return sym(s.substring(0, plus)) + num(s.substring(plus + 1));
            v = sym(s);
        }
        return neg ? -v : v;
    }

    long sym(String name) {
        List<Symbol> syms = new ArrayList<>();
        currentProgram.getSymbolTable().getSymbols(name).forEach(syms::add);
        if (syms.isEmpty()) throw new IllegalArgumentException("unknown symbol " + name);
        if (syms.size() > 1) {
            // prefer flash / execution views over data-bus aliases
            syms.sort(Comparator.comparingLong(x -> -x.getAddress().getOffset()));
        }
        return syms.get(0).getAddress().getOffset();
    }

    String nameAt(long a) {
        Symbol s = currentProgram.getSymbolTable().getPrimarySymbol(ram.getAddress(a));
        return s == null ? String.format("0x%x", a) : s.getName();
    }

    static byte[] hex(String h) {
        h = h.replaceAll("[\\s_]", "");
        byte[] b = new byte[h.length() / 2];
        for (int i = 0; i < b.length; i++) b[i] = (byte) Integer.parseInt(h.substring(2 * i, 2 * i + 2), 16);
        return b;
    }

    static String hexs(byte[] b) {
        StringBuilder sb = new StringBuilder();
        for (byte x : b) sb.append(String.format("%02x ", x & 0xff));
        return sb.toString().trim();
    }

    List<Test> parse(File f) throws IOException {
        List<Test> tests = new ArrayList<>();
        Test global = new Test();
        Test t = null;
        List<Object[]> pending = new ArrayList<>();
        for (String raw : Files.readAllLines(f.toPath())) {
            String line = raw.replaceAll("#.*$", "").trim();
            if (line.isEmpty()) continue;
            String[] w = line.split("\\s+");
            Test tgt = t == null ? global : t;
            switch (w[0]) {
                case "test":
                    t = new Test(); t.name = w[1];
                    t.mode = global.mode; t.maxSteps = global.maxSteps; t.stackTop = global.stackTop;
                    t.crcModel = global.crcModel;
                    t.stubs.putAll(global.stubs);
                    break;
                case "end": tests.add(t); t = null; break;
                case "mode": tgt.mode = w[1]; break;
                case "maxsteps": tgt.maxSteps = num(w[1]); break;
                case "stack": tgt.stackTop = num(w[1]); break;
                case "trace": tgt.trace = true; break;
                case "crcmodel": tgt.crcModel = true; break;
                case "call": {
                    Call c = new Call(); c.name = w[1]; c.addr = num(w[1]);
                    for (int i = 2; i < w.length; i++) {
                        String[] kv = w[i].split("=", 2);
                        c.regs.put(kv[0], num(kv[1]));
                    }
                    if (!tgt.calls.isEmpty()) { c.pre.addAll(pending); pending.clear(); }
                    tgt.calls.add(c);
                    break;
                }
                case "mem":   // mem ADDR HEXBYTES...  (after a "call" line: applied before the next call)
                    (tgt.calls.isEmpty() ? tgt.mems : pending).add(new Object[] {num(w[1]), hex(String.join("", Arrays.copyOfRange(w, 2, w.length)))});
                    break;
                case "memw": { // memw ADDR v32 v32 ...
                    byte[] b = new byte[4 * (w.length - 2)];
                    for (int i = 2; i < w.length; i++) {
                        long v = num(w[i]);
                        for (int k = 0; k < 4; k++) b[4 * (i - 2) + k] = (byte) (v >> (8 * k));
                    }
                    (tgt.calls.isEmpty() ? tgt.mems : pending).add(new Object[] {num(w[1]), b});
                    break;
                }
                case "mmio": { // mmio ADDR v1[,v2,...]  (values returned by successive reads; last one repeats)
                    String[] vs = w[2].split(",");
                    long[] seq = new long[vs.length];
                    for (int i = 0; i < vs.length; i++) seq[i] = num(vs[i]);
                    tgt.mmio.put(num(w[1]), seq);
                    break;
                }
                case "stub": { // stub NAME|ADDR [ret=V] [dump=rN:LEN]...
                    Stub s = new Stub(); s.name = w[1]; s.addr = num(w[1]);
                    for (int i = 2; i < w.length; i++) {
                        String[] kv = w[i].split("=", 2);
                        if (kv[0].equals("ret")) s.ret = num(kv[1]);
                        else if (kv[0].equals("dump")) s.dumps.add(kv[1].split(":"));
                    }
                    tgt.stubs.put(s.addr, s);
                    break;
                }
                case "expect": { // expect r0=V
                    String[] kv = w[1].split("=", 2);
                    tgt.expects.add(new String[] {"reg", kv[0], kv[1]});
                    break;
                }
                case "expectmem": // expectmem ADDR HEX
                    tgt.expects.add(new String[] {"mem", w[1], String.join("", Arrays.copyOfRange(w, 2, w.length))});
                    break;
                case "dump": tgt.dumps.add(new long[] {num(w[1]), num(w[2])}); break;
                default: throw new IllegalArgumentException("bad spec line: " + raw);
            }
        }
        return tests;
    }

    // ---------------------------------------------------------------- emulator setup
    PcodeEmulator newEmulator(Run r) throws Exception {
        PcodeEmulationCallbacks<byte[]> cb = new PcodeEmulationCallbacks<byte[]>() {
            @Override
            public void beforeLoad(PcodeThread<byte[]> thread, PcodeOp op, AddressSpace space, byte[] offset, int size) {
                if (space != ram) return;
                long a = r.ar.toLong(offset, Purpose.LOAD) & 0xffffffffL;
                long[] seq = r.t.mmio.get(a);
                if (seq != null) {
                    int p = r.mmioSeqPos.getOrDefault(a, 0);
                    long v = seq[Math.min(p, seq.length - 1)];
                    r.mmioSeqPos.put(a, p + 1);
                    thread.getState().setVar(ram, a, size, true, r.ar.fromConst(v, size));
                }
            }

            @Override
            public void afterLoad(PcodeThread<byte[]> thread, PcodeOp op, AddressSpace space, byte[] offset, int size, byte[] value) {
                if (space != ram) return;
                long a = r.ar.toLong(offset, Purpose.LOAD) & 0xffffffffL;
                if (a >= MMIO_LO && a < MMIO_HI)
                    r.mmioLog.add(String.format("R %08x %-24s sz%d -> 0x%x   @pc %08x", a, nameAt(a), size,
                        r.ar.toLong(value, Purpose.INSPECT), r.curPc));
            }

            @Override
            public void afterStore(PcodeThread<byte[]> thread, PcodeOp op, AddressSpace space, byte[] offset, int size, byte[] value) {
                if (space != ram) return;
                long a = r.ar.toLong(offset, Purpose.STORE) & 0xffffffffL;
                long v = r.ar.toLong(value, Purpose.INSPECT);
                if (a >= MMIO_LO && a < MMIO_HI) {
                    r.mmioLog.add(String.format("W %08x %-24s sz%d <- 0x%x   @pc %08x", a, nameAt(a), size, v, r.curPc));
                    if (r.t.crcModel) crcModel(r, thread, a, v);
                    return;
                }
                byte[] mem = r.ar.toConcrete(value, Purpose.INSPECT); // memory order (little-endian)
                for (int i = 0; i < size; i++) {
                    long b = a + i;
                    r.newByte.put(b, mem[i] & 0xff);
                }
                if (a < RAM_SIZE) thread.getState().setVar(ram, a + RAM_IBUS, size, true, value);
            }

            @Override
            public void beforeExecuteInstruction(PcodeThread<byte[]> thread, Instruction instruction, PcodeProgram program) {
                if (r.t.trace) r.traceLog.add(String.format("      emu decoded %s: %s", instruction.getAddress(), instruction));
            }

            @Override
            public boolean handleMissingUserop(PcodeThread<byte[]> thread, PcodeOp op, PcodeFrame frame,
                    String opName, PcodeUseropLibrary<byte[]> library) {
                r.userops.add(String.format("%s @pc %08x (treated as no-op)", opName, r.curPc));
                return true;
            }
        };
        PcodeEmulator emu = new PcodeEmulator(lang, cb);
        r.ar = emu.getArithmetic();
        // Capture "before" bytes for every RAM store: snapshot whole RAM once (cheap, 192 KiB).
        Memory mem = currentProgram.getMemory();
        PcodeExecutorState<byte[]> st = emu.getSharedState();
        for (MemoryBlock b : mem.getBlocks()) {
            if (!(b.isInitialized() || b.isMapped())) continue;
            long len = b.getSize();
            long base = b.getStart().getOffset();
            byte[] buf = new byte[0x10000];
            for (long o = 0; o < len; o += buf.length) {
                int n = (int) Math.min(buf.length, len - o);
                byte[] chunk = n == buf.length ? buf : new byte[n];
                int got = mem.getBytes(b.getStart().add(o), chunk);
                if (got < n) chunk = Arrays.copyOf(chunk, got);
                st.setVar(ram, base + o, chunk.length, true, chunk);
            }
        }
        return emu;
    }

    void crcModel(Run r, PcodeThread<byte[]> th, long a, long v) {
        // JL_CRC_FIFO (0x1E3500): feed one byte into CRC-16/CCITT (poly 0x1021, MSB first);
        // JL_CRC_REG (0x1E3504): read/write the running CRC.
        if (a == 0x1E3504L) { r.crc = v & 0xffff; }
        else if (a == 0x1E3500L) {
            int c = (int) r.crc ^ ((int) (v & 0xff) << 8);
            for (int i = 0; i < 8; i++) c = (c & 0x8000) != 0 ? (c << 1) ^ 0x1021 : c << 1;
            r.crc = c & 0xffff;
        }
        else return;
        th.getState().setVar(ram, 0x1E3504L, 4, true, r.ar.fromConst(r.crc, 4));
    }

    long reg(Run r, String name) {
        Register g = lang.getRegister(name);
        return r.ar.toLong(r.th.getState().getVar(g, Reason.INSPECT), Purpose.INSPECT) & 0xffffffffL;
    }

    void setReg(Run r, String name, long v) {
        Register g = lang.getRegister(name);
        r.th.getState().setVar(g, r.ar.fromConst(v, g.getMinimumByteSize()));
    }

    byte[] readMem(Run r, long a, int n) {
        return r.th.getState().getVar(ram, a, n, true, Reason.INSPECT);
    }

    // Language default context (all fields 0). PcodeThread.overrideContextWithDefault() is a no-op here
    // because the JieLi pspec declares no context defaults.
    void resetCtx(Run r) {
        r.th.overrideContext(new RegisterValue(lang.getContextBaseRegister(), java.math.BigInteger.ZERO));
    }

    void jump(Run r, long a) {
        r.th.overrideCounter(ram.getAddress(a));
        resetCtx(r);
    }

    // ---------------------------------------------------------------- test runner
    int[] runTest(Test t) throws Exception {
        log("");
        log("=================================================================== test " + t.name);
        List<String> modes = t.mode.equals("both") ? List.of("fixed", "raw") : List.of(t.mode);
        Map<String, Run> runs = new LinkedHashMap<>();
        int pass = 0, fail = 0;
        for (String m : modes) {
            Run r = new Run(); r.t = t; r.mode = m; r.fixed = m.equals("fixed");
            cur = r;
            r.emu = newEmulator(r);
            r.th = r.emu.newThread();
            for (Object[] mm : t.mems) {
                byte[] b = (byte[]) mm[1];
                long a = (Long) mm[0];
                r.th.getState().setVar(ram, a, b.length, true, b);
                if (a < RAM_SIZE) r.th.getState().setVar(ram, a + RAM_IBUS, b.length, true, b);
            }
            for (Map.Entry<Long, long[]> e : t.mmio.entrySet())
                r.th.getState().setVar(ram, e.getKey(), 4, true, r.ar.fromConst(e.getValue()[0], 4));
            log("--- mode " + m);
            for (Call c : t.calls) runCall(r, c);
            report(r);
            int[] pf = check(r, m.equals(modes.get(0)));
            pass += pf[0]; fail += pf[1];
            runs.put(m, r);
        }
        int diff = 0;
        if (runs.size() == 2) {
            Run a = runs.get("fixed"), b = runs.get("raw");
            List<String> d = new ArrayList<>();
            for (String k : a.results.keySet())
                if (!Objects.equals(a.results.get(k), b.results.get(k)))
                    d.add(String.format("%s fixed=0x%x raw=%s", k, a.results.get(k),
                        b.results.get(k) == null ? "-" : String.format("0x%x", b.results.get(k))));
            Set<Long> addrs = new TreeSet<>(a.newByte.keySet()); addrs.addAll(b.newByte.keySet());
            int memDiffs = 0; StringBuilder md = new StringBuilder();
            for (long x : addrs) {
                if (isStack(t, x)) continue;
                if (!Objects.equals(a.newByte.get(x), b.newByte.get(x))) {
                    if (memDiffs++ < 16) md.append(String.format(" %x:%s/%s", x, fmtB(a.newByte.get(x)), fmtB(b.newByte.get(x))));
                }
            }
            if (memDiffs > 0) d.add("RAM bytes differ at " + memDiffs + " addresses (addr:fixed/raw)" + md);
            if (!Objects.equals(a.stubLog, b.stubLog)) d.add("stub-call logs differ");
            if (!Objects.equals(stripPc(a.mmioLog), stripPc(b.mmioLog))) d.add("MMIO logs differ");
            if (d.isEmpty()) log("RAW vs FIXED: identical results");
            else { diff = 1; log("RAW vs FIXED: DIFFERENT"); for (String s : d) log("   " + s); }
        }
        return new int[] {pass, fail, diff};
    }

    static List<String> stripPc(List<String> l) {
        List<String> o = new ArrayList<>();
        for (String s : l) o.add(s.replaceAll("@pc.*", ""));
        return o;
    }

    static String fmtB(Integer b) { return b == null ? "--" : String.format("%02x", b); }

    boolean isStack(Test t, long a) { return a >= t.stackTop - 0x2000 && a < t.stackTop; }

    void runCall(Run r, Call c) {
        resetCtx(r);
        for (Object[] mm : c.pre) {
            byte[] b = (byte[]) mm[1]; long a = (Long) mm[0];
            r.th.getState().setVar(ram, a, b.length, true, b);
            if (a < RAM_SIZE) r.th.getState().setVar(ram, a + RAM_IBUS, b.length, true, b);
        }
        for (Map.Entry<String, Long> e : c.regs.entrySet()) setReg(r, e.getKey(), e.getValue());
        setReg(r, "sp", r.t.stackTop);
        setReg(r, "rets", SENTINEL);
        jump(r, c.addr);
        r.ifs = null; r.loops.clear();
        StringBuilder args = new StringBuilder();
        for (Map.Entry<String, Long> e : c.regs.entrySet()) args.append(String.format("%s=0x%x ", e.getKey(), e.getValue()));
        long start = r.steps;
        String stop = "max steps reached";
        boolean first = true;
        while (r.steps - start < r.t.maxSteps) {
            long pc = r.th.getCounter().getOffset();
            r.curPc = pc;
            if (pc == SENTINEL) { stop = "returned"; break; }
            Stub s = r.t.stubs.get(pc);
            if (s != null && !first) { doStub(r, s); continue; }
            first = false;
            try {
                if (r.fixed) stepFixed(r, pc);
                else {
                    if (r.t.trace) r.traceLog.add(String.format("%08x  %-44s %s", pc, text(pc), regLine(r)));
                    r.th.stepInstruction();
                }
            }
            catch (Exception ex) {
                stop = "ERROR at " + String.format("%08x", pc) + ": " + ex;
                break;
            }
            r.steps++;
        }
        r.stop = stop;
        long r0 = reg(r, "r0"), r1 = reg(r, "r1");
        log(String.format("call %s(%s) -> %s after %d instructions: r0=0x%x r1=0x%x",
            c.name, args.toString().trim(), stop, r.steps - start, r0, r1));
        r.results.put(c.name + ".r0", r0);
        r.results.put(c.name + ".ok", stop.equals("returned") ? 1L : 0L);
    }

    String regLine(Run r) {
        StringBuilder sb = new StringBuilder("|");
        for (int i = 0; i < 8; i++) sb.append(String.format(" r%d=%x", i, reg(r, "r" + i)));
        sb.append(String.format(" sp=%x", reg(r, "sp")));
        return sb.toString();
    }

    String text(long pc) {
        Instruction li = listing.getInstructionAt(ram.getAddress(pc));
        return li == null ? "(not in listing)" : li.toString();
    }

    // ---- fixed-mode decoding: always with the language's default context, from emulator memory
    PseudoDisassembler pdis;
    RegisterValue defCtx;
    Map<Long, PseudoInstruction> pcache = new HashMap<>();

    PseudoInstruction decode(Run r, long pc) throws Exception {
        PseudoInstruction pi = pcache.get(pc);
        if (pi != null) return pi;
        if (pdis == null) {
            pdis = new PseudoDisassembler(currentProgram);
            defCtx = currentProgram.getProgramContext().getDefaultDisassemblyContext();
        }
        byte[] b = readMem(r, pc, 16);
        Address a = ram.getAddress(pc);
        PseudoDisassemblerContext ctx = new PseudoDisassemblerContext(currentProgram.getProgramContext());
        ctx.flowStart(a);
        ctx.setRegisterValue(new RegisterValue(lang.getContextBaseRegister(), java.math.BigInteger.ZERO));
        pi = pdis.disassemble(a, b, ctx);
        if (pc < RAM_IBUS || pc >= RAM_IBUS + RAM_SIZE) pcache.put(pc, pi); // RAM code may change; don't cache
        return pi;
    }

    static int w1(Instruction i) throws Exception { byte[] b = i.getBytes(); return (b[0] & 0xff) | (b[1] & 0xff) << 8; }

    static boolean isParallel(int w1) {
        int prefix = w1 >>> 13;
        return prefix == 6 || (prefix == 7 && ((w1 >>> 11) & 3) == 2);
    }

    static class IfState { int thenLeft, elseLeft; boolean cres; long hdr; }

    void stepFixed(Run r, long pc) throws Exception {
        PseudoInstruction x = decode(r, pc);
        int w = w1(x);
        boolean par = isParallel(w);
        PseudoInstruction y = par ? decode(r, pc + x.getLength()) : null;
        long slotEnd = pc + x.getLength() + (y == null ? 0 : y.getLength());
        if (r.t.trace) r.traceLog.add(String.format("%08x  %-44s %s%s", pc, x + (y == null ? "" : "  ||  " + y), regLine(r),
            r.ifs == null ? "" : String.format("   [if-slot: then %d else %d cres %b]", r.ifs.thenLeft, r.ifs.elseLeft, r.ifs.cres)));
        // fix 3: if/else blocks, counted in issue slots (a parallel pair is one slot)
        boolean inIf = false;
        if (r.ifs != null) {
            boolean exec;
            if (r.ifs.thenLeft > 0) { exec = r.ifs.cres; r.ifs.thenLeft--; }
            else { exec = !r.ifs.cres; r.ifs.elseLeft--; }
            if (r.ifs.thenLeft == 0 && r.ifs.elseLeft <= 0) r.ifs = null;
            if (!exec) { jump(r, slotEnd); return; }
            inIf = true;
        }
        if (x.getMnemonicString().equals("rep")) { doRep(r, x); return; }
        if (par) doParallel(r, x, y, slotEnd);
        else {
            resetCtx(r);
            r.th.stepInstruction();
        }
        long npc = r.th.getCounter().getOffset();
        if (npc != slotEnd) {
            if (r.ifs != null) { r.fixLog.add(String.format("if@%08x: branch taken inside block at %08x", r.ifs.hdr, pc)); r.ifs = null; }
        }
        String t = x.toString().trim();
        if ((t.startsWith("if") || t.startsWith("ifs")) && t.endsWith("{")) {
            byte[] b = x.getBytes();
            int w2 = (b[2] & 0xff) | (b[3] & 0xff) << 8;
            IfState s = new IfState();
            s.thenLeft = ((w2 >>> 14) & 3) + 1; s.elseLeft = (w2 >>> 12) & 3; s.cres = reg(r, "cres") == 1; s.hdr = pc;
            r.ifs = s;
            jump(r, npc);  // drop the SLEIGH if-context; slots are run with the default context
            if (inIf) r.fixLog.add(String.format("if@%08x: nested if-block header", pc));
        }
        else resetCtx(r);
        // fix 1: rep loop bookkeeping
        long[] lp = r.loops.peek();
        if (lp != null && npc == lp[1] && pc >= lp[0] && pc < lp[1]) {
            lp[2]--;
            if (lp[3] >= 0) setReg(r, "r" + lp[3], reg(r, "r" + lp[3]) - 1);
            if (lp[2] > 0) jump(r, lp[0]);
            else r.loops.pop();
        }
        else if (lp != null && (npc < lp[0] || npc > lp[1])) {
            r.fixLog.add(String.format("rep@%08x: left the block early to %08x", lp[4], npc));
            r.loops.pop();
        }
    }

    void doStub(Run r, Stub s) {
        StringBuilder sb = new StringBuilder(String.format("%s(r0=0x%x, r1=0x%x, r2=0x%x, r3=0x%x) -> 0x%x  [from %08x]",
            nameAt(s.addr), reg(r, "r0"), reg(r, "r1"), reg(r, "r2"), reg(r, "r3"), s.ret, reg(r, "rets")));
        for (String[] d : s.dumps) {
            long p = reg(r, d[0]); int n = (int) num(d[1]);
            sb.append(String.format("\n        *%s(0x%x)[%d] = %s", d[0], p, n, hexs(readMem(r, p, n))));
        }
        r.stubLog.add(sb.toString());
        setReg(r, "r0", s.ret);
        jump(r, reg(r, "rets"));
        r.steps++;
    }

    // fix 1: rep blocks. "rep N, rX" repeats the next N bytes rX times (rX counts down to 0; 0 skips);
    // "rep #N, #K" repeats them K times. Ghidra cannot emulate the register form at all ("Could not find
    // cached delayslot parser context"), and the immediate form relies on a context commit at the block end
    // that the emulator drops, so it would run once.
    void doRep(Run r, Instruction li) throws Exception {
        long a = li.getAddress().getOffset();
        int w = w1(li);
        long nbytes = (((w >>> 4) & 0xF) << 1) + 2;
        long start = a + li.getLength(), end = start + nbytes;
        long count; int regIdx = -1;
        if ((w >>> 13) == 0) { regIdx = w & 0xF; count = reg(r, "r" + regIdx); }
        else count = ((w >>> 8) & 0x1F) + 1;
        r.fixLog.add(String.format("rep@%08x: %s, %d bytes", a, regIdx >= 0 ? "count r" + regIdx : "immediate count", nbytes)
            + (count == 0 ? " (count 0: block skipped)" : ""));
        if (count == 0) { jump(r, end); return; }
        r.loops.push(new long[] {start, end, count, regIdx, a});
        jump(r, start);
    }

    // fix 2: true-parallel pairs. X (prefix 6, or 32-bit with bit 12 = 1, bit 11 = 0; objdump marks it '#')
    // and Y (the next instruction) both read the register values from before the pair. The SLEIGH runs Y
    // first and then X (delayslot), so X would see Y's results. Here: run Y alone, then X alone (its
    // non-parallel encoding, from a scratch address) on the original registers, and merge.
    static final long SCRATCH_CODE = 0x2F000L;

    void doParallel(Run r, Instruction x, Instruction y, long slotEnd) throws Exception {
        long pc = x.getAddress().getOffset();
        byte[] xb = x.getBytes();
        int w = (xb[0] & 0xff) | (xb[1] & 0xff) << 8;
        int wPlain = (w >>> 13) == 6 ? (w & 0x1FFF) : (w & ~0x1000);
        byte[] xp = xb.clone(); xp[0] = (byte) wPlain; xp[1] = (byte) (wPlain >>> 8);
        String[] regs = gprs();
        long[] s0 = snap(r, regs);
        // Y alone, at its own address
        jump(r, y.getAddress().getOffset());
        r.th.stepInstruction();
        long yNext = r.th.getCounter().getOffset();
        long[] sy = snap(r, regs);
        restore(r, regs, s0);
        // X alone, non-parallel encoding, at a scratch address
        r.th.getState().setVar(ram, SCRATCH_CODE, xp.length, true, xp);
        jump(r, SCRATCH_CODE);
        r.th.stepInstruction();
        long xNext = r.th.getCounter().getOffset();
        long[] sx = snap(r, regs);
        long[] fin = new long[regs.length];
        List<String> notes = new ArrayList<>();
        // what the SLEIGH order (Y, then X seeing Y's results) changes: X inputs overwritten by Y
        for (int i = 0; i < regs.length; i++) {
            boolean yw = sy[i] != s0[i], xw = sx[i] != s0[i];
            fin[i] = xw ? sx[i] : sy[i];
            if (yw && xw && sx[i] != sy[i]) notes.add("both write " + regs[i]);
        }
        Set<String> xin = regsRead(x);
        for (int i = 0; i < regs.length; i++)
            if (sy[i] != s0[i] && xin.contains(regs[i]))
                notes.add(String.format("X reads %s, which Y changes 0x%x->0x%x (SLEIGH order gives X the new value)", regs[i], s0[i], sy[i]));
        restore(r, regs, fin);
        if (xNext != SCRATCH_CODE + xp.length) notes.add("X branched (unsupported)");
        if (!notes.isEmpty())
            r.fixLog.add(String.format("parallel@%08x [%s || %s]: %s", pc, x, y, String.join("; ", notes)));
        jump(r, yNext == y.getAddress().getOffset() + y.getLength() ? slotEnd : yNext);
    }

    Set<String> regsRead(Instruction x) {
        Set<String> s = new HashSet<>();
        for (int i = 0; i < x.getNumOperands(); i++)
            for (Object o : x.getOpObjects(i)) if (o instanceof Register) s.add(((Register) o).getName());
        // the destination register is also an operand; keep it only if the instruction reads it
        // (e.g. "insert r6,r4,..", "add r1,#-1"); a plain move/load destination is not a read.
        String m = x.getMnemonicString();
        if (x.getNumOperands() > 0 && (m.equals("mov") || m.startsWith("l") || m.startsWith("_l") || m.equals("uxtb")
            || m.equals("uxth") || m.equals("sxtb") || m.equals("sxth") || m.equals("uextra") || m.equals("sextra"))) {
            Object[] d = x.getOpObjects(0);
            if (d.length == 1 && d[0] instanceof Register) {
                String dn = ((Register) d[0]).getName();
                boolean usedElsewhere = false;
                for (int i = 1; i < x.getNumOperands(); i++)
                    for (Object o : x.getOpObjects(i)) if (o instanceof Register && ((Register) o).getName().equals(dn)) usedElsewhere = true;
                if (!usedElsewhere) s.remove(dn);
            }
        }
        return s;
    }
    String[] gprsCache;
    String[] gprs() {
        if (gprsCache == null) {
            List<String> l = new ArrayList<>();
            for (int i = 0; i < 16; i++) l.add("r" + i);
            l.addAll(List.of("sp", "rets", "reti", "rete", "retx", "psr", "icfg", "usp", "ssp", "cres", "mult_addr", "rep_count"));
            gprsCache = l.toArray(new String[0]);
        }
        return gprsCache;
    }

    long[] snap(Run r, String[] regs) {
        long[] v = new long[regs.length];
        for (int i = 0; i < regs.length; i++) v[i] = reg(r, regs[i]);
        return v;
    }

    void restore(Run r, String[] regs, long[] v) {
        for (int i = 0; i < regs.length; i++) setReg(r, regs[i], v[i]);
    }

    // ---------------------------------------------------------------- reporting
    void report(Run r) {
        if (!r.stubLog.isEmpty()) { log("stubbed calls (" + r.stubLog.size() + "):"); for (String s : r.stubLog) log("    " + s); }
        if (!r.mmioLog.isEmpty()) {
            log("MMIO accesses (" + r.mmioLog.size() + "):");
            int n = 0;
            for (String s : r.mmioLog) { if (n++ < 60) log("    " + s); }
            if (n > 60) log("    ... " + (n - 60) + " more");
        }
        // RAM writes, coalesced, without the bench stack
        List<String> w = new ArrayList<>();
        long runStart = -1, prev = -2; StringBuilder bytes = new StringBuilder();
        int stackBytes = 0;
        for (Map.Entry<Long, Integer> e : r.newByte.entrySet()) {
            long a = e.getKey();
            if (isStack(r.t, a) || a >= RAM_IBUS) { if (isStack(r.t, a)) stackBytes++; continue; }
            if (a != prev + 1) {
                if (runStart >= 0) w.add(String.format("%08x %-26s = %s", runStart, nameAt(runStart), bytes));
                runStart = a; bytes = new StringBuilder();
            }
            bytes.append(String.format("%02x ", e.getValue()));
            prev = a;
        }
        if (runStart >= 0) w.add(String.format("%08x %-26s = %s", runStart, nameAt(runStart), bytes));
        log("RAM writes outside the stack (" + w.size() + " ranges; final values)" + (w.isEmpty() ? "" : ":"));
        for (String s : w) log("    " + s.trim());
        log("stack bytes written: " + stackBytes);
        if (!r.userops.isEmpty()) {
            Map<String, Integer> cnt = new TreeMap<>();
            for (String u : r.userops) cnt.merge(u.replaceAll(" @pc.*", ""), 1, Integer::sum);
            log("userops treated as no-op: " + cnt);
        }
        if (!r.fixLog.isEmpty()) {
            log("semantic corrections applied (fixed mode):");
            LinkedHashMap<String, Integer> cnt = new LinkedHashMap<>();
            for (String s : r.fixLog) cnt.merge(s, 1, Integer::sum);
            for (Map.Entry<String, Integer> e : cnt.entrySet())
                log("    " + e.getKey() + (e.getValue() > 1 ? "   (x" + e.getValue() + ")" : ""));
        }
        for (long[] d : r.t.dumps) log(String.format("dump %08x [%d]: %s", d[0], d[1], hexs(readMem(r, d[0], (int) d[1]))));
        if (r.t.trace) { log("trace:"); for (String s : r.traceLog) log("    " + s); }
    }

    int[] check(Run r, boolean primary) {
        int pass = 0, fail = 0;
        for (Map.Entry<String, Long> e : r.results.entrySet())
            if (e.getKey().endsWith(".ok") && e.getValue() == 0) {
                log((primary ? "" : "[" + r.mode + "] ") + "expect " + e.getKey().replace(".ok", "") + " returns : FAIL");
                if (primary) fail++;
            }
        for (String[] e : r.t.expects) {
            boolean ok; String got;
            if (e[0].equals("reg")) {
                long v = reg(r, e[1]), want = num(e[2]) & 0xffffffffL;
                ok = v == want; got = String.format("0x%x", v);
            }
            else {
                long a = num(e[1]); byte[] want = hex(e[2]);
                byte[] g = readMem(r, a, want.length);
                ok = Arrays.equals(g, want); got = hexs(g);
            }
            String line = String.format("expect %s %s = %s : %s (got %s)", e[0], e[1], e[2], ok ? "PASS" : "FAIL", got);
            log((primary ? "" : "[" + r.mode + "] ") + line);
            if (primary) { if (ok) pass++; else fail++; }
        }
        return new int[] {pass, fail};
    }
}
