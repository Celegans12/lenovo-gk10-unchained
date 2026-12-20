// Static scan for the three SLEIGH emulation/decompile gaps the GK10 test bench corrects (see GK10Emu.java):
//  A. parallel pairs ("X #" + Y): the SLEIGH runs Y before X; lists pairs where X reads a register Y writes
//     (true-parallel hardware gives X the old value), where both write the same register, and where Y is
//     a branch/call (X would be skipped).
//  B. if/else blocks whose slots contain a parallel pair: the hardware counts a pair as one slot (shown by
//     the mask-ROM memset at 0x2110126), the SLEIGH counts two, so the block ends one instruction early.
//  C. register-count rep blocks (rep N, rX): Ghidra's emulator cannot run them; the p-code runs the body once.
// Runs read-only: -postScript GK10EmuScan.java <out.txt>
// @category GK10
import ghidra.app.script.GhidraScript;
import ghidra.app.util.PseudoDisassembler;
import ghidra.app.util.PseudoDisassemblerContext;
import ghidra.app.util.PseudoInstruction;
import ghidra.program.model.address.Address;
import ghidra.program.model.lang.Register;
import ghidra.program.model.lang.RegisterValue;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.Instruction;
import ghidra.program.model.pcode.PcodeOp;
import ghidra.program.model.pcode.Varnode;

import java.io.*;
import java.math.BigInteger;
import java.util.*;

public class GK10EmuScan extends GhidraScript {
    PseudoDisassembler pd;
    PrintWriter out;

    PseudoInstruction dec(Address a, byte[] override) throws Exception {
        byte[] b = new byte[16];
        currentProgram.getMemory().getBytes(a, b);
        if (override != null) System.arraycopy(override, 0, b, 0, override.length);
        PseudoDisassemblerContext ctx = new PseudoDisassemblerContext(currentProgram.getProgramContext());
        ctx.flowStart(a);
        ctx.setRegisterValue(new RegisterValue(currentProgram.getLanguage().getContextBaseRegister(), BigInteger.ZERO));
        return pd.disassemble(a, b, ctx);
    }

    static boolean isPar(int w1) { int p = w1 >>> 13; return p == 6 || (p == 7 && ((w1 >>> 11) & 3) == 2); }

    String regName(Varnode v) {
        Register r = currentProgram.getLanguage().getRegister(v.getAddress(), v.getSize());
        if (r == null) r = currentProgram.getLanguage().getRegister(v.getAddress(), 4);
        return r == null ? null : r.getName();
    }

    static final Set<String> TRACK = new HashSet<>(Arrays.asList("r0", "r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8",
        "r9", "r10", "r11", "r12", "r13", "r14", "r15", "sp", "rets"));

    void regs(PcodeOp[] ops, Set<String> rd, Set<String> wr) {
        for (PcodeOp op : ops) {
            for (Varnode in : op.getInputs())
                if (in.isRegister()) { String n = regName(in); if (n != null && TRACK.contains(n) && !wr.contains(n)) rd.add(n); }
            Varnode o = op.getOutput();
            if (o != null && o.isRegister()) { String n = regName(o); if (n != null && TRACK.contains(n)) wr.add(n); }
        }
    }

    String fn(Address a) {
        Function f = getFunctionContaining(a);
        return f == null ? "?" : f.getName();
    }

    @Override
    public void run() throws Exception {
        pd = new PseudoDisassembler(currentProgram);
        out = new PrintWriter(new FileWriter(getScriptArgs()[0]));
        int pairs = 0, hazard = 0, waw = 0, yflow = 0, ifs = 0, ifPar = 0, repReg = 0, repImm = 0;
        List<String> la = new ArrayList<>(), lb = new ArrayList<>(), lc = new ArrayList<>();
        Set<Address> seenIf = new HashSet<>();
        for (Instruction ins : currentProgram.getListing().getInstructions(true)) {
            Address a = ins.getAddress();
            byte[] b = ins.getBytes();
            int w1 = (b[0] & 0xff) | (b[1] & 0xff) << 8;
            String txt = ins.toString();
            if (txt.contains("rep ")) {
                if ((w1 >>> 13) == 0) { repReg++; lc.add(String.format("%08x  %-28s %s", a.getOffset(), txt, fn(a))); }
                else repImm++;
            }
            PseudoInstruction x;
            try { x = dec(a, null); } catch (Exception e) { continue; }
            if (isPar(w1)) {
                pairs++;
                try {
                    int pw = (w1 >>> 13) == 6 ? (w1 & 0x1FFF) : (w1 & ~0x1000);
                    PseudoInstruction xp = dec(a, new byte[] {(byte) pw, (byte) (pw >>> 8)});
                    PseudoInstruction y = dec(a.add(x.getLength()), null);
                    if (y == null) { la.add(String.format("%08x  Y does not decode (data after X?)  [%s]", a.getOffset(), fn(a))); continue; }
                    Set<String> xr = new TreeSet<>(), xw = new TreeSet<>(), yr = new TreeSet<>(), yw = new TreeSet<>();
                    regs(xp.getPcode(), xr, xw);
                    regs(y.getPcode(), yr, yw);
                    Set<String> h = new TreeSet<>(xr); h.retainAll(yw);
                    Set<String> ww = new TreeSet<>(xw); ww.retainAll(yw);
                    boolean flow = !y.getFlowType().isFallthrough() || y.getFlowType().isCall();
                    if (!h.isEmpty() || !ww.isEmpty() || flow) {
                        if (!h.isEmpty()) hazard++;
                        if (!ww.isEmpty()) waw++;
                        if (flow) yflow++;
                        la.add(String.format("%08x  %-30s || %-30s %s%s%s  [%s]", a.getOffset(), xp, y,
                            h.isEmpty() ? "" : "X reads " + h + " written by Y; ",
                            ww.isEmpty() ? "" : "both write " + ww + "; ", flow ? "Y is " + y.getFlowType() : "", fn(a)));
                    }
                }
                catch (Exception e) { la.add(String.format("%08x  decode error %s", a.getOffset(), e)); }
            }
            String xt = x.toString().trim();
            if ((xt.startsWith("if") || xt.startsWith("ifs")) && xt.endsWith("{") && seenIf.add(a)) {
                ifs++;
                int w2 = (b[2] & 0xff) | (b[3] & 0xff) << 8;
                int slots = ((w2 >>> 14) & 3) + 1 + ((w2 >>> 12) & 3);
                Address p = a.add(x.getLength());
                boolean hasPar = false; long endHw = 0, endGh = 0; int insCount = 0;
                List<String> body = new ArrayList<>();
                try {
                    for (int s = 0; s < slots; s++) {
                        PseudoInstruction si = dec(p, null);
                        byte[] sb = si.getBytes();
                        int sw = (sb[0] & 0xff) | (sb[1] & 0xff) << 8;
                        body.add(si.toString());
                        p = p.add(si.getLength()); insCount++;
                        if (isPar(sw)) {
                            hasPar = true;
                            PseudoInstruction yi = dec(p, null);
                            body.add("|| " + yi);
                            p = p.add(yi.getLength()); insCount++;
                        }
                    }
                    endHw = p.getOffset();
                }
                catch (Exception e) { continue; }
                if (hasPar) {
                    ifPar++;
                    lb.add(String.format("%08x  %-34s slots=%d, block ends at %08x (SLEIGH: after %d instructions)  { %s }  [%s]",
                        a.getOffset(), xt, slots, endHw, slots, String.join("; ", body), fn(a)));
                }
            }
        }
        out.printf("GK10 SLEIGH semantic scan of %s (listing instructions)%n%n", currentProgram.getName());
        out.printf("A. parallel pairs: %d; X reads a register Y writes: %d; both write a register: %d; Y changes control flow: %d%n",
            pairs, hazard, waw, yflow);
        for (String s : la) out.println("   " + s);
        out.printf("%nB. if/else blocks: %d; containing a parallel pair (SLEIGH block too short): %d%n", ifs, ifPar);
        for (String s : lb) out.println("   " + s);
        out.printf("%nC. rep blocks: register count %d (not emulatable, p-code body once), immediate count %d%n", repReg, repImm);
        for (String s : lc) out.println("   " + s);
        out.close();
        println(String.format("SCAN pairs=%d hazards=%d waw=%d yflow=%d ifs=%d ifPar=%d repReg=%d repImm=%d",
            pairs, hazard, waw, yflow, ifs, ifPar, repReg, repImm));
    }
}
