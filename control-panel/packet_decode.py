#!/usr/bin/env python3
"""Decode the host <-> card command packet (HOST_CARD_PROTOCOL.md, Overview,
"The dispatcher prologue and packet layout" and "The case blocks").

    python3 packet_decode.py DUMP [--base ADDR] [--packet ADDR] [--stream] [--regions]
    python3 packet_decode.py --selftest

DUMP is a raw big-endian dump of card memory; --base is the card address of
its first byte (default $4C008C00, the packet itself) and --packet the
packet's card address (default $4C008C00). Host addresses (super slot,
$sxxxxxxx) and card addresses ($4Cxxxxxx) are both accepted wherever the
packet holds a pointer: the low 28 bits plus $40000000 is the card address.

It prints the status words (+$00, +$04, +$14, +$18, +$1C, +$20), the request
mailbox (+$24), the command header at +$44 with the selector named, the
argument longs through the pointer at +$54, and for the commands that use a
fixed block its contents: $15 StretchBits (+$58), $2D DrawStream (+$170;
with --stream the DrawMultiObject records via dmo_decode.py), $17 PQDInit
(+$604). It ends with the counters at +$1C0/+$1C4.
"""
import argparse
import io
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dmo_decode  # noqa: E402

PACKET = 0x4C008C00

# selector -> (name, what the card does).  Names: HOST_CARD_PROTOCOL.md "The
# case blocks" (card side) and QUICKDRAW_PATCHES.md (host side).
SEL = {
    0x00: ('Start', 'control record; card replies 0'),
    0x01: ('InitPacket', 'InitPacket, sequence reset, CallBack(100,1,0)'),
    0x02: ('Control2', 'control record; nothing done, reply 1'),
    0x03: ('NotHandled3', 'reply 0'),
    0x04: ('SetWord4', 'packet+$04 = p[0], reply 0'),
    0x05: ('Nop5', 'reply 1'), 0x06: ('Nop6', 'reply 1'), 0x07: ('Nop7', 'reply 1'),
    0x0C: ('CachePixPat', 'handler(p[0..5]); reply 0 if it fails'),
    0x0D: ('QueryOffscreen', 'CacheFind(6,p[0]); +$18 = p[1]&$80; reply [e+$10]'),
    0x0F: ('UnlockPixels', 'CacheFind(6,p[0]); clear +$18'),
    0x10: ('VisRgnChanged', 'default (sent as stream record $6C)'),
    0x11: ('PQDReset', 'CacheFlushKind 0..10, PQDReset'),
    0x12: ('UnmapAll', 'service $CD(-1), page entries cleared'),
    0x13: ('MapRange', 'service $CC(p[0],p[1],p[2])'),
    0x14: ('ClearBusBit', 'service $D5(p[0]): clear bit in [$4C00643C] and $46000000'),
    0x15: ('StretchBits', 'StretchBits(packet+$58)'),
    0x16: ('SetPair', 'p[0], p[1] to extern#1753+$18/+$14'),
    0x17: ('PQDInit', 'PQDInit(packet+$604); reply -1 if it fails'),
    0x18: ('StdRgn', 'default (sent as stream record 8)'),
    0x19: ('FlushOffscreen', 'handler(p[0])'),
    0x1A: ('FlushColorTable', 'handler(p[0])'),
    0x1B: ('FlushITable', 'handler(p[0])'),
    0x20: ('StdLine', 'default (stream record 1)'),
    0x21: ('StdText', 'default (stream records $67, 6)'),
    0x23: ('StdArc', 'default (stream record 2)'),
    0x24: ('StdRect', 'default (stream record 5)'),
    0x26: ('PortChanged', 'flush/end the stream; reply 0, or +$1C0 = p[1] in the wait'),
    0x29: ('FlushGDevice', 'handler(p[0])'),
    0x2A: ('PixPatChanged', 'default'),
    0x2B: ('DisposGDevice', 'FlushGDevice(p[0])'),
    0x2C: ('FlushPixPat', 'handler(p[0])'),
    0x2D: ('DrawStream', 'DrawStreamCommand(packet+$170) -> DrawMultiObject'),
    0x2E: ('StdRRect', 'default (stream record 4)'),
    0x2F: ('StdOval', 'default (stream record 3)'),
    0x30: ('UploadFont', 'bit mask p[0]: width table, font strikes'),
    0x31: ('StdPoly', 'default (stream record 7)'),
    0x32: ('ClipChanged', 'default (stream record $6A)'),
    0x33: ('DisposeOffscreen', 'handler(p[0])'),
    0x35: ('PenSize', 'default (stream record $6E)'),
    0x36: ('ForeColor', 'default (stream record $66/$64)'),
    0x37: ('BackColor', 'default (stream record $6D/$6B)'),
    0x38: ('Synchronise', 'stream grew: +$1C0 = byte count (in the wait)'),
    0x3C: ('ReleaseOffscreenPair', 'handler(&{p[0],p[1]})'),
    0x8000: ('ModNop', 'return 0'),
    0x8001: ('ModCall', 'p[2](p[0], p[1], sub_379A0)'),
    0x8002: ('ModAlloc', 'card heap: allocate p[0] bytes'),
    0x8003: ('ModFree', 'card heap: free p[0]'),
    0x8004: ('ModEcho', 'return p[0]+p[1]+p[2]'),
}

# argument counts the host sends (QUICKDRAW_PATCHES.md), used when +$50 is 0
NARGS = {0x0C: 6, 0x0D: 2, 0x13: 3, 0x16: 2, 0x3C: 2, 0x8001: 3, 0x8004: 3,
         0x8002: 1, 0x8003: 1}

COMPLETION = {0: 'idle', 1: 'released early (reply valid, still running)',
              3: 'complete', 0x0B: 'complete, flagged (word 0 bit 0/1)'}


class Mem:
    def __init__(self, data, base):
        self.b, self.base = data, base

    def card(self, a):
        """Card address of a pointer the packet holds (host or card form)."""
        return 0x40000000 | (a & 0x0FFFFFFF)

    def has(self, a, n=1):
        o = a - self.base
        return 0 <= o and o + n <= len(self.b)

    def off(self, a):
        return a - self.base

    def l(self, a):
        return struct.unpack_from('>I', self.b, self.off(a))[0]

    def w(self, a):
        return struct.unpack_from('>H', self.b, self.off(a))[0]

    def sw(self, a):
        return struct.unpack_from('>h', self.b, self.off(a))[0]


def name(sel):
    n = SEL.get(sel)
    return '$%02X %s' % (sel, n[0]) if n else '$%02X ?' % sel


def word0(v):
    bits = []
    if v & 3:
        bits.append('error %d' % (v & 3))
    if v & 8:
        bits.append('bit 3: next EngineDispatch falls back')
    if v & 0x10:
        bits.append('bit 4: unknown function reported')
    return ', '.join(bits) or 'clear'


def rect(m, a):
    t, lf, bt, r = (m.sw(a + i) for i in (0, 2, 4, 6))
    return '[%d,%d,%d,%d]' % (lf, t, r, bt)


def bitmap(m, a):
    base, rb = m.l(a), m.w(a + 4)
    s = 'baseAddr=$%08X rowBytes=$%04X bounds=%s' % (base, rb & 0x3FFF, rect(m, a + 6))
    if rb & 0x8000:
        s += ' PixMap v%d pixelSize=%d cmpCount=%d pmTable=$%08X' % (
            m.w(a + 14), m.w(a + 32), m.w(a + 34), m.l(a + 42))
    return s


def stretch(m, a, out):
    p = lambda *x: print('   ', *x, file=out)
    if not m.has(a, 0x10A):
        p('(block +$58 not in the dump)')
        return
    p('mode       $%04X' % m.w(a))
    for lbl, o in (('dstBits ', 2), ('srcBits ', 0x36), ('maskBits', 0x6A)):
        p(lbl, '  ', bitmap(m, a + o))
    p('handles    dst=$%08X src=$%08X mask=$%08X' % (m.l(a + 0x9C), m.l(a + 0xA0), m.l(a + 0xA4)))
    p('rects      dst=%s src=%s mask=%s' % (rect(m, a + 0xA8), rect(m, a + 0xB0), rect(m, a + 0xB8)))
    p('regions    A=$%08X (%d) B=$%08X (%d) C=$%08X (%d)' % (
        m.l(a + 0xC0), m.w(a + 0x104), m.l(a + 0xC4), m.w(a + 0x106), m.l(a + 0xC8), m.w(a + 0x108)))
    p('flag=$%08X TheGDevice=$%08X lm$8A0=$%08X' % (m.l(a + 0xCC), m.l(a + 0xD0), m.l(a + 0xD4)))
    p('fg index=%d bk index=%d fg=%s bk=%s colour port=%d' % (
        m.l(a + 0xE0), m.l(a + 0xE4), rgb(m, a + 0xE8), rgb(m, a + 0xEE), m.w(a + 0xF4)))
    p('op colour=%s hilite=%s' % (rgb(m, a + 0xF8), rgb(m, a + 0xFE)))


def rgb(m, a):
    return 'rgb(%04X,%04X,%04X)' % (m.w(a), m.w(a + 2), m.w(a + 4))


def stream(m, blk, a, out):
    p = lambda *x: print('   ', *x, file=out)
    if not m.has(blk + 0x4C, 8):
        p('(block +$170 not in the dump)')
        return
    buf, n = m.card(m.l(blk + 0x4C)), m.l(blk + 0x50)
    p('stream buffer $%08X, %d bytes' % (buf, n))
    if a.stream:
        if m.has(buf, n):
            o = m.off(buf)
            dmo_decode.decode(m.b, o, o + n, a, out)
        else:
            p('(stream buffer not in the dump)')


def decode(m, pk, a, out):
    p = lambda *x: print(*x, file=out)
    if not m.has(pk, 0x58):
        p('packet $%08X not in the dump' % pk)
        return False
    w0, w4 = m.l(pk), m.l(pk + 4)
    go, comp, reply, mirror = m.l(pk + 0x14), m.l(pk + 0x18), m.l(pk + 0x1C), m.l(pk + 0x20)
    p('packet $%08X' % pk)
    p('  +$00 word 0     $%08X  %s' % (w0, word0(w0)))
    p('  +$04            $%08X' % w4)
    p('  +$14 go         $%08X  %s' % (go, 'posted' if go else 'none'))
    cs = COMPLETION.get(comp & ~4, '?')
    if comp & 4:
        cs += '; bit 2: a card request is waiting in the mailbox'
    p('  +$18 completion $%08X  %s' % (comp, cs))
    p('  +$1C reply      $%08X  %d' % (reply, struct.unpack('>i', struct.pack('>I', reply))[0]))
    p('  +$20 mirror     $%08X' % mirror)
    mb = pk + 0x24
    code, mp = m.l(mb + 4), m.card(m.l(mb + 0x14))
    p('  +$24 mailbox    code=%s reply=$%08X seq=%d args at $%08X' % (
        {0: '0 (none)', 0xFFFFFFFF: '-1 (host busy)'}.get(code, str(code)),
        m.l(mb + 8), m.l(mb + 0x0C), m.l(mb + 0x14)))
    if code not in (0, 0xFFFFFFFF) and m.has(mp, 32):
        p('       args       ' + ' '.join('$%08X' % m.l(mp + 4 * i) for i in range(8)))
    sel, seq, cnt, ap = (m.l(pk + o) for o in (0x48, 0x4C, 0x50, 0x54))
    p('  +$48 selector   %s  (%s)' % (name(sel), SEL.get(sel, ('', 'default: "Unknown Function"'))[1]))
    p('  +$4C sequence   %d' % seq)
    p('  +$50 count      %d' % cnt)
    p('  +$54 args       $%08X' % ap)
    n = cnt if 0 < cnt <= 64 else NARGS.get(sel, 0)
    if sel == 0x26:
        n = max(n, 2)          # the count slot carries a reason code
    cap = m.card(ap)
    if n and m.has(cap, 4 * n):
        p('       p[]        ' + ' '.join('$%08X' % m.l(cap + 4 * i) for i in range(n)))
    elif n:
        p('       p[]        (not in the dump)')
    if sel == 0x15:
        p('  +$58 StretchBits block')
        stretch(m, pk + 0x58, out)
    elif sel == 0x2D:
        p('  +$170 DrawStream block')
        stream(m, pk + 0x170, a, out)
    elif sel == 0x17:
        p('  +$604 PQDInit block at $%08X' % (pk + 0x604))
    if m.has(pk + 0x1C0, 8):
        p('  +$1C0 host count %d   +$1C4 card heartbeat %d' % (m.l(pk + 0x1C0), m.l(pk + 0x1C4)))
    return True


def _selftest():
    b = bytearray(0x800)
    put = lambda o, v: struct.pack_into('>I', b, o, v)
    put(0x14, 0xFFFFFFFF)
    put(0x18, 1)
    put(0x1C, 1)
    put(0x48, 0x2D)
    put(0x4C, 7)
    put(0x50, 1)
    put(0x54, PACKET + 0x650)
    put(0x650, 0x0C008E00)                 # p[0], host form
    s = struct.pack('>HH', 0x6F, 0) + struct.pack('>HH4h', 0x05, 0xFFFF, 1, 2, 3, 4)
    put(0x170 + 0x4C, 0x0C008C00 + 0x700)  # stream buffer, host form
    put(0x170 + 0x50, len(s))
    b[0x700:0x700 + len(s)] = s
    put(0x1C0, len(s))
    put(0x1C4, 42)

    class A:
        stream = True
        regions = False
    out = io.StringIO()
    ok = decode(Mem(bytes(b), PACKET), PACKET, A, out)
    txt = out.getvalue()
    print(txt, end='')
    assert ok and '$2D DrawStream' in txt and 'released early' in txt
    assert 'p[]        $0C008E00' in txt and '$05 Rect' in txt and 'heartbeat 42' in txt
    # StretchBits
    b2 = bytearray(0x800)
    struct.pack_into('>I', b2, 0x48, 0x15)
    struct.pack_into('>I', b2, 0x18, 3)
    struct.pack_into('>H', b2, 0x58, 8)
    struct.pack_into('>4h', b2, 0x58 + 0xA8, 0, 0, 480, 640)
    out = io.StringIO()
    decode(Mem(bytes(b2), PACKET), PACKET, A, out)
    t2 = out.getvalue()
    print(t2, end='')
    assert '$15 StretchBits' in t2 and 'dst=[0,0,640,480]' in t2 and 'complete' in t2
    print('selftest ok')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    num = lambda x: int(x.replace('$', '0x'), 0)
    ap.add_argument('dump', nargs='?')
    ap.add_argument('--base', type=num, default=PACKET)
    ap.add_argument('--packet', type=num, default=PACKET)
    ap.add_argument('--stream', action='store_true', help='decode the DrawMultiObject stream of $2D')
    ap.add_argument('--regions', action='store_true', help='with --stream: region rows')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if not a.dump:
        ap.error('DUMP or --selftest required')
    m = Mem(open(a.dump, 'rb').read(), a.base)
    sys.exit(0 if decode(m, a.packet, a, sys.stdout) else 1)


if __name__ == '__main__':
    main()
