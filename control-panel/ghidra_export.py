#!/usr/bin/env python3
"""ghidra_export.py -- write Ghidra scripts that apply this project's names,
comments and memory map to the card firmware and the 68k host code.

Usage:  python3 -s -E control-panel/ghidra_export.py OUTDIR

Reads the repo's own listings and tables and writes one self-contained
Ghidra script (Java, GhidraScript) per program to OUTDIR:

  GC_Antelope_S7.java  Antelope, System 7   firmware/ACEF_100_Antelope/firmware_image.bin
  GC_Antelope_S6.java  Antelope, System 6   firmware/sw11/ACEF_100_Antelope/firmware_image.bin
  GC_Runtime_S7.java   kernel, System 7     firmware/ACEF_1_Runtime/Hand.bin (+ the other .bin files)
  GC_Runtime_S6.java   kernel, System 6     firmware/sw11/ACEF_1_Runtime/Hand.bin (+ ...)
  GC_gc24_S7.java      gc24.s               'gc24' -4048 of 824GC.rsrc
  GC_gc24_S6.java      gc24_sw11.s          'gc24' -4048 of the System 6 package
  GC_DRVR.java, GC_cdev.java, GC_INIT_main.java, GC_INIT_DSInit.java
                       DRVR.s, cdev.s, INIT_main.s, INIT_DSInit.s (824GC.rsrc)

Each script is run on a fresh Raw Binary import of its file (base 0, no
auto-analysis needed first).  It checks some bytes of the import against
the listing, lays out the memory blocks at the run addresses, applies the
labels, functions and comments, and prints what it did.  The header of each
generated script says which file to import and with which language.

Sources: firmware/disasm/*.asm (and firmware/sw11/disasm/), the section
maps firmware_image.map.txt, ../HARDWARE.html (register and shared-area
tables), and the 68k listings in this directory.  Antelope's run layout is
the one of HOST_CARD_PROTOCOL.md section 10.9 (a stock card; the scripts
take another top of RAM as an argument).
"""
import html, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SECKEY = {'Code': 'C', '.text': 'T', '.lit': 'I', '.data': 'D', 'Apple': 'P',
          '.data1': 'E', '.bss': 'B'}
# .bss sizes (not in the repo's files; HOST_CARD_PROTOCOL.md 10.9 and 9)
BSS = {'S7': 0xA64, 'S6': 0xAD8}

# The card's address map (HARDWARE.html, "Address map"): name, start, end, perms
CARD_REGIONS = [
    ('SRAM', 0x02000000, 0x0200FFFF, 'rwx'),
    ('SRAM_data', 0x40000000, 0x4000FFFF, 'rw'),
    ('MFB', 0x44000000, 0x440000FF, 'rwv'),
    ('Stopwatch', 0x44400000, 0x444001FF, 'rwv'),
    ('ConfigChain', 0x44800000, 0x44800003, 'rwv'),
    ('TimingData', 0x44C00000, 0x44C00003, 'rwv'),
    ('BusStatus', 0x46000000, 0x46000003, 'rwv'),
    ('DP8531', 0x46800000, 0x46800003, 'rwv'),
    ('RAMDAC', 0x46C00000, 0x46C0000F, 'rwv'),
    ('VRAM', 0x4C000000, 0x4C1FFFFF, 'rwx'),
    ('BlockWriteColour', 0x4CC00000, 0x4CC00007, 'rwv'),
]


class Prog:
    """What one generated script applies.  Addresses are (section key, offset);
    key 'A' is absolute."""

    def __init__(self, cls, title, doc):
        self.cls, self.title, self.doc = cls, title, doc
        self.recs = []
        self.counts = {}
        self.java_bases = '        base.put("A", 0L);\n'
        self.java_fields = ''
        self.code_proc = '68000'

    def add(self, kind, *fields):
        f = [str(x) for x in fields]
        for x in f:
            assert '\t' not in x and '\n' not in x, (kind, x)
        self.recs.append(kind + '\t' + '\t'.join(f))
        self.counts[kind] = self.counts.get(kind, 0) + 1


def A(sec, off):
    return '%s:%s%x' % (sec, '-' if off < 0 else '', abs(off))


def clean(s):
    return s.replace('\t', '    ').replace('\r', '').rstrip()


def text(lines):
    """Comment lines -> one comment text (newlines encoded as \\r)."""
    while lines and not lines[0].strip():
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return '\r'.join(clean(l) for l in lines)


def ident(s):
    s = re.sub(r'[^A-Za-z0-9_.]', '_', s)
    return s if re.match(r'[A-Za-z_.]', s) else '_' + s


def camel(s):
    w = re.findall(r'[A-Za-z0-9]+', s)
    return ''.join(x[:1].upper() + x[1:].lower() if x.isupper() or x.islower() else
                   x[:1].upper() + x[1:] for x in w)


def comment_text(c):
    """Strip a '*' comment line's marker; drop pure ruler lines."""
    c = c[1:]
    if c.startswith(' '):
        c = c[1:]
    if re.fullmatch(r'\s*[=\-]{10,}\s*', c):
        return None
    return c


# --------------------------------------------------------------- 29K listings

AM_LINE = re.compile(r'^\s+([0-9a-f]{4,8}):\s+([0-9a-f]{8})\s+(\S+)\s*(.*)$')
RELOC = re.compile(r'^(lo|hi) of (Code|\.text|\.lit|\.data1|\.data|Apple|\.bss)[ +]\$([0-9a-f]+)')
DROP29 = re.compile(r'^(\[delay slot\]|-> (L_[0-9a-f]+|\$[0-9a-f]+))$')


def am_ann(rest):
    """'mn ops   ; a   ; b' -> list of annotations."""
    parts = re.split(r'\s+;\s+', ' ' + rest) if ';' in rest else []
    return [p.strip() for p in parts[1:] if p.strip()]


def parse_am_listing(P, path, sec, banner_funcs=False):
    """An am29k listing (text.asm, Code.asm, Hand.asm, Boot.asm): labels,
    functions, comments and relocations.  Returns (offset, word) of the code
    lines without relocations, for the byte check."""
    st = dict(block=[], banner=False, first=True, files=[])
    plate, code = [], []

    def flush(off):
        b = st['block']
        if b:
            t = text(b)
            if st['banner'] or st['first']:
                plate.append(t)
                if st['banner'] and banner_funcs and not st['first']:
                    nm = hand_name(next((x.strip() for x in b if x.strip()), ''))
                    if nm:
                        P.add('F', A(sec, off), nm)
            else:
                P.add('B', A(sec, off), t)
        st['block'], st['banner'] = [], False
        for lab, note in st['files']:        # file_NN: NN is the file number
            plate.append(note.replace(': .text starts here', ''))
            P.add('L', A(sec, off), lab)
        st['files'] = []

    for raw in open(path, encoding='utf-8'):
        ln = raw.rstrip('\n')
        if ln.startswith('*'):
            if re.fullmatch(r'\*\s*(=+|-{10,})\s*', ln):
                st['banner'] = True
            t = comment_text(ln)
            if t is not None:
                st['block'].append(t)
            continue
        m = re.match(r'^((sub|L|file)_([0-9a-f]+)):\s*(?:;\s*(.*))?$', ln)
        if m:
            lab, off, note = m.group(1), int(m.group(3), 16), (m.group(4) or '').strip()
            if lab.startswith('file_'):
                st['files'].append((lab, note))
                continue
            flush(off)
            if lab.startswith('sub_'):
                name = lab
                if note:
                    head = note.split(' = ')[0].split()[0]
                    name = ident(head)
                    if note != head:
                        plate.append(note)
                P.add('F', A(sec, off), name)
                plate.insert(0, '%s  (%s in the listing)' % (name, lab) if name != lab else lab)
            else:
                P.add('L', A(sec, off), lab)
            continue
        m = AM_LINE.match(ln)
        if not m:
            continue
        off, word, rest = int(m.group(1), 16), m.group(2), m.group(4)
        flush(off)
        st['first'] = False
        if plate:
            P.add('P', A(sec, off), '\r\r'.join(x for x in plate if x))
            del plate[:]
        anns = am_ann(rest)
        keep = []
        for a in anns:
            r = RELOC.match(a)
            if r:
                P.add('H' if r.group(1) == 'hi' else 'O', A(sec, off),
                      A(SECKEY[r.group(2)], int(r.group(3), 16)))
            if not DROP29.match(a):
                keep.append(a)
        if keep:
            P.add('E', A(sec, off), clean('; '.join(keep)))
        if not anns and 'trap' not in rest:
            code.append((off, word))
    return code


def hand_name(head):
    """A kernel banner's first line -> a function name, e.g.
    'VECTOR 1 -- UNALIGNED ACCESS: ...' -> Vector1_UnalignedAccess.
    Only the leading upper-case words count; None if there are none."""
    h = re.split(r'\(|[:;.]\s', head + ' ')[0]
    h = re.sub(r'^\$[0-9A-F]{7}(\s*/\s*\$[0-9A-F]{7})?\s*(--)?\s*', '', h).strip()

    def caps(t):
        w = []
        for x in re.findall(r'[A-Za-z0-9]+', t):
            if not (x.isupper() and len(x) > 1):
                break
            w.append(x)
        return camel(' '.join(w))
    m = re.match(r'VECTORS?\s+([0-9 ,.and]+?)\s*(--\s*(.*))?$', h)
    if m:
        nums = '_'.join(re.findall(r'\d+', m.group(1)))
        rest = caps((m.group(3) or '').split(', ')[0])
        return 'Vector%s%s' % ('s_' + nums if '_' in nums else nums, '_' + rest if rest else '')
    return caps(h.split(', ')[0]) or None


def parse_data_listing(P, path, sec):
    """lit.asm / data.asm: word dumps with relocation targets."""
    pend = []
    for ln in open(path, encoding='utf-8'):
        ln = ln.rstrip('\n')
        if ln.startswith('; ----'):
            pend.append(ln[2:].strip(' -'))
            continue
        m = re.match(r'^obj_([0-9a-f]+):', ln)
        if m:
            P.add('L', A(sec, int(m.group(1), 16)),
                  '%s_obj_%s' % ({'I': 'lit', 'D': 'data'}[sec], m.group(1)))
            continue
        m = re.match(r'^\s+([0-9a-f]{4,5}):\s+([0-9a-f]{8})\s+\|.{4}\|(?:\s+;\s+(.*))?$', ln)
        if not m:
            continue
        off = int(m.group(1), 16)
        if pend:
            P.add('B', A(sec, off), '\r'.join(pend)); pend = []
        note = m.group(3)
        if note:
            r = re.match(r'^-> (Code|\.text|\.lit|\.data1|\.data|Apple|\.bss)[ +]\$([0-9a-f]+)', note)
            if r:
                P.add('W', A(sec, off), A(SECKEY[r.group(1)], int(r.group(2), 16)))
                P.add('D', A(sec, off), 'p', 1)
            P.add('E', A(sec, off), clean(note))


def sample(P, code, fileoff, n=24):
    if not code:
        return
    step = max(1, len(code) // n)
    for off, word in code[::step][:n]:
        P.add('V', '%x' % fileoff(off), word)


# ------------------------------------------------------------ HARDWARE.html

def hw_labels(P):
    """Register and shared-area rows of HARDWARE.html -> labels + comments."""
    t = open(os.path.join(ROOT, 'HARDWARE.html'), encoding='utf-8').read()
    heads = [(m.start(), m.group(1)) for m in re.finditer(r'<h[23] id="(\w+)"', t)]
    n = 0
    for i, (pos, sid) in enumerate(heads):
        end = heads[i + 1][0] if i + 1 < len(heads) else len(t)
        part = t[pos:end]
        tab = re.search(r'<table>(.*?)</table>', part, re.S)
        if not tab or sid not in ('mfb', 'timing', 'ramdac', 'shared', 'public', 'packet', 'bus'):
            continue
        rows = []
        for tr in re.findall(r'<tr>(.*?)</tr>', tab.group(1), re.S):
            cells = re.findall(r'<td>(.*?)</td>', tr, re.S)
            if cells:
                rows.append(cells)

        def plain(c):
            c = re.sub(r'<span class="badge[^"]*">(.*?)</span>', r'[\1]', c)
            return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', c))).strip()

        def bold(c):
            b = re.search(r'<b>(.*?)</b>', c)
            return camel(plain(b.group(1))) if b else ''

        if sid == 'bus':
            body = '\r'.join('bits %s (%s): %s' % (plain(r[0]), plain(r[1]), plain(r[2]) +
                             (' ' + plain(r[3]) if len(r) > 3 else '')) for r in rows)
            P.add('L', A('A', 0x46000000), 'BusStatus')
            P.add('P', A('A', 0x46000000), 'Bus status (HARDWARE.html)\r' + body); n += 1
            continue
        for r in rows:
            c0 = plain(r[0])
            if sid in ('mfb', 'ramdac', 'shared'):
                if sid == 'shared':     # e.g. "PrivNZ at $4C002500" inside a row
                    for nm, a in re.findall(r'<code>(\w+)</code> at <code>\$(4[0-9A-F]{7})</code>', ''.join(r)):
                        P.add('L', A('A', int(a, 16)), nm)
                m = re.match(r'\$(4[0-9A-F]{7})\b', c0)
                if not m:
                    continue
                addr = int(m.group(1), 16)
                desc = ' | '.join(plain(c) for c in r)
                if sid == 'shared':
                    nm = ident(plain(r[1]).split(',')[0]) if plain(r[1]) else 'Shared_%X' % addr
                elif sid == 'ramdac':
                    nm = 'RAMDAC_%X_%s' % (addr & 0xFF, camel(plain(r[1]).split('(')[0]))
                else:
                    nm = 'MFB_%02X' % (addr & 0xFF) + ('_' + bold(r[2]) if bold(r[2]) else '')
            elif sid == 'timing':
                m = re.match(r'\$([0-9A-F]+)', plain(r[1]))
                if not m:
                    continue
                addr = 0x44400000 + int(m.group(1), 16)
                desc = 'Stopwatch n=%s %s: %s' % (plain(r[0]), plain(r[1]), plain(r[2]))
                nm = 'TG_%02X' % (addr & 0xFFF) + ('_' + bold(r[2]) if bold(r[2]) else '')
            elif sid == 'public':
                m = re.match(r'(PublicIn|PublicOut)\+\$([0-9A-F]+)', c0)
                if not m:
                    continue
                addr = {'PublicIn': 0x4C006400, 'PublicOut': 0x4C006800}[m.group(1)] + int(m.group(2), 16)
                desc = '%s (written by %s): %s' % (c0, plain(r[1]), plain(r[2]))
                nm = '%s_%02X' % (m.group(1), int(m.group(2), 16))
            else:   # packet
                m = re.match(r'\+\$([0-9A-F]+)', c0)
                if not m:
                    continue
                addr = 0x4C008C00 + int(m.group(1), 16)
                desc = 'command packet %s: %s' % (c0, plain(r[1]))
                nm = 'Packet_%02X' % int(m.group(1), 16)
            P.add('L', A('A', addr), nm)
            P.add('B', A('A', addr), clean(desc)); n += 1
    P.add('L', A('A', 0x4C008C00), 'CommandPacket')
    return n


def card_regions(P):
    for name, s, e, perm in CARD_REGIONS:
        P.add('R', name, A('A', s), '%x' % (e - s + 1), perm)


# ---------------------------------------------------------------- Antelope

ANT_JAVA = '''
    // Top of card RAM (DRVR unit +$138, as a card address).  Stock card:
    // 0x4C1FFFFF; with 2 MB of SIMMs 0x4C3FFFFF; with 8 MB 0x4D7FFFFF.
    // Antelope's place follows from it (HOST_CARD_PROTOCOL.md 10.9).  The
    // script argument starting with 0x overrides it.
    long RAM_TOP = 0x4C1FFFFFL;
'''


def antelope(rel):
    fw = os.path.join(HERE, 'firmware') if rel == 'S7' else os.path.join(HERE, 'firmware', 'sw11')
    sub = '' if rel == 'S7' else 'sw11/'
    dis = os.path.join(fw, 'disasm')
    mp = {}
    for ln in open(os.path.join(fw, 'ACEF_100_Antelope', 'firmware_image.map.txt')):
        f = ln.split()
        if f and f[0].startswith('0x'):
            mp[f[3]] = (int(f[0], 16), int(f[1], 16), int(f[2], 16))
    img = 'firmware/%sACEF_100_Antelope/firmware_image.bin' % sub
    P = Prog('GC_Antelope_' + rel, 'Antelope (ACEF 100, %s)' % ('System 7, 7.0.1' if rel == 'S7' else 'System 6, 1.1'), '''
 * Import: control-panel/%s
 *   File > Import File, format "Raw Binary", base address 0, no analysis.
 *   Language: an Am29000 (big-endian) SLEIGH module if you have one; stock
 *   Ghidra has none.  Without one use DATA:BE:64:default with compiler spec
 *   pointer32: the script then sets the memory map, labels, comments and
 *   the relocated pointers, but cannot disassemble or create functions
 *   (it detects a processor whose name contains "29" and only then does).
 *
 * Layout: the image is apply_reloc.py's sequential concatenation
 * (firmware_image.map.txt); the script moves each section to where
 * ACEFLoad puts it on the card (stock card: .text $4C1BD400, .lit/.data/
 * Apple/.data1 from $4C1FA000, .bss after them, Code at $4C00F000) and
 * re-applies the relocations the listing names (const/consth pairs and the
 * pointer words in .lit/.data) for those addresses.  Relocations against
 * undefined symbols ("extern#N" in the listing) are left as in the file.
 * The order of .lit/.data/Apple/.data1 inside the data area is their file
 * order (the region's size, HOST_CARD_PROTOCOL.md 10.9, is their sum).
 * Function names, banners and line comments come from
 * firmware/%sdisasm/text.asm, Code.asm, lit.asm and data.asm; the plate
 * of each function gives its listing label (sub_XXXXX = .text offset).
''' % (img, sub))
    P.code_proc = '29'
    P.java_fields = ANT_JAVA
    size = {k: mp[k][1] for k in mp}
    P.java_bases = '''        for (String a : getScriptArgs()) if (a.startsWith("0x")) RAM_TOP = Long.decode(a);
        long text1k = (0x%xL + 0x3FF) & ~0x3FFL;
        long data = 0x%xL, bss = 0x%xL;
        long need = bss + 2 * data + text1k + 0x400;
        long T = (RAM_TOP - need + 0x3FF) & ~0x3FFL;
        base.put("A", 0L);
        base.put("C", 0x4C000000L);
        base.put("T", T);
        base.put("I", T + text1k);
        base.put("D", T + text1k + 0x%xL);
        base.put("P", T + text1k + 0x%xL);
        base.put("E", T + text1k + 0x%xL);
        base.put("B", T + text1k + data);
        println(String.format("Antelope: .text at $%%08X, data at $%%08X, .bss at $%%08X (top of RAM $%%08X)",
                T, T + text1k, T + text1k + data, RAM_TOP));
        if (RAM_TOP > 0x4C1FFFFFL) regions.add(new String[] {"DRAM",
                "A:" + Long.toHexString(RAM_TOP >= 0x4D000000L ? 0x4D000000L : 0x4C200000L),
                Long.toHexString(RAM_TOP + 1 - (RAM_TOP >= 0x4D000000L ? 0x4D000000L : 0x4C200000L)), "rw"});
''' % (size['.text'], size['.lit'] + size['.data'] + size['Apple'] + size['.data1'], BSS[rel],
       size['.lit'], size['.lit'] + size['.data'], size['.lit'] + size['.data'] + size['Apple'])
    # pieces
    perms = {'Code': 'rx', '.text': 'rx', '.lit': 'r', '.data': 'rw', 'Apple': 'r', '.data1': 'rw'}
    for name in ('Code', '.text', '.lit', '.data', 'Apple', '.data1'):
        off, sz, va = mp[name]
        P.add('M', 'Antelope' + name if name.startswith('.') else 'Antelope_' + name,
              A(SECKEY[name], va if name == 'Code' else 0), '%x' % sz, perms[name], '*', '%x' % off)
    P.add('M', 'Antelope.bss', A('B', 0), '%x' % BSS[rel], 'rw', '-', '0')
    card_regions(P)
    nhw = hw_labels(P)
    P.add('L', A('B', BSS[rel]), 'AntelopeDataSavedCopy')
    P.add('L', A('T', -0x10000), 'MemoryStackLimit')
    P.add('L', A('T', 0), 'AntelopeProgramBase')
    code = parse_am_listing(P, os.path.join(dis, 'text.asm'), 'T')
    sample(P, code, lambda o: mp['.text'][0] + o)
    ccode = parse_am_listing(P, os.path.join(dis, 'Code.asm'), 'C')
    sample(P, ccode, lambda o: o - 0xF000, 4)
    P.add('F', A('C', 0xF000), 'AntelopeEntry')
    parse_data_listing(P, os.path.join(dis, 'lit.asm'), 'I')
    parse_data_listing(P, os.path.join(dis, 'data.asm'), 'D')
    return P


# ----------------------------------------------------------------- Runtime

def runtime(rel):
    fw = os.path.join(HERE, 'firmware') if rel == 'S7' else os.path.join(HERE, 'firmware', 'sw11')
    sub = '' if rel == 'S7' else 'sw11/'
    dis = os.path.join(fw, 'disasm')
    P = Prog('GC_Runtime_' + rel, 'Runtime kernel (ACEF 1, %s)' % ('System 7' if rel == 'S7' else 'System 6'), '''
 * Import: control-panel/firmware/%sACEF_1_Runtime/Hand.bin
 *   File > Import File, format "Raw Binary", base address 0, no analysis.
 *   Language: an Am29000 SLEIGH module, or DATA:BE:64:default / pointer32
 *   (then no disassembly or functions, see GC_Antelope_S7.java).
 * The script loads the other sections from the files next to Hand.bin
 * (Boot.bin, Vec.bin, PrivNZ.bin, Apple.bin, PublicIn.bin, PublicOu.bin,
 * VidComm.bin; or from the directory given as the script's argument) and
 * places every section at its fixed card address: Hand $2000000, Boot
 * $2003000 (SRAM), Vec $4C000000, PrivNZ $4C002500, Apple $4C002400,
 * PublicIn $4C006400, PublicOut $4C006800, VidComm $4C007300.
 * Comments: firmware/%sdisasm/Hand.asm, Boot.asm (annotated by hand) and
 * RuntimeData.asm; function names come from Hand.asm's banners and from
 * the PrivNZ service table (svc_XX).
''' % (sub, sub))
    P.code_proc = '29'
    secs = []
    for ln in open(os.path.join(dis, 'RuntimeData.asm')):
        m = re.match(r'^(\w+):\s+;\s+\$([0-9A-F]{8}), (\d+) bytes', ln)
        if m:
            secs.append((m.group(1), int(m.group(2), 16), int(m.group(3))))
    hand = os.path.getsize(os.path.join(fw, 'ACEF_1_Runtime', 'Hand.bin'))
    P.add('M', 'Hand', A('A', 0x2000000), '%x' % (hand // 4 * 4), 'rx', '*', '0')
    P.add('M', 'Boot', A('A', 0x2003000), '800', 'rx', 'file:Boot.bin', '0')
    for name, va, sz in secs:
        P.add('M', name, A('A', va), '%x' % (sz // 4 * 4), 'rw', 'file:%s.bin' % name, '0')
    card_regions(P)
    nhw = hw_labels(P)
    P.add('L', A('A', 0x2003800), 'Cache')
    code = parse_am_listing(P, os.path.join(dis, 'Hand.asm'), 'A', banner_funcs=True)
    sample(P, code, lambda o: o - 0x2000000)
    P.add('F', A('A', 0x2000000), 'Vector0_Entry')
    parse_am_listing(P, os.path.join(dis, 'Boot.asm'), 'A')
    P.add('F', A('A', 0x2003000), 'Boot')
    # RuntimeData.asm: per-word notes; the service table
    svc = {}
    for ln in open(os.path.join(dis, 'RuntimeData.asm')):
        m = re.match(r'^\s+([0-9a-f]{8}):\s+([0-9a-f]{8})\s+\|.{4}\|(?:\s+;\s+(.*))?$', ln)
        if not m:
            continue
        a, w, note = int(m.group(1), 16), int(m.group(2), 16), m.group(3)
        if note:
            P.add('E', A('A', a), clean(note))
            s = re.match(r'service \$([0-9A-F]{2}) -> ', note)
            if s:
                P.add('D', A('A', a), 'p', 1)
                svc.setdefault(w, []).append(s.group(1))
    for w, ns in sorted(svc.items()):
        nm = 'svc_' + '_'.join(ns[:3]) + ('_etc' if len(ns) > 3 else '')
        P.add('L', A('A', w), nm)
        P.add('B', A('A', w), 'vector-66 service%s $%s (PrivNZ table)' % ('s' if len(ns) > 1 else '', ', $'.join(ns)))
    return P


# --------------------------------------------------------------------- 68k

M68_LINE = re.compile(r'^\s+([0-9a-f]{4,6}):\s\s((?:[0-9a-f]{2} )+)\s*(\S+)\s*(.*)$')


def split_comment(rest):
    """'ops  ; comment' -> (ops, comment), quote-aware."""
    q = None
    for i, ch in enumerate(rest):
        if q:
            if ch == q:
                q = None
        elif ch in '\'"':
            q = ch
        elif ch == ';' and (i == 0 or rest[i - 1] == ' '):
            return rest[:i].rstrip(), rest[i + 1:].strip()
    return rest.rstrip(), ''


def m68k(cls, listing, title, imp):
    P = Prog(cls, title, '''
 * Import: %s
 *   (python3 -s -E control-panel/extract_resources.py RSRC OUTDIR TYPE
 *   writes it as TYPE_ID.bin; the listing's addresses are offsets in it.)
 *   File > Import File, format "Raw Binary", base address 0, language
 *   68000:BE:32:MC68020.  Run the script before or after auto-analysis.
 * Names, plate comments (the listing's comment blocks) and line comments
 * come from control-panel/%s.
''' % (imp, listing))
    P.code_proc = '68000'
    lines = open(os.path.join(HERE, listing), encoding='utf-8').read().split('\n')
    targets = set()
    for ln in lines:
        m = M68_LINE.match(ln)
        if m and re.match(r'(bsr|jsr)', m.group(3)):
            ops, com = split_comment(m.group(4))
            t = re.match(r'-> (\S+)', com)
            if t:
                targets.add(t.group(1))
    block, labels, pend_plate = [], [], []
    code, end = [], 0
    for ln in lines:
        if ln.startswith('*'):
            t = comment_text(ln)
            if t is not None:
                block.append(t)
            continue
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_.]*):\s*(?:;\s*(.*))?$', ln)
        if m:
            labels.append(m.group(1))
            if m.group(2):
                pend_plate.append(m.group(2).strip())
            if block:
                pend_plate.insert(0, text(block)); block = []
            continue
        m = M68_LINE.match(ln)
        if not m:
            continue
        off, hx, mn = int(m.group(1), 16), m.group(2).split(), m.group(3)
        ops, com = split_comment(m.group(4))
        end = max(end, off + len(hx))
        if block:
            if labels or off == 0:
                pend_plate.insert(0, text(block))
            else:
                P.add('B', A('A', off), text(block))
            block = []
        for lab in labels:
            func = (lab in targets or mn.startswith('link') or off == 0) and not re.match(r'L[0-9a-f]+$', lab)
            P.add('F' if func else 'L', A('A', off), ident(lab))
        if off == 0 and not labels:
            P.add('F', A('A', 0), 'entry')
        labels = []
        if pend_plate:
            P.add('P', A('A', off), '\r\r'.join(pend_plate)); pend_plate = []
        if mn.startswith('dc.') and mn[3:4] in 'lw':
            n = len([x for x in ops.split(',') if x.strip()])
            if n * (4 if mn[3] == 'l' else 2) == len(hx):
                P.add('D', A('A', off), mn[3], n)
        if com and not re.fullmatch(r'-> \S+', com):
            P.add('E', A('A', off), clean(com))
        code.append((off, ''.join(hx)))
    P.add('M', title.split()[0].replace("'", ''), A('A', 0), '%x' % end, 'rwx', '*', '0')
    sample(P, code, lambda o: o)
    return P


# ----------------------------------------------------------------- output

JAVA = r'''//@category GC824
//@description %(title)s: memory map, names and comments from the 8*24 GC reverse-engineering repo
/*
 * %(cls)s.java -- %(title)s
 * Generated by control-panel/ghidra_export.py from the repo's listings; do
 * not edit by hand (rerun the generator).
%(doc)s *
 * Run: Script Manager (put this file in a script directory), or headless
 *   analyzeHeadless PROJDIR PROJ -import FILE -loader BinaryLoader
 *     -processor LANG -postScript %(cls)s.java [ARG]
 * It refuses to run twice on the same program and stops if the imported
 * bytes do not match the listing.
 */
import ghidra.app.script.GhidraScript;
import ghidra.program.database.mem.FileBytes;
import ghidra.program.model.address.Address;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;
import ghidra.program.model.symbol.*;
import java.io.*;
import java.util.*;

public class %(cls)s extends GhidraScript {
%(fields)s
    Map<String, Long> base = new HashMap<>();
    List<String[]> regions = new ArrayList<>();

    Address at(String s) {
        int i = s.indexOf(':');
        String h = s.substring(i + 1);
        long off = h.startsWith("-") ? -Long.parseLong(h.substring(1), 16) : Long.parseLong(h, 16);
        return toAddr(base.get(s.substring(0, i)) + off);
    }

    long val(String s) { return at(s).getOffset(); }

    void perms(MemoryBlock b, String p) {
        b.setRead(p.contains("r")); b.setWrite(p.contains("w"));
        b.setExecute(p.contains("x")); b.setVolatile(p.contains("v"));
    }

    @Override
    public void run() throws Exception {
        List<String[]> R = new ArrayList<>();
        for (String r : String.join("", DATA).split("\n"))
            R.add(r.split("\t", -1));
%(bases)s
        Memory mem = currentProgram.getMemory();
        if (mem.getBlock(firstPiece(R)) != null) {
            printerr("Already applied (block " + firstPiece(R) + " exists); start from a fresh import.");
            return;
        }
        List<FileBytes> fbs = mem.getAllFileBytes();
        if (fbs.isEmpty()) { printerr("No file bytes: import the file as Raw Binary."); return; }
        FileBytes fb = fbs.get(0);
        int bad = 0, checked = 0;
        for (String[] f : R) if (f[0].equals("V")) {
            long off = Long.parseLong(f[1], 16);
            for (int k = 0; k < f[2].length() / 2; k++, checked++)
                if (off + k >= fb.getSize() ||
                    (fb.getOriginalByte(off + k) & 0xFF) != Integer.parseInt(f[2].substring(2 * k, 2 * k + 2), 16)) bad++;
        }
        if (bad > 0) {
            printerr(bad + " of " + checked + " checked bytes differ from the listing: wrong file imported?");
            return;
        }
        println("Import matches the listing (" + checked + " bytes checked).");
        String proc = currentProgram.getLanguage().getProcessor().toString();
        boolean code = proc.contains("%(proc)s");
        if (!code) println("Processor " + proc + ": no disassembly or functions, labels and comments only.");

        // memory blocks
        for (MemoryBlock b : mem.getBlocks()) mem.removeBlock(b, monitor);
        File dir = null;
        for (String arg : getScriptArgs()) if (new File(arg).isDirectory()) dir = new File(arg);
        if (dir == null && currentProgram.getExecutablePath() != null)
            dir = new File(currentProgram.getExecutablePath()).getParentFile();
        List<long[]> used = new ArrayList<>();
        int nblocks = 0;
        for (String[] f : R) if (f[0].equals("M")) {
            Address a = at(f[2]);
            long len = Long.parseLong(f[3], 16);
            MemoryBlock b;
            if (f[5].equals("*")) {
                b = mem.createInitializedBlock(f[1], a, fb, Long.parseLong(f[6], 16), len, false);
            } else if (f[5].startsWith("file:")) {
                File src = new File(dir, f[5].substring(5));
                if (dir == null || !src.isFile()) src = askFile("Where is " + f[5].substring(5) + "?", "Load");
                FileBytes x;
                try (InputStream in = new FileInputStream(src)) {
                    x = mem.createFileBytes(src.getName(), 0, src.length(), in, monitor);
                }
                b = mem.createInitializedBlock(f[1], a, x, 0, len, false);
            } else {
                b = mem.createUninitializedBlock(f[1], a, len, false);
            }
            perms(b, f[4]);
            used.add(new long[] {a.getOffset(), a.getOffset() + len});
            nblocks++;
        }
        for (String[] f : R) if (f[0].equals("R")) regions.add(new String[] {f[1], f[2], f[3], f[4]});
        for (String[] g : regions) {
            long s = val(g[1]), e = s + Long.parseLong(g[2], 16);
            List<long[]> in = new ArrayList<>();
            for (long[] u : used) if (u[1] > s && u[0] < e) in.add(u);
            in.sort((x, y) -> Long.compare(x[0], y[0]));
            long p = s;
            in.add(new long[] {e, e});
            for (long[] u : in) {
                if (u[0] > p) {
                    MemoryBlock b = mem.createUninitializedBlock(p == s ? g[0] : g[0] + "_" + Long.toHexString(p),
                        toAddr(p), u[0] - p, false);
                    perms(b, g[3]);
                    nblocks++;
                }
                p = Math.max(p, u[1]);
            }
        }

        // relocations for the run addresses
        int npatch = 0;
        for (String[] f : R) {
            if (f[0].equals("H") || f[0].equals("O")) {
                Address a = at(f[1]);
                long v = val(f[2]);
                int h = (int) ((f[0].equals("H") ? v >>> 16 : v) & 0xFFFF);
                mem.setByte(a.add(1), (byte) (h >> 8));
                mem.setByte(a.add(3), (byte) h);
                npatch++;
            } else if (f[0].equals("W")) {
                mem.setInt(at(f[1]), (int) val(f[2]));
                npatch++;
            }
        }

        // data
        int ndata = 0;
        for (String[] f : R) if (f[0].equals("D")) {
            int n = Integer.parseInt(f[3]);
            DataType t = f[2].equals("l") ? DWordDataType.dataType : f[2].equals("w") ? WordDataType.dataType
                : new Pointer32DataType();
            try {
                createData(at(f[1]), n == 1 ? t : new ArrayDataType(t, n, t.getLength()));
                ndata++;
            } catch (Exception e) { }
        }

        // labels and functions
        SymbolTable st = currentProgram.getSymbolTable();
        int nlab = 0, nfun = 0, nfail = 0;
        Set<Address> named = new HashSet<>();
        for (String[] f : R) if (f[0].equals("F") || f[0].equals("L")) {
            Address a = at(f[1]);
            try {
                Symbol s = st.createLabel(a, f[2], SourceType.USER_DEFINED);
                if (f[0].equals("F") || !named.contains(a)) { s.setPrimary(); named.add(a); }
                nlab++;
            } catch (Exception e) { nfail++; }
        }
        if (code) {
            for (String[] f : R) if (f[0].equals("F")) {
                Address a = at(f[1]);
                try {
                    if (getInstructionAt(a) == null) disassemble(a);
                    Function fn = getFunctionAt(a);
                    if (fn == null) fn = createFunction(a, f[2]);
                    else fn.setName(f[2], SourceType.USER_DEFINED);
                    if (fn != null) nfun++;
                } catch (Exception e) { nfail++; }
            }
        }

        // comments
        int nc = 0;
        for (String[] f : R) {
            String k = f[0];
            if (!(k.equals("P") || k.equals("B") || k.equals("E"))) continue;
            Address a = at(f[1]);
            String t = f[2].replace('\r', '\n');
            try {
                if (k.equals("P")) setPlateComment(a, t);
                else if (k.equals("B")) setPreComment(a, t);
                else setEOLComment(a, t);
                nc++;
            } catch (Exception e) { nfail++; }
        }
        println(String.format("%%d blocks, %%d patched relocations, %%d data items, %%d labels, %%d functions, %%d comments, %%d failures",
            nblocks, npatch, ndata, nlab, nfun, nc, nfail));
    }

    String firstPiece(List<String[]> R) {
        for (String[] f : R) if (f[0].equals("M")) return f[1];
        return "";
    }

    static final String[] DATA = {
%(data)s
    };
}
'''


def jstr(s):
    out = []
    for ch in s:
        o = ord(ch)
        if ch == '\\':
            out.append('\\\\')
        elif ch == '"':
            out.append('\\"')
        elif ch == '\n':
            out.append('\\n')
        elif ch == '\t':
            out.append('\\t')
        elif ch == '\r':
            out.append('\\r')
        elif 32 <= o < 127:
            out.append(ch)
        elif o > 0xFFFF:
            o -= 0x10000
            out.append('\\u%04x\\u%04x' % (0xD800 + (o >> 10), 0xDC00 + (o & 0x3FF)))
        else:
            out.append('\\u%04x' % o)
    return ''.join(out)


def chunks(s, limit=20000):
    """Split so each piece's modified UTF-8 stays well under 64 KB."""
    i = 0
    while i < len(s):
        yield s[i:i + limit]
        i += limit


def write(P, outdir):
    data = '\n'.join(P.recs)
    body = ',\n'.join('        "%s"' % jstr(c) for c in chunks(data))
    src = JAVA % dict(cls=P.cls, title=P.title, doc=P.doc, fields=P.java_fields,
                      bases=P.java_bases, proc=P.code_proc, data=body)
    path = os.path.join(outdir, P.cls + '.java')
    open(path, 'w', encoding='utf-8').write(src)
    c = P.counts
    print('%-22s %7d bytes: %d blocks, %d functions, %d labels, %d plate/%d pre/%d EOL comments, %d relocations' % (
        P.cls + '.java', len(src), c.get('M', 0) + c.get('R', 0), c.get('F', 0), c.get('L', 0),
        c.get('P', 0), c.get('B', 0), c.get('E', 0),
        c.get('H', 0) + c.get('O', 0) + c.get('W', 0)))


def main(outdir):
    os.makedirs(outdir, exist_ok=True)
    s7 = "control-panel's 824GC.rsrc ('Macintosh Control Panel/824GC.rsrc')"
    s6 = "the System 6 package's resource fork (see README.md)"
    progs = [antelope('S7'), antelope('S6'), runtime('S7'), runtime('S6'),
             m68k('GC_gc24_S7', 'gc24.s', "gc24 (System 7, 'gc24' -4048)", 'gc24_-4048.bin from ' + s7),
             m68k('GC_gc24_S6', 'gc24_sw11.s', "gc24 (System 6, 'gc24' -4048)", 'gc24_-4048.bin from ' + s6),
             m68k('GC_DRVR', 'DRVR.s', "DRVR (.GraphAccel, 'DRVR' -4048)", 'DRVR_-4048.bin from ' + s7),
             m68k('GC_cdev', 'cdev.s', "cdev (control panel, 'cdev' -4064)", 'cdev_-4064.bin from ' + s7),
             m68k('GC_INIT_main', 'INIT_main.s', "INIT ('8*24 GC', 'INIT' -4048)", 'INIT_-4048.bin from ' + s7),
             m68k('GC_INIT_DSInit', 'INIT_DSInit.s', "INIT ('DSInit', 'INIT' -4080)", 'INIT_-4080.bin from ' + s7)]
    for P in progs:
        write(P, outdir)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
