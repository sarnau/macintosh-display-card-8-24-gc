#!/usr/bin/env python3
# rom11_dasm.py -- listings of the two other 8*24 GC declaration ROMs:
#   341-0266  "MDC 8*24 GC 1.1" (64 KB, data $0000-$5141)
#   1.0a16    the June 1990 prerelease (32 KB, the shipping ROM's layout)
#
# usage: python3 -E -P control-panel/rom11_dasm.py ROM OUTDIR
#
# The ROM is recognised by its RevLevel.  Writes OUTDIR/PrimaryInit.s,
# SecondaryInit.s, VideoDriver.s (recursive-descent 68020 disassembly with
# capstone 5, data as dc.b/dc.w) and OUTDIR/sResources.txt (format block,
# sRsrc directory, every sRsrc decoded, for 1.1 the board sRsrc's id $7E
# timing sBlocks per monitor).  It then re-reads the three .s files and
# checks that every listed byte column equals the ROM.
#
# Comments: each file's instructions are aligned with the hand-annotated 1.0
# listing of the same part (extracted-source/*.s, ROM 341-0812) by a longest-
# matching-subsequence of the instruction texts (branch and PC-relative
# targets ignored).  An identical instruction takes over the 1.0 line's
# comment and the block comments before it; a 1.0 address in carried text
# becomes this ROM's address when that instruction has a counterpart, else
# it is marked "(1.0)".  Inside a changed stretch, instructions of the same
# kind are paired and show the 1.0 instruction ("1.0: ..."); the others are
# marked "not in 1.0", and 1.0 instructions without counterpart are named in
# a block comment.  Labels at matched instructions take 1.0's name.  NOTES,
# BLOCKS and LINES below hold the hand-written parts (the code new in that
# ROM).  The per-file alignment statistics are printed.
import sys, os, re, struct, difflib, capstone

# ---------------------------------------------------------------- names ----
# Per ROM: NOTES  addr: (label, comment)  label names and the '* ' line before
#                 the label ("1.0: name $addr" when the alignment cannot tell)
#          BLOCKS addr: [lines]  hand-written block comments before addr
#          LINES  addr: text     hand-written comment appended to that line
#          SEEDS  code the descent does not reach, listed as code anyway
# ---- 1.1 (341-0266)
NOTES_11 = {
    # PrimaryInit
    0x1bbe: ('PrimaryInit', 'sExecBlock entry; 1.0: PrimaryInit $20A4'),
    0x1cf6: ('SenseMap', 'read the 3 sense lines and map them to the monitor code (sRsrc id bits 2-0): '
                         'raw 5 -> fallback, raw 0 -> 7 (21" Color), 7 -> extended sense $14/$00/$30/$2D/other; '
                         "1.0: PrimaryInit's sense map $21DC"),
    0x1fea: ('LoadBoardTiming', 'sFindStruct/sGetBlock of board id $7E, the timing sBlock (new in 1.1)'),
    0x240e: ('SerialShiftOutReg', '1.0: SerialShiftOutReg $2880'),
    0x242a: ('RegTouchLoop', '1.0: RegTouchLoop $289E'),
    0x243c: ('XtdSense', 'extended sense; 1.0: sub_28b0 $28B0'),
    0x2528: ('WaitForVBlankCopy', '1.0: WaitForVBlankCopy $299C'),
    0x2598: ('RAMDACProbe', 'RAMDAC probe (new in 1.1): $06 into PCBR0, 0 into PCBR1, PCBR0 read back; '
                            '$06 = AC842A -> D1 = 1 (16 bpp sRsrcs, id bit 5)'),
    0x2574: ('ShiftStreamTail', 'shift 1 as 2 bits into the $04800000 stream (1.0 had these 3 instructions inline)'),
    0x257e: ('DisableSRsrc', 'sSetsRsrcState: leave sRsrc D2 installed but disabled (spParamData = 1)'),
    0x25dc: ('IsMonoCode', 'D4 = 1 for the mono monitors: code bit 0 set, bit 2 clear (1 Portrait, 3 Two-Page)'),
    0x2644: ('BootCLUT', 'CLUT entries 0/1 per monitor code 0-7 (8 bytes: entry 1 R,G,B at +0/2/4, entry 0 at '
                         '+1/3/5); white $FF/$F7/$D6 for codes 5 and 7 (16" and 21" Color), black $05 for '
                         'code 2 (12")'),
    0x25f0: ('SRsrcPairs', 'sRsrc id pairs deleted by the fallback path; 1.0: MonitorSRsrcPairs $2A1C'),
    0x2628: ('VideoSRsrcList', '28 video sRsrc ids (bit 4 added for the 24-bit bank); 1.0: BankAsRsrcList $2A2C'),
    # SecondaryInit
    0x2690: ('SecondaryInit', 'sExecBlock entry; 1.0: SecondaryInit $2F50'),
    0x283e: ('InsertDisabled', 'sInsertSRTRec of sRsrc D4 disabled (spParamData = 1); 1.0 had this inline at $305A'),
    # Video driver
    0x289c: ('MaxIndexTable', 'highest CLUT index per depth: 1, 3, 15, 255, 31 (16 bpp), 255; 1.0: $52E4'),
    0x28a2: ('VideoOpen', '1.0: VideoOpen $52EE'),
    0x2a90: ('VideoCtl', 'Control: dispatch on csCode; 1.0: VideoCtl $553C'),
    0x30f4: ('VideoClose', '1.0: VideoClose $5ACC'),
    0x3128: ('VideoStatus', 'Status: dispatch on csCode; 1.0: VideoStatus $5AF6'),
    0x32f0: ('GoIODone', '1.0: GoIODone $5CB0'),
    0x3300: ('ChkMode', '1.0: ChkMode $5CC0'),
    0x33c4: ('ChkPage', '1.0: ChkPage $5D3A'),
    0x33c8: ('WaitForVBlank', '1.0: WaitForVBlank $5D3E'),
    0x3436: ('JMFBSetDepth', '1.0: JMFBSetDepth $5DA8'),
    0x3684: ('LoadTiming', 'timing loader: reads the record of saveModeTbl for the depth: RAMDAC mode, regs '
                           '$7C/$04/$00/$A0, TV clock, 15 timing regs; 1.0: LoadTiming $5FD4'),
    0x3884: ('GrayScreen', '1.0: GrayScreen $6176'),
    0x39ae: ('GrayPatterns', '1.0: GrayPatterns $6288'),
    0x39c6: ('SerialShiftOut', '1.0: SerialShiftOut $629C'),
    0x39e2: ('VBLInterruptTask', 'slot VBL handler (lea by sub_304a); 1.0: VBLInterruptTask $62BA'),
    0x3a1e: ('XtdSense', '1.0: XtdSense $62F6'),
    0x3b0a: ('Chk16bpp', 'D1 = depth index (mode - $80): index 4 is 16 bpp with the AC842A (moreGFlags bit 13; '
                         'sets moreGFlags bit 12), else 32 bpp (D1 = 5, bit 12 cleared)'),
    0x3b2c: ('Trans5to8', 'D1 = (k << 3) | (k >> 2): the CLUT address of 16 bpp entry k (DAFB\'s Trans5to8)'),
}
# the VBL handler is only lea'd; the others have no reference
SEEDS_11 = [0x242a, 0x2528, 0x32c2, 0x39e2, 0x3a1e]
BLOCKS_11 = {
    # ---- PrimaryInit: sense map
    0x1d26: ['1.1: raw sense 5 (RGB Full-Page; 1.0 drove it as a colour Portrait) becomes',
             'code $0A, which takes the fallback L21f6 with the Portrait timing.'],
    0x1d52: ['1.1: extended sense $30 -> code 0 (PAL, like $00); $2D -> code 5 (16" Color);',
             'any other extended code -> 9 (fallback L21f6 with the 13" timing).'],
    0x1d9a: ['1.1: probe the RAMDAC; $6(a7) = 1 when it is an AC842A (16 bpp sRsrcs, id bit 5,',
             'set at $1DEE).'],
    0x1dd4: ['1.1: keep the saved id\'s bit 6 (unconvolved TV) as well as its bit 3.'],
    0x1de6: ['1.1: an AC842A selects the 16 bpp sRsrcs (id bit 5).'],
    # ---- PrimaryInit: the sRsrc walk
    0x1f90: ['1.1: besides the chosen sRsrc D4, the A bank (D6 = 0) keeps three disabled',
             '(DisableSRsrc, sSetsRsrcState): the other TV size D3, its bit-6 twin and D4\'s own',
             'bit-6 twin.  All other ids are deleted.'],
    # ---- PrimaryInit: timing load from the board sRsrc
    0x1fdc: ['1.1: the timing comes from the board sRsrc: sRsrcInfo of id 1, sFindStruct of',
             'id $7E, sGetBlock of the chosen video sRsrc id D4 (LoadBoardTiming).  The copy',
             '(freed at $2198) holds +$00 pages, +$0C rowBytes, +$18 vRes, +$1A 16 clock',
             'bytes, +$2A the depth records (sResources.txt).  A3 = the block, A0 = record 0.',
             'It replaces 1.0\'s lea tree over the eight PrimaryInit tables (1.0 $24A4).'],
    0x200a: ['RAMDAC control = record word L0 << 16 (1.0: a long from its table).'],
    0x2080: ['DP8531: the 16 clock bytes, one long write each (register<<4 | nibble).'],
    0x20e8: ['1.1: CLUT entries 0 and 1 from BootCLUT (8 bytes per monitor code: entry 0',
             'R/G/B at +1/+3/+5, entry 1 at +0/+2/+4).  On the mono monitors (IsMonoCode:',
             'codes 1 and 3) R and G are written as 0.  1.0 wrote white and black for all.'],
    0x2196: ['1.1: free the timing block copy, restore D4 (the sRsrc id).'],
    # ---- PrimaryInit: fallback
    0x21f6: ['Fallback (codes 9 and $0A: unknown extended sense, raw sense 5): program the',
             '13" ($86, code 9) or Portrait ($81, code $0A) timing from board id $7E with',
             'CLUT entries 0 and 1 black, then delete all 56 video sRsrcs (SRsrcPairs), so',
             'only the board sRsrc stays.  1.0 $26BC deleted first and always used the 13" table.'],
    0x23f2: ['free the block copy, then delete the 56 video sRsrcs'],
    # ---- SecondaryInit
    0x2758: ['1.1: also delete the unconvolved twins (id bit 6) of the B-bank sRsrc and of',
             'its TV sibling.'],
    0x27b2: ['1.1: insert the siblings disabled through InsertDisabled (1.0\'s inline code at',
             '$305A): the other TV size, its bit-6 twin and the A-bank sRsrc\'s bit-6 twin.'],
    # ---- VideoDriver: VideoOpen
    0x28da: ['1.1: no sense read in the driver; the monitor code is the sRsrc id\'s bits 2-0',
             '(PrimaryInit sensed and chose it).'],
    0x2906: ['1.1: flags from the sRsrc id.  moreGFlags (word bits, set with byte ops on',
             '$1E): bit 13 = id bit 5 (AC842A, 16 bpp available), bit 14 = id bit 6',
             '(unconvolved TV, also GFlags bit 9), bit 15 for code 0 (PAL); bit 12 is set by',
             'Chk16bpp while the mode is 16 bpp.  TV = code bits 1-0 clear (0 PAL, 4 NTSC).'],
    0x2958: ['1.1: the mode table is the timing sBlock of board id $7E for this sRsrc id, read',
             'as in PrimaryInit (sRsrcInfo id 1, sFindStruct $7E, sGetBlock D4) with TheZone',
             '($118) set to SysZone ($2A6) so the copy is in the system heap (restored at',
             '$2A78/$2A82; freed by VideoClose).  saveModeTbl = its record 0 (+$2A), saveVRes',
             '= its vRes (+$18).  It replaces 1.0\'s compare tree over the driver tables.'],
    # ---- Control
    0x2ade: ['1.1: Reset sets mode $80, page 0 without 1.0\'s ChkMode call.'],
    0x2b34: ['1.1: a gamma table with 3 channels (gChanCnt at +6 not 1) gives separate R/G/B',
             'mid values D3/D4/D5 (1.0: the first channel for all three).'],
    0x2b7e: ['1.1: MonoFlag (GFlags bit 12) writes R and G as 0, the level in B.'],
    0x2c74: ['1.1: 16 bpp (moreGFlags bit 12): CLUT address = Trans5to8(index) =',
             '(k<<3)|(k>>2), 32 entries spread over 256.  ChkMode sets DirectModeFlag for',
             '16 bpp, so this is reached through DirectSetEntries.'],
    0x2e6a: ['1.1: 16 bpp loads 32 entries (D2 = 31) at Trans5to8(k), else 256; MonoFlag',
             'writes R and G as 0.'],
    0x2f68: ['1.1: as in SetGamma: 32 entries for 16 bpp, MonoFlag writes R and G as 0.'],
    # ---- Close / Status
    0x3108: ['1.1: free the timing block copy (saveModeTbl - $2A).'],
    0x31cc: ['1.1: 16 bpp reads entry k from CLUT address Trans5to8(k).'],
    # ---- ChkMode
    0x330c: ['1.1: the highest mode is $85 (32 bpp) with the AC842A (moreGFlags bit 13),',
             'else $84 (as in 1.0).  Chk16bpp then maps $84 without the AC842A to 32 bpp.'],
    0x335a: ['1.1: 8 bpp with sRsrc32Bit (id bit 4) is refused for codes 3 and 7 (Two-Page,',
             '21" Color; 1.0: code 3 only).  16 bpp (L3364) is refused for codes 3 and 7, and',
             'with id bit 4 for the odd codes; otherwise it sets DirectModeFlag.'],
    # ---- JMFBSetDepth
    0x3460: ['1.1: TV vRes as in 1.0 (+5) except 16 bpp: +2, +4 without moreGFlags bit 15.'],
    0x34ae: ['1.1: on TV a change between an indexed depth and 16/32 bpp: into a direct depth',
             'sets BigScreen and savePageCfg 1, back clears BigScreen and sets savePageCfg 2;',
             'savePageCfg stays 0 for unconvolved TV (moreGFlags bit 14).  1.0 tested 24 bpp.'],
    # ---- LoadTiming
    0x3690: ['1.1: A0 = the depth record in the timing block (1 bpp +$00, 2 +$2E, 4 +$56,',
             '8 +$7E, 16 +$A6, 32 +$CE from record 0; 40 bytes each, record 0 has 6 more).',
             'A5 = the clock to load on TV: the second clock at record 0 + $F6 for 32 bpp',
             'and for 16 bpp on convolved TV, else the block\'s clock (record 0 - $10).'],
    0x371a: ['1.1: RAMDAC: address 0, PCBR0 (+$06C00008) = L0 << 16 (for 16 bpp $9E, $BE',
             'with the 2:1 multiplex), read back; for 16 bpp then address 1, PCBR1 = $C0.'],
    0x374e: ['reg $80 = 0 on TV unless GFlags bit 9 (unconvolved), else 1'],
    0x37ae: ['TV only: the 16 clock bytes from A5 into the DP8531'],
    0x381a: ['the 15 timing words of the record (+$0A) into timing registers 0-14'],
    # ---- GrayScreen
    0x38b2: ['1.1: 16 bpp (D1 = 4 after Chk16bpp) and the 32 bpp TV fill are new; on TV',
             'the fill starts before the page base by vRes * 2, 4 or 5 depending on the',
             'depth and moreGFlags bit 15 (reading).'],
}
LINES_11 = {
    # PrimaryInit
    0x1d74: 'raw sense 0 -> code 7 (21" Color, the Two-Page timing)',
    0x1d84: 'code $0A (raw sense 5) -> fallback',
    0x1d90: 'D3 = 0 (1.0: $F0)',
    0x1db6: 'D0 = the saved id\'s bits 2-0 (monitor code)',
    0x1dc4: 'sensed code bits 1-0 = 0: a TV (codes 0 and 4)',
    0x1f62: '28 ids (1.0: 8)',
    0x1f80: '28 ids (1.0: 8)',
    0x1fd0: 'all 28 deleted: nothing to drive',
    0x1fe8: 'board sRsrc (id 1)',
    0x1ff2: 'board id $7E: the timing sBlock directory',
    0x1ffa: 'sGetBlock D4: this sRsrc id\'s timing sBlock (a copy)',
    0x2002: 'A0 = record 0 (1 bpp)',
    0x200e: '=RAMDAC control (+$06C00008)',
    0x2014: 'L0: RAMDAC mode',
    0x2024: 'code bits 1-0 = 0: TV',
    0x202a: 'progressive: reg $80 = 1',
    0x202e: 'TV: reg $80 = 1 if unconvolved (id bit 6), else 0 (1.0: 0 on every TV)',
    0x2048: 'L1 -> reg $7C (1 bit)',
    0x2056: 'L2 -> reg $04 (8 bits)',
    0x2064: 'L3 -> reg $00 (20 bits)',
    0x2072: 'L4 -> reg $A0 (12 bits)',
    0x207c: '=A0 = the block\'s 16 clock bytes (+$1A)',
    0x208e: 'clock byte (1.0: a long)',
    0x2096: 'let the clock settle',
    0x20a0: 'A0 = record 0\'s timing words (+$34)',
    0x20bc: 'timing word: 12 bits into $04C00000, latched by the write to reg n; the 16th word is reg 15 (control)',
    0x20c8: 'then control = 3',
    0x20f0: 'BootCLUT row for the monitor code D5',
    0x20fc: 'D4 = 1: mono monitor',
    0x2150: 'TV (code bits 1-0 = 0): page at +$11400, the $1400 bytes before it set to $FF',
    0x2182: 'the 2 words after record 0\'s 16 timing words: rows - 1, then longs per row - 1, of the gray fill',
    0x2200: 'sRsrcInfo of the board sRsrc (id 1)',
    0x220c: 'board id $7E',
    0x2214: 'code $0A: the Portrait timing ($81)',
    0x221c: 'code 9: the 13" timing ($86)',
    0x2318: 'reg $80 = 0',
    0x23fc: '56 ids',
    0x25a2: '=A4 = RAMDAC address register (+$06C00000)',
    0x25a8: 'address 0',
    0x25aa: '=PCBR0 (+$06C00008) = $06 (indirect mode)',
    0x25b2: 'address 1',
    0x25b6: 'PCBR1 = 0',
    0x25ba: 'address 0',
    0x25bc: 'read PCBR0 back',
    0x25c6: '=still $06: an AC842A (has16bppACDC in DAFBDriver.a)',
    # SecondaryInit
    0x2710: 'spTBMask = 0 (1.0: clr.b $30.w, low memory instead of the SpBlock field)',
    # VideoDriver
    0x28dc: 'not bank B: clear sRsrc32Bit (the storage is cleared anyway)',
    0x28e2: 'D1 = monitor code = id bits 2-0',
    0x2906: 'id bit 5: AC842A',
    0x290c: 'moreGFlags bit 13: 16 bpp available',
    0x291a: 'code bits 1-0 = 0: TV',
    0x2926: 'id bit 6: unconvolved TV',
    0x2934: 'moreGFlags bit 14: unconvolved',
    0x2946: 'code 0 (PAL): moreGFlags bit 15',
    0x2958: 'save TheZone',
    0x295c: 'TheZone = SysZone',
    0x2988: 'board id $7E',
    0x2994: 'sGetBlock D4 (the sRsrc id)',
    0x299c: 'A0 = record 0 (1 bpp)',
    0x29a8: 'saveVRes = the block\'s vRes (+$18)',
    0x2a78: 'restore TheZone',
    0x2a82: 'restore TheZone',
    0x2ae2: 'mode $80',
    0x2b22: 'gChanCnt',
    0x2bf8: 'D1 = depth index; 16 bpp sets moreGFlags bit 12',
    0x2bfc: 'MaxIndexTable',
    0x2e80: '16 bpp: 32 entries',
    0x2f7e: '16 bpp: 32 entries',
    0x3314: 'with the AC842A: up to $85',
    0x3328: 'D1 = depth index ($84 without AC842A -> 5)',
    0x3332: '1 << index = bpp; 32 -> 24',
    0x338e: '16 bpp: direct (SetEntries refuses)',
    0x3454: 'vRes (block +$18)',
    0x3486: 'rowBytes for the depth (block +$0C)',
    0x36b6: '32 bpp: record 5',
    0x36ba: 'A5 = second clock',
    0x36c0: '16 bpp: record 4',
    0x36f2: 'A5 = the block\'s clock (+$1A)',
    0x371c: '=A1 = RAMDAC address register (+$06C00000)',
    0x3722: 'address 0',
    0x3724: 'L0: RAMDAC mode',
    0x372a: 'PCBR0 (+$06C00008)',
    0x3740: 'address 1',
    0x3744: 'PCBR1 = $C0',
    0x37c0: 'clock byte (1.0: a long)',
    0x3b0a: '16 bpp mode $84 ...',
    0x3b18: '... is 32 bpp (index 5) without the AC842A',
    0x3b24: 'moreGFlags bit 12: 16 bpp mode',
    0x3b32: 'k << 3 | k >> 2 (DAFB\'s Trans5to8)',
}

# ---- 1.0a16 (prerelease, June 1990)
NOTES_A16 = {
    # PrimaryInit boot tables that differ from 1.0's (timing registers: H values + 2)
    0x2c52: ('TimingTable_2c52', 'NTSC 640x480 boot table: H back porch 42, front porch 56 (1.0: 38, 42), '
                                 'so the line is 798 pixels (1.0: 780)'),
    0x2cea: ('TimingTable_2cea', 'NTSC 512x384 boot table: H back porch 106, front porch 102 (1.0: 98, 110), '
                                 'the picture 8 pixels later, same 780 total'),
    0x2d82: ('TimingTable_2d82', 'PAL 768x576 boot table: H back porch 51, front porch 56, register 2 $160 '
                                 '(1.0: 53, 54, $15E)'),
    0x2e1a: ('TimingTable_2e1a', 'PAL 640x480 boot table, in fact 616x460: H 616/169/70/105 (total 960), '
                                 'V 518/97/5/5 half-lines, register 2 $E9 (1.0: 640/117/69/118, 944, 528/87/5/5, '
                                 '$120); the name record says \'PAL Display 616*460\', the driver table and '
                                 'the VPBlocks 640x480'),
    # driver mode tables (the lea targets in VideoOpen; 22-byte header in front, 10.8)
    0x357e: ('ModeTbl_TwoPage', 'Two-Page mode table; as 1.0 $35D2'),
    0x36d4: ('ModeTbl_Portrait', 'Portrait mode table; as 1.0 $3728'),
    0x382a: ('ModeTbl_13', '13" (High-Res) mode table; as 1.0 $387E'),
    0x39d0: ('ModeTbl_12', '12" (Medium-Res) mode table; as 1.0 $3A24'),
    0x3e5c: ('ModeTbl_NTSC640', 'NTSC 640x480 mode table; 1.0 $3EB0 except the 1 bpp record: H back porch 42, '
                                'front porch 46 (1.0: 38, 42), a 788-pixel line'),
    0x4428: ('ModeTbl_NTSC512', 'NTSC 512x384 mode table; 1.0 $447C with every record\'s H back porch 8 pixels '
                                'longer and front porch 8 shorter (as the boot table)'),
    0x49f4: ('ModeTbl_PAL768', 'PAL 768x576 mode table; as 1.0 $4A48'),
    0x4fc0: ('ModeTbl_PAL640', 'PAL 640x480 mode table; as 1.0 $5014 (640x480, unlike the boot table)'),
}
SEEDS_A16 = [0x2890, 0x5a6c, 0x5c20, 0x5ca4, 0x623a]   # dead code also listed in 1.0; the VBL handler (lea'd)
BLOCKS_A16 = {
    0x529a: ['1.0a16: the storage is $2A bytes (moveq #$2A): no saveGammaPtrHead, and the fields',
             'from $14 on sit 4 bytes lower: $14 saveGammaPtr, $18 GFlags, $1A moreGFlags,',
             '$1C saveModeTbl, $20 saveHardBase, $24 saveID, $26 saveDepth, $28 savePageCfg.',
             'The [field] tags below are this layout\'s; "1.0:" lines show 1.0\'s offsets.'],
    0x5c5e: ['1.0a16\'s ChkMode: 24 bpp sets DirectModeFlag before its tests and is refused',
             'for an odd monitor code (saveID bit 0) or sRsrc32Bit; 8 bpp is always legal.',
             '1.0 refuses 8 bpp on the Two-Page (code 3) with sRsrc32Bit, skips the',
             'odd-code and UnderScan test for 24 bpp when RAM512KFlag is set, and sets',
             'DirectModeFlag only for a legal 24 bpp.'],
}
# its driver storage: $2A bytes, no saveGammaPtrHead, the fields from $14 on 4 lower
FIELDS_A16 = {0x14: 'saveGammaPtr', 0x18: 'GFlags', 0x1a: 'moreGFlags', 0x1c: 'saveModeTbl',
              0x20: 'saveHardBase', 0x24: 'saveID', 0x26: 'saveDepth', 0x28: 'savePageCfg'}
LINES_A16 = {
    0x223c: 'the main path goes on at L2406; the fallback follows inline (1.0 put it after the main path, $26BC)',
    0x2400: 'the fallback\'s own exit (1.0 branched back to the common one)',
    0x5bfa: 'D0 = slot base + page offset: 1.0 then adds $0C000000 (the VRAM base, 1.0 $5C5A); '
            '1.0a16 returns an address in the card\'s register space',
    0x5ca4: 'unreachable (follows a bra; no reference)',
}

# the ROM in use (set by main from PROFILES)
NOTES, EXTRA_SEEDS, BLOCKS, LINES = {}, [], {}, {}
FIELDS = None       # driver storage offsets -> names, when not 1.0's

# Labels from the csCode jump tables (index -> name)
CTL_NAMES = ['Ctl_Reset', 'Ctl_KillIO', 'Ctl_SetMode', 'Ctl_SetEntries', 'Ctl_SetGamma',
             'Ctl_GrayPage', 'Ctl_SetGray', 'Ctl_SetInterrupt', 'Ctl_DirectSetEntries',
             'Ctl_SetDefaultMode']
STS_NAMES = ['Sts_DefaultErr', 'Sts_DefaultErr', 'Sts_GetMode', 'Sts_GetEntries', 'Sts_GetPages',
             'Sts_GetBaseAddr', 'Sts_GetGray', 'Sts_GetInterrupt', 'Sts_GetGamma',
             'Sts_GetDefaultMode', 'Sts_GetCurMode']
TRAPS = {0xa01f: '_DisposePtr', 0xa023: '_DisposHandle', 0xa029: '_HLock', 0xa02a: '_HUnlock',
         0xa055: '_StripAddress', 0xa05d: '_SwapMMUMode', 0xa06e: '_SlotManager',
         0xa075: '_SIntInstall', 0xa076: '_SIntRemove', 0xa080: '_GetVideoDefault',
         0xa081: '_SetVideoDefault', 0xa1ad: '_Gestalt', 0xa346: '_GetOSTrapAddress',
         0xa440: '_ReserveMem,SYS', 0xa51e: '_NewPtrSys', 0xa71e: '_NewPtrSysClear',
         0xa722: '_NewHandle,SYS,CLEAR', 0xa746: '_GetToolBoxTrapAddress', 0xa11e: '_NewPtr',
         0xa31e: '_NewPtr,CLEAR', 0xa122: '_NewHandle', 0xa322: '_NewHandle,CLEAR',
         0xa522: '_NewHandle,SYS', 0xa02e: '_BlockMove', 0xa9ff: '_Debugger'}
SLOTSEL = {0x00: 'sReadByte', 0x01: 'sReadWord', 0x02: 'sReadLong', 0x03: 'sGetCString',
           0x05: 'sGetBlock', 0x06: 'sFindStruct', 0x07: 'sReadStruct', 0x08: 'sVersion',
           0x09: 'sSetsRsrcState', 0x0a: 'sInsertSRTRec', 0x0b: 'sGetsRsrc', 0x0c: 'sGetTypesRsrc',
           0x10: 'sReadInfo', 0x11: 'sReadPRAMRec', 0x12: 'sPutPRAMRec', 0x13: 'sReadFHeader',
           0x14: 'sNextSRsrc', 0x15: 'sNextTypeSRsrc', 0x16: 'sRsrcInfo', 0x17: 'sDisposePtr',
           0x18: 'sCkCardStat', 0x19: 'sReadDrvrName', 0x1a: 'sFindSRTRec', 0x1b: 'sFindDevBase',
           0x1c: 'sFindBigDevBase', 0x1d: 'sGetsRsrcPtr', 0x2d: 'sGetDriver', 0x31: 'sDeleteSRTRec'}

# ------------------------------------------------------------- ROM access --
d = b''
def u8(a): return d[a]
def u16(a): return int.from_bytes(d[a:a + 2], 'big')
def u32(a): return int.from_bytes(d[a:a + 4], 'big')
def s16(a): return struct.unpack('>h', d[a:a + 2])[0]
def off24(a):
    v = int.from_bytes(d[a + 1:a + 4], 'big')
    return a + (v - 0x1000000 if v & 0x800000 else v)
def raw24(a): return int.from_bytes(d[a + 1:a + 4], 'big')
def dirent(a):
    out = []
    while d[a] != 0xff:
        out.append((d[a], a, off24(a), raw24(a)))
        a += 4
    return out
def cstr(a):
    return d[a:d.index(b'\0', a)].decode('mac_roman')

md = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_BIG_ENDIAN | capstone.CS_MODE_M68K_020)
md.detail = True

def dis1(a, end):
    w = u16(a)
    if w >> 12 == 0xA:
        return ('trap', a, 2, 'dc.w', '$%04x' % w, None)
    try:
        i = next(md.disasm(d[a:min(a + 12, end)], a))
    except StopIteration:
        return None
    return ('ins', a, i.size, i.mnemonic, i.op_str, i)

RE_PC = re.compile(r'\$([0-9a-f]+)\(pc')
RE_TGT = re.compile(r'\$([0-9a-f]+)$')

# ------------------------------------------------------- 1.0 reference --
REF_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'extracted-source')
REF_CODE = re.compile(r'^  ([0-9a-f]{6}):  ((?:[0-9a-f]{2} )+)\s*(\S+)\s*(.*)$')
REF_LABEL = re.compile(r'^([A-Za-z_]\w*):')
GENERIC = re.compile(r'^(L|sub_|D_)[0-9a-f]+$')
NOTE10 = re.compile(r"1\.0: [\w']+(?: [\w']+)* \$[0-9A-F]{4}")   # a NOTES text naming the 1.0 routine
TRAPWORD = re.compile(r'^\$a[0-9a-f]{3}$')

def parse_ref(path):
    """the 1.0 listing as records: addr, mn, ops, comment, blocks (the '*'
    lines before it), label.  Of the text before the first instruction only
    the last routine header box is kept (the file's own header is 1.0's)."""
    recs, pend, label, first = [], [], None, True
    for ln in open(path, encoding='utf-8'):
        ln = ln.rstrip('\n')
        if ln.startswith('*'):
            pend.append(ln)
            continue
        m = REF_LABEL.match(ln)
        if m:
            label = m.group(1)
            continue
        m = REF_CODE.match(ln)
        if not m:
            continue
        rest = m.group(4)
        k = rest.find(' ;')
        ops, c = (rest[:k].strip(), rest[k + 2:].strip()) if k >= 0 else (rest.strip(), '')
        if first:
            box = [i for i, x in enumerate(pend) if x.startswith('* ====')]
            pend = pend[box[-2]:] if len(box) >= 4 else []
            first = False
        recs.append(dict(addr=int(m.group(1), 16), mn=m.group(3), ops=ops, comment=c,
                         blocks=pend, label=label))
        pend, label = [], None
    return recs

BRANCH = re.compile(r'^(bra|bsr|b(?:hi|ls|cc|cs|ne|eq|vc|vs|pl|mi|ge|lt|gt|le|hs|lo)|db\w+)(\.[bwls])?$')
def ikey(mn, ops):
    """instruction text with branch / PC-relative targets and branch sizes dropped"""
    ops = re.sub(r'\$[0-9a-f]+\(pc', '(pc', ops)
    m = BRANCH.match(mn)
    if m:
        mn, ops = m.group(1), re.sub(r'\$[0-9a-f]+$', 'T', ops)
    return mn + ' ' + ops
def ibase(mn):
    m = BRANCH.match(mn)
    return 'b' if m else mn.split('.')[0]

def ref_tags(refs):
    """immediate -> the 1.0 listings' register tag (first part of the comment)"""
    seen = {}
    for r in refs:
        m = re.search(r'#\$([0-9a-f]{7,8})\b', r['ops'])
        if m and r['comment'] and not r['comment'].startswith('->'):
            t = r['comment'].split('  ')[0]
            seen.setdefault(int(m.group(1), 16), {}).setdefault(t, 0)
            seen[int(m.group(1), 16)][t] += 1
    return {v: max(ts, key=ts.get) for v, ts in seen.items()}
TAGS = {}
def regtag(ops):
    m = re.search(r'#\$([0-9a-f]{7,8})\b', ops)
    if not m:
        return ''
    v = int(m.group(1), 16)
    if v in TAGS:
        return TAGS[v]
    if 0x4000000 <= v < 0x4000100:
        return 'MFB reg +$%02x' % (v & 0xff)
    if 0x4400000 <= v < 0x4400100:
        return 'timing reg %d' % ((v & 0xff) // 4) if v & 3 == 0 and v & 0xff < 0x40 else 'timing bank +$%02x' % (v & 0xff)
    if 0xc007300 <= v < 0xc007320:
        return 'MFB/Am29000 param block +$%x' % (v - 0xc007300)
    return ''

AMAP = {}            # 1.0 instruction address -> this ROM's, all three files
ADDR = re.compile(r"(?<![0-9A-Za-z#$])\$([0-9A-Fa-f]{4})(?![0-9A-Fa-f])")
def xlate(text):
    def f(m):
        v = int(m.group(1), 16)
        if v in AMAP:
            return '$%04X' % AMAP[v]
        if 0x2098 <= v < 0x7800:
            return m.group(0) + ' (1.0)'
        return m.group(0)
    return ADDR.sub(f, text)

def strip_ref(c):
    return re.sub(r'^(->\s*\S+\s*)+', '', c).strip()

# ---------------------------------------------------------- disassembler --
class Region:
    def __init__(self, name, start, end, seeds, title):
        self.name, self.start, self.end, self.title = name, start, end, title
        self.ins = {}            # addr -> tuple from dis1
        self.labels = {}         # addr -> label
        self.lcomment = {}       # addr -> label comment
        self.icomment = {}       # addr -> extra comment
        self.tables = {}         # table addr -> [(entry addr, target)]
        self.datarefs = set()
        self.calls = set()
        self.special = {}        # addr -> (size, [lines]) emitted verbatim
        self.refs = {}           # target -> first referencing instruction
        self.bcomment = {}       # addr -> block comment lines
        self.match = {}          # addr -> ('eq' | 'pair', 1.0 record)
        self.new = set()         # instructions without 1.0 counterpart
        self.stats = None
        self.tail = []
        self.oldlabel = {}
        self.dels = []
        self.dmap = {}
        self.walk(seeds)
        for a in seeds:
            self.labels.setdefault(a, 'sub_%x' % a)
        extra = [a for a in EXTRA_SEEDS if self.inside(a) and a not in self.ins]
        if extra:
            self.walk(extra)
            for a in extra:
                self.labels.setdefault(a, 'sub_%x' % a)
                how = ('only referenced by the instruction at $%04X' % self.refs[a]) if a in self.refs \
                    else 'no reference in this code'
                self.lcomment[a] = 'not reached from the entry points (%s)' % how

    def inside(self, a): return self.start <= a < self.end

    def walk(self, seeds):
        todo = list(seeds)
        while todo:
            a = todo.pop()
            while self.inside(a) and a not in self.ins:
                r = dis1(a, self.end)
                if r is None:
                    break
                self.ins[a] = r
                kind, _, size, mn, ops, i = r
                nxt = a + size
                if kind == 'trap':
                    a = nxt
                    continue
                isbr = any(o.type == capstone.m68k.M68K_OP_BR_DISP for o in i.operands)
                mpc = RE_PC.search(ops)
                if isbr or mpc:
                    t = int((RE_TGT.search(ops) if isbr else mpc).group(1), 16)
                    self.refs.setdefault(t, a)
                if isbr:
                    t = int(RE_TGT.search(ops).group(1), 16)
                    if mn.startswith('bsr'):
                        self.calls.add(t)
                    elif not mn.startswith('bra'):
                        self.labels.setdefault(t, 'L%x' % t)
                    else:
                        self.labels.setdefault(t, 'L%x' % t)
                    todo.append(t)
                    if mn.startswith('bra'):
                        break
                    a = nxt
                    continue
                m = RE_PC.search(ops)
                if mn in ('jsr', 'jmp') and m:
                    t = int(m.group(1), 16)
                    if '(pc, ' in ops:              # jump table
                        self.jumptable(t, todo)
                        break
                    if mn == 'jsr':
                        self.calls.add(t)
                        todo.append(t)
                    else:
                        self.labels.setdefault(t, 'L%x' % t)
                        todo.append(t)
                        break
                elif m:
                    t = int(m.group(1), 16)
                    if '(pc, ' not in ops:
                        self.datarefs.add(t)
                if mn in ('rts', 'rte', 'rtd', 'rtr', 'jmp'):
                    break
                a = nxt
        # unify labels
        for t in self.calls:
            self.labels[t] = 'sub_%x' % t
        for t in self.datarefs:
            if t not in self.ins and t not in self.labels:
                self.labels[t] = 'D_%x' % t

    def align(self, refs):
        """pair this ROM's instructions with the 1.0 listing's (see the top).
        A first pass aligns the whole file; then each longer run left over on
        either side is aligned with its best partner run (moved code)."""
        new = sorted(self.ins)
        old = [r for r in refs if not r['mn'].startswith('dc.') or TRAPWORD.match(r['ops'])]
        kn = [ikey(self.ins[a][3], self.ins[a][4]) for a in new]
        ko = [ikey(r['mn'], r['ops']) for r in old]
        bn = [ibase(self.ins[a][3]) for a in new]
        bo = [ibase(r['mn']) for r in old]
        on = {}                  # 1.0 index -> (kind, this ROM's index)

        def run_align(I, J):
            sm = difflib.SequenceMatcher(None, [ko[i] for i in I], [kn[j] for j in J], autojunk=False)
            for op, i1, i2, j1, j2 in sm.get_opcodes():
                if op == 'equal':
                    for i, j in zip(I[i1:i2], J[j1:j2]):
                        on[i] = ('eq', j)
                    continue
                I2, J2 = I[i1:i2], J[j1:j2]
                if len(I2) > 8 or len(J2) > 8:
                    continue     # a rewritten stretch: no pairing by kind
                sm2 = difflib.SequenceMatcher(None, [bo[i] for i in I2], [bn[j] for j in J2], autojunk=False)
                for op2, p1, p2, q1, q2 in sm2.get_opcodes():
                    if op2 == 'equal' or (op2 == 'replace' and len(I2) == len(J2) == 1):
                        for i, j in zip(I2[p1:p2], J2[q1:q2]):
                            on[i] = ('pair', j)

        def runs(idx):
            out = []
            for x in idx:
                if out and out[-1][-1] == x - 1:
                    out[-1].append(x)
                else:
                    out.append([x])
            return out

        run_align(list(range(len(old))), list(range(len(new))))
        for _ in range(4):
            used = {j for _, j in on.values()}
            nr = [r for r in runs([j for j in range(len(new)) if j not in used]) if len(r) >= 6]
            orr = [r for r in runs([i for i in range(len(old)) if i not in on]) if len(r) >= 6]
            moved = False
            for J in nr:
                best, bi = 0, None
                for I in orr:
                    mb = difflib.SequenceMatcher(None, [ko[i] for i in I], [kn[j] for j in J],
                                                 autojunk=False).get_matching_blocks()
                    m = sum(x.size for x in mb)
                    # a move: a run of 4 or more identical instructions and
                    # 60 % of the shorter side identical
                    if max(x.size for x in mb) >= 4 and m >= 0.6 * min(len(I), len(J)) and m > best:
                        best, bi = m, I
                if bi is not None:
                    run_align(bi, J)
                    orr.remove(bi)
                    moved = True
            if not moved:
                break
        used = {j for _, j in on.values()}
        for i, (k, j) in on.items():
            self.match[new[j]] = (k, old[i])
            AMAP[old[i]['addr']] = new[j]
        # data reached by PC-relative operands of matched instructions
        refdata = {r['addr']: r for r in refs if r['mn'].startswith('dc.')}
        self.dmap = {}
        for a, (k, r) in self.match.items():
            mn_, mo = RE_PC.search(self.ins[a][4]), RE_PC.search(r['ops'])
            if mn_ and mo:
                tn, to = int(mn_.group(1), 16), int(mo.group(1), 16)
                if tn not in self.ins and tn in self.labels and to in refdata:
                    self.dmap.setdefault(tn, refdata[to])
                    AMAP.setdefault(to, tn)
        self.new = {new[j] for j in range(len(new)) if j not in used}
        self.dels = []
        for I in runs([i for i in range(len(old)) if i not in on]):
            nxt = next((new[on[i][1]] for i in range(I[-1] + 1, len(old)) if i in on), None)
            self.dels.append((nxt, [old[i] for i in I]))
        eq = sum(1 for k, _ in on.values() if k == 'eq')
        self.stats = (len(new), eq, len(on) - eq, len(self.new), len(old) - len(on), len(old))

    def ref_names(self):
        """1.0 labels and block comments onto the matched instructions; this
        runs after all three files are aligned (AMAP complete)"""
        used = set(self.labels.values())
        self.oldlabel = {}
        for nxt, rs in self.dels:
            what = ('; '.join('%s %s' % (r['mn'], r['ops']) for r in rs) if len(rs) <= 3
                    else '%d instructions' % len(rs))
            ls = ['* (1.0 $%04X%s: %s; no counterpart here%s)'
                  % (rs[0]['addr'], '-$%04X' % rs[-1]['addr'] if len(rs) > 1 else '', what,
                     ''.join('; 1.0 label %s' % r['label'] for r in rs if r['label'] and not GENERIC.match(r['label'])))]
            if nxt is None:
                self.tail = ls
            else:
                self.bcomment.setdefault(nxt, []).extend(ls)
        order = sorted(self.ins)
        pos = {x: n for n, x in enumerate(order)}
        for a0 in sorted(self.match):
            k, r = self.match[a0]
            a = a0
            if (r['label'] or r['blocks']) and a not in self.labels:
                # a routine whose first instructions are new: 1.0's header
                # and label go to this ROM's label up to 3 instructions back
                n = pos[a]
                for b in order[max(0, n - 3):n][::-1]:
                    if b not in self.new or self.nextins(b) != order[pos[b] + 1]:
                        break
                    if b in self.labels:
                        a = b
                        break
            if isinstance(BLOCKS.get(a), tuple):
                continue         # hand-written block replaces 1.0's
            if r['blocks']:
                self.bcomment.setdefault(a, []).extend(xlate(x) for x in r['blocks'])
            if a in self.labels and a not in self.oldlabel:
                self.oldlabel[a] = (r['label'], r['addr'])
                nm = r['label']
                if nm and not GENERIC.match(nm) and GENERIC.match(self.labels[a]) and a not in NOTES:
                    if nm in used:
                        n = 2
                        while '%s_%d' % (nm, n) in used:
                            n += 1
                        nm = '%s_%d' % (nm, n)
                    self.labels[a] = nm
                    used.add(nm)
        for tn, r in self.dmap.items():
            if isinstance(BLOCKS.get(tn), tuple):
                continue
            if r['blocks']:
                self.bcomment.setdefault(tn, []).extend(xlate(x) for x in r['blocks'])
            self.oldlabel[tn] = (r['label'], r['addr'])
            nm = r['label']
            if nm and not GENERIC.match(nm) and GENERIC.match(self.labels[tn]) and tn not in NOTES:
                nm = re.sub(r'_%x$' % r['addr'], '_%x' % tn, nm)
                if nm in used:
                    nm = nm + '_%x' % tn
                self.labels[tn] = nm
                used.add(nm)
        # runs of new instructions
        run = []
        for a in sorted(self.ins) + [None]:
            if a is not None and a in self.new and (not run or self.nextins(run[-1]) == a):
                run.append(a)
                continue
            if len(run) >= 3:
                self.bcomment.setdefault(run[0], []).append(
                    '* (not in 1.0: %d instructions $%04X-$%04X)' % (len(run), run[0], run[-1]))
            elif run:
                for x in run:
                    self.icomment[x] = (self.icomment[x] + '  ' if x in self.icomment else '') + '(not in 1.0)'
            run = [a] if a is not None and a in self.new else []

    def nextins(self, a):
        return a + self.ins[a][2]

    def jumptable(self, T, todo):
        ents, lim, k = [], self.end, 0
        while T + 2 * k < lim:
            t = T + s16(T + 2 * k)
            if not self.inside(t) or t & 1 or t <= T + 2 * k:
                break
            ents.append((T + 2 * k, t))
            lim = min(lim, t)
            k += 1
        self.tables[T] = ents
        self.labels.setdefault(T, 'JumpTable_%x' % T)
        for _, t in ents:
            self.labels.setdefault(t, 'L%x' % t)
            todo.append(t)

    def name_table(self, T, names, prefix):
        for k, (ea, t) in enumerate(self.tables.get(T, [])):
            n = names[k] if k < len(names) else '%s%d' % (prefix, k)
            if self.labels.get(t, '').startswith(('L', 'sub_')):
                self.labels[t] = n
            self.icomment[ea] = 'csCode %d -> %s' % (k, self.labels[t])

    def comment_for(self, a, r):
        kind, _, size, mn, ops, i = r
        c = []
        k, ref = self.match.get(a, (None, None))
        carried = xlate(strip_ref(ref['comment'])) if ref else ''
        if kind == 'trap':
            w = u16(a)
            nm = TRAPS.get(w, 'A-trap')
            if w == 0xa06e:
                p = self.prev(a)
                if p and p[3] == 'moveq' and p[4].endswith(', d0'):
                    sel = int(p[4].split(',')[0][2:], 16)
                    nm += ' selector=%s' % SLOTSEL.get(sel, '$%x' % sel)
            if k == 'eq' and carried.startswith(nm):
                nm, carried = carried, ''
            elif k == 'eq' and carried.startswith(TRAPS.get(w, '-')):
                carried = carried.split('  ', 1)[1] if '  ' in carried else ''
            if w == 0xa06e and 'selector=' in nm and any(
                    re.search(r'\b%s\b' % v, carried) for v in SLOTSEL.values() if v not in nm):
                carried = ''     # 1.0's text names another selector
            c.append(nm)
        else:
            m = RE_TGT.search(ops)
            if any(o.type == capstone.m68k.M68K_OP_BR_DISP for o in i.operands) and m:
                t = int(m.group(1), 16)
                c.append('-> ' + self.labels.get(t, '$%x' % t))
            else:
                m = RE_PC.search(ops)
                if m:
                    t = int(m.group(1), 16)
                    if t in self.labels:
                        c.append('-> ' + self.labels[t])
        if k == 'eq':
            if carried and FIELDS:
                m = re.search(r'(?<![\w$])\$([0-9a-f]+)\(a3\)', ops)
                if m and int(m.group(1), 16) in FIELDS:
                    carried = re.sub(r'\[\w+', '[' + FIELDS[int(m.group(1), 16)], carried, count=1)
            if carried:
                c.append(carried)
        else:
            if k == 'pair':
                c.append('1.0: %s %s%s' % (ref['mn'], ref['ops'], (' ; ' + carried) if carried else ''))
            t = regtag(ops) if kind == 'ins' else ''
            if t and not (k == 'pair' and carried.startswith(t)):
                c.insert(len(c) - (k == 'pair'), t)
        if a in self.icomment:
            c.append(self.icomment[a])
        if a in LINES:
            if LINES[a].startswith('='):
                c = [x for x in c[:1] if x.startswith('-> ')] + [LINES[a][1:].strip()]
            else:
                c.append(LINES[a])
        return '  ; ' + '  '.join(c) if c else ''

    def prev(self, a):
        for k in (2, 4, 6):
            r = self.ins.get(a - k)
            if r and r[2] == k:
                return r
        return None

    def render(self, header, extra_data=None):
        out = list(header)
        # coverage: code bytes, tables
        cover = {}
        for a, r in self.ins.items():
            cover[a] = ('ins', r[2])
        for T, ents in self.tables.items():
            for ea, t in ents:
                cover[ea] = ('tab', 2)
        a = self.start
        lab = self.labels
        while a < self.end:
            out.extend(self.bcomment.get(a, []))
            out.extend(['* ' + x if x else '*' for x in (BLOCKS.get(a, ()) if self.inside(a) else ())])
            if a in lab:
                notes = NOTES[a][1] if a in NOTES else ''
                if notes:
                    out.append('* ' + notes)
                if a in self.lcomment and self.lcomment[a] not in notes:
                    out.append('* ' + self.lcomment[a])
                ol = self.oldlabel.get(a)
                tag = ''
                if ol:
                    o = '%s $%04X' % (ol[0], ol[1]) if ol[0] else '$%04X' % ol[1]
                    if GENERIC.match(lab[a]) and lab[a].startswith('L'):
                        tag = '%s; 1.0: %s' % (' ' * max(1, 24 - len(lab[a])), o)
                    elif not NOTE10.search(notes):
                        out.append('* 1.0: ' + o)
                    elif ('1.0: ' + o) not in notes and not ol[0] is None:
                        print('note: %s $%04X: NOTES say %r, alignment says 1.0: %s' % (lab[a], a, notes, o))
                out.append(lab[a] + ':' + tag)
            if a in self.special:
                size, ls = self.special[a]
                out.extend(ls)
                a += size
                continue
            if a in cover and cover[a][0] == 'ins':
                r = self.ins[a]
                size = r[2]
                hb = ' '.join('%02x' % x for x in d[a:a + size])
                line = '  %06x:  %-20s %-8s %s' % (a, hb, r[3], r[4])
                out.append((line.rstrip() + self.comment_for(a, r)))
                a += size
                continue
            if a in cover and cover[a][0] == 'tab':
                ea, t = a, a + 0
                T = max(x for x in self.tables if x <= a)
                t = T + s16(a)
                out.append('  %06x:  %-20s %-8s $%04X  ; %s' % (a, '%02x %02x' % (d[a], d[a + 1]), 'dc.w', u16(a), self.icomment.get(a, '-> ' + lab.get(t, '$%x' % t))))
                a += 2
                continue
            # data run up to next covered byte / label
            b = a + 1
            while b < self.end and b not in cover and b not in lab and b not in self.special \
                    and b not in BLOCKS and b not in LINES and b - a < 8:
                b += 1
            out.extend(datalines(a, b, extra_data))
            a = b
        out.extend(self.tail)
        return out

def datalines(a, b, extra=None):
    chunk = d[a:b]
    hb = ' '.join('%02x' % x for x in chunk)
    asc = ''.join(chr(x) if 32 <= x < 127 else '.' for x in chunk)
    vals = ','.join('$%02X' % x for x in chunk)
    return ['  %06x:  %-20s %-8s %s  ; %s%s' % (a, hb, 'dc.b', vals, asc, ('  ' + LINES[a]) if a in LINES else '')]

# ------------------------------------------------------------ sResources --
SRSRC_IDS = {1: 'sRsrcType', 2: 'sRsrcName', 3: 'sRsrcIcon', 4: 'sRsrcDrvrDir', 5: 'sRsrcLoadDir',
             6: 'sRsrcBootRec', 7: 'sRsrcFlags', 8: 'sRsrcHWDevId', 10: 'MinorBaseOS',
             11: 'MinorLength', 12: 'MajorBaseOS', 13: 'MajorLength', 15: 'sRsrccicn',
             16: 'sRsrcicl8', 17: 'sRsrcicl4', 0x40: 'sGammaDir', 0x41: 'sRsrcVidNames'}
BOARD_IDS = {1: 'sRsrcType', 2: 'sRsrcName', 0x20: 'BoardId', 0x21: 'PRAMInitData',
             0x22: 'PrimaryInit', 0x23: 'TimeOutConst', 0x24: 'VendorInfo', 0x25: 'BoardFlags',
             0x26: 'SecondaryInit'}
VENDOR = {1: 'VendorId', 2: 'SerialNum', 3: 'RevLevel', 4: 'PartNum', 5: 'Date'}
IMMEDIATE = {7, 8, 0x20}
MONITOR = ['PAL 640', 'Portrait', '12"', 'Two-Page', 'NTSC 512', '16" Color', '13"', '21" Color']
DEPTHS = [1, 2, 4, 8, 16, 32]

def clock(b):
    nib = {x >> 4: x & 15 for x in b}
    N = nib[0] | nib[1] << 4 | nib[2] << 8 | nib[3] << 12
    R = nib[4] | nib[5] << 4 | nib[6] << 8
    P = nib[9]
    return N, R, P, 20.0 * N / R / (1 << P)

def fmtclock(a):
    b = d[a:a + 16]
    N, R, P, f = clock(b)
    return '%s   N=%d R=%d P=%d  PCLK=%.3f MHz' % (' '.join('%02x' % x for x in b), N, R, P, f)

def sresources(path):
    L = []
    fb = len(d) - 20
    top = off24(fb)          # fhDirOffset is a 24-bit offset in the low 3 bytes
    flen, crc = u32(fb + 4), u32(fb + 8)
    L += ['sResources of the 8*24 GC %s (%s)' % (PROFILE['what'], PROFILE['desc']),
          'Written by control-panel/rom11_dasm.py from the ROM image; decoded, not annotated.',
          'Offsets are ROM byte offsets (ByteLanes $E1: one ROM byte per NuBus long).',
          'Video sRsrc id bits and the monitor names: HOST_CARD_PROTOCOL.md section 10.10.',
          '', '== Format block ($%04X)' % fb,
          '  DirectoryOffset  $%06X -> directory at $%04X' % (raw24(fb), top),
          '  Length           $%08X' % flen,
          '  CRC              $%08X' % crc,
          '  RevisionLevel    %d' % d[fb + 12], '  Format           %d' % d[fb + 13],
          '  TestPattern      $%08X' % u32(fb + 14), '  Reserved         $%02X' % d[fb + 18],
          '  ByteLanes        $%02X' % d[fb + 19], '']
    top_ents = dirent(top)
    L.append('== sResource directory ($%04X, %d entries)' % (top, len(top_ents)))
    for i, ea, t, raw in top_ents:
        nm = ''
        for j, _, u, _ in dirent(t):
            if j == 2: nm = cstr(u)
        L.append('  $%02X -> $%04X  %s' % (i, t, nm))
    L.append('')
    # board
    i, ea, board, raw = top_ents[0]
    L.append('== Board sRsrc $%02X ($%04X)' % (i, board))
    timing_dir = None
    for j, ea, u, raw in dirent(board):
        n = BOARD_IDS.get(j, 'vendor-specific')
        if j == 1:
            v = d[u:u + 8]
            L.append('  $%02X %-16s $%04X  cat %d type %d DrSW %d DrHW %d' % ((j, n, u) + struct.unpack('>4H', v)))
        elif j == 2:
            L.append("  $%02X %-16s $%04X  '%s'" % (j, n, u, cstr(u)))
        elif j in IMMEDIATE:
            L.append('  $%02X %-16s immediate $%06X' % (j, n, raw))
        elif j in (0x22, 0x26):
            ln, rev, cpu = u32(u), d[u + 4], d[u + 5]
            code = u + 8 + u32(u + 8)
            L.append('  $%02X %-16s $%04X  sExecBlock len $%X rev %d cpu %d, code at $%04X (%s.s)'
                     % (j, n, u, ln, rev, cpu, code, n))
        elif j == 0x24:
            L.append('  $%02X %-16s $%04X' % (j, n, u))
            for k, _, uu, _ in dirent(u):
                L.append("        %-10s '%s'" % (VENDOR.get(k, '$%02X' % k), cstr(uu)))
        elif j == 0x41:
            L.append('  $%02X %-16s $%04X  monitor-name records (sBlock: length, $02, monitor code, name)' % (j, 'vendor: names', u))
            for k, _, uu, _ in dirent(u):
                L.append("        $%02X -> $%04X  len $%02X  $%02X code %2d  '%s'"
                         % (k, uu, u32(uu), d[uu + 4], d[uu + 5], cstr(uu + 6)))
        elif j == 0x7e:
            timing_dir = u
            L.append('  $%02X %-16s $%04X  timing sBlocks, one per video sRsrc id (decoded below)' % (j, 'vendor: timing', u))
        else:
            L.append('  $%02X %-16s offset $%06X -> $%04X, bytes there: %s' % (j, n, raw, u, d[u:u + 8].hex(' ')))
    L.append('')
    # video sRsrcs
    seenvp = {}
    L.append('== Video sRsrcs')
    L.append('  id bits: ' + PROFILE['idbits'])
    drvr_dir = None
    for i, ea, t, raw in top_ents[1:]:
        ents = dirent(t)
        bits = PROFILE['bits'](i)
        L.append('')
        L.append('-- sRsrc $%02X ($%04X)  [%s]' % (i, t, bits))
        for j, ea2, u, raw2 in ents:
            n = SRSRC_IDS.get(j, 'mode $%02X' % j if j >= 0x80 else 'id $%02X' % j)
            if j == 1:
                L.append('   $%02X %-13s cat %d type %d DrSW %d DrHW $%X' % ((j, n) + struct.unpack('>4H', d[u:u + 8])))
            elif j == 2:
                L.append("   $%02X %-13s '%s'" % (j, n, cstr(u)))
            elif j == 4:
                drvr_dir = u
                L.append('   $%02X %-13s $%04X' % (j, n, u))
            elif j in IMMEDIATE:
                L.append('   $%02X %-13s $%X' % (j, n, raw2))
            elif j in (10, 11, 12, 13):
                L.append('   $%02X %-13s $%04X -> $%08X' % (j, n, u, u32(u)))
            elif j == 0x40:
                g = ['$%02X:%s' % (k, repr(cstr(uu + 6))) for k, _, uu, _ in dirent(u)]
                L.append('   $%02X %-13s $%04X  %s' % (j, n, u, ', '.join(g)))
            elif j >= 0x80:
                md_ = {k: (uu, rr) for k, _, uu, rr in dirent(u)}
                vp = md_[1][0]
                (ln, base, rb, top_, lft, bot, rgt, ver, pkt, pks, hr, vr, pxt, psz, cc, cs,
                 pl) = struct.unpack('>IIHhhhhhhIIIhhhhI', d[vp:vp + 46])
                pages = md_.get(3, (0, 0))[1] & 0xffff
                dev = md_.get(4, (0, 0))[1] & 0xffff
                L.append('   $%02X %-13s $%04X  pages %d devType %d  VPBlock $%04X: base $%X rowBytes %d '
                         'bounds (%d,%d,%d,%d) %dx%d  %d bpp (type %d, %d x %d)  res %g/%g dpi%s'
                         % (j, n, u, pages, dev, vp, base, rb, top_, lft, bot, rgt, rgt - lft, bot - top_,
                            psz, pxt, cc, cs, hr / 65536, vr / 65536,
                            '' if ln == 0x2e else ' (len $%X)' % ln))
            else:
                L.append('   $%02X %-13s $%04X' % (j, n, u))
    L.append('')
    if drvr_dir is not None:
        for j, _, u, _ in dirent(drvr_dir):
            L.append('== Driver directory $%04X: $%02X -> $%04X  DRVR sBlock length $%X (VideoDriver.s)'
                     % (drvr_dir, j, u, u32(u)))
    L.append('')
    if timing_dir is None:
        return L
    # timing sBlocks
    L.append('== Board id $7E: timing sBlocks')
    L.append('  header: length, pages (12 bytes: 6 for 32-bit, 6 for 24-bit addressing), 6 rowBytes,')
    L.append('  vRes, 16 DP8531 clock writes (byte = register<<4 | nibble; N = nibbles 0-3,')
    L.append('  R = 4-6, P = 9; PCLK = 20 MHz * N / R / 2^P); then one 40-byte record per depth')
    L.append('  (1, 2, 4, 8, 16, 32 bpp), with 6 more bytes after the first (its 16th timing word,')
    L.append('  then PrimaryInit\'s gray fill: rows - 1, longs per row - 1); TV blocks end with a')
    L.append('  second clock (direct modes).  Record: L0 (RAMDAC mode in the high byte), L1 (reg $7C),')
    L.append('  L2 (reg $04, 8 bits), L3 (reg $00, 20 bits), L4 (reg $A0, 12 bits), 15 timing words.')
    users = {}
    for k, _, u, _ in dirent(timing_dir):
        users.setdefault(u, []).append(k)
    for t in sorted(users):
        ln = u32(t)
        ids = users[t]
        names = sorted({cstr(uu + 6) for k, _, uu, _ in dirent(board_entry(board, 0x41)) if k in ids})
        L.append('')
        L.append('-- $%04X  len $%X  used by %s  (%s)' % (t, ln, ' '.join('$%02X' % x for x in ids), '; '.join(names)))
        L.append('   pages  %s' % d[t + 4:t + 16].hex(' '))
        L.append('   rowBytes %s   vRes %d' % (' '.join(str(x) for x in struct.unpack('>6H', d[t + 16:t + 28])), u16(t + 28)))
        L.append('   clock  ' + fmtclock(t + 30))
        a, k = t + 46, 0
        while a + 40 <= t + ln:
            if t + ln - a == 16:
                break
            w = struct.unpack('>5H', d[a:a + 10])
            r = struct.unpack('>15H', d[a + 10:a + 40])
            L.append('   %2d bpp L0 $%04X L1 $%X L2 $%02X L3 $%04X L4 $%03X  timing %s'
                     % ((DEPTHS[k],) + w + (' '.join('%03x' % x for x in r),)))
            a += 40
            if k == 0:
                L.append('          +6 bytes after record 0: reg 15 $%X, gray fill rows-1 $%X, longs-1 $%X' % struct.unpack('>3H', d[a:a + 6]))
                a += 6
            k += 1
        if t + ln - a == 16:
            L.append('   clock2 ' + fmtclock(a))
            a += 16
        if a != t + ln:
            L.append('   (%d bytes left over)' % (t + ln - a))
    return L

def board_entry(board, ident):
    for j, _, u, _ in dirent(board):
        if j == ident:
            return u

def apply_notes(R):
    for a, (nm, c) in NOTES.items():
        if R.inside(a):
            if a in R.ins or a in R.labels:
                R.labels[a] = nm
            else:
                print('warning: NOTES $%04X (%s) is not an instruction or label' % (a, nm))

# --------------------------------------------------------------- headers --
PROFILE = {}
def header(title, lines):
    h = ['* ' + '=' * 74,
         '*  %s' % title,
         '*  Macintosh Display Card 8*24 GC  --  %s' % PROFILE['what'],
         '*  (%s).' % PROFILE['desc'],
         '*  Generated by control-panel/rom11_dasm.py: capstone 5 (68020), recursive',
         '*  descent from the entry points, branches, bsr/jsr and jump tables; bytes not',
         '*  reached as code are listed as dc.b.  Byte columns are the ROM bytes.',
         '*  Comments: aligned with the 1.0 listing (../%s.s, ROM 341-0812), whose' % title.split()[0],
         '*  comments and block comments are carried over to identical instructions;',
         '*  "1.0: insn" shows the 1.0 instruction a changed one replaces, "not in 1.0"',
         '*  marks code without counterpart, "1.0: name $addr" a routine\'s 1.0 address.',
         '*  Addresses in carried text are this ROM\'s, or 1.0\'s where marked "(1.0)".',
         '*  The comments on code new in %s are hand-written (rom11_dasm.py BLOCKS/LINES).' % PROFILE['short'],
         '* ' + '=' * 74, '*']
    return h + ['*  ' + x for x in lines] + ['*']

def sense_bits_11(i):
    return '%s%s%s%s%s' % (MONITOR[i & 7], ' +TVsize' if i & 8 else '', ' bank24' if i & 0x10 else '',
                           ' 16bpp' if i & 0x20 else '', ' unconv' if i & 0x40 else '')
def sense_bits_10(i):
    return '%s%s%s' % (MONITOR[i & 7], ' +TVsize' if i & 8 else '', ' bank B' if i & 0x10 else '')

PROFILES = {
    '1.1': dict(short='1.1', what='later declaration ROM 341-0266',
                desc='"MDC 8*24 GC 1.1", 16-Sep-91, 64 KB, data $0000-$5141',
                notes=NOTES_11, seeds=SEEDS_11, blocks=BLOCKS_11, lines=LINES_11,
                bits=sense_bits_11,
                idbits='2-0 monitor, 3 other TV size, 4 24-bit bank, 5 16 bpp, 6 unconvolved TV (10.10)'),
    '1.0a16': dict(short='1.0a16', what='prerelease declaration ROM 1.0a16',
                   desc="RevLevel '100a16 2729344499' = 27 June 1990, PartNum '341-0812', 32 KB",
                   notes=NOTES_A16, seeds=SEEDS_A16, blocks=BLOCKS_A16, lines=LINES_A16,
                   fields=FIELDS_A16,
                   bits=sense_bits_10,
                   idbits="2-0 monitor (code 2 Medium-Res, 6 High-Res), 3 other TV size, 4 bank B (1.0's layout)"),
}

def which_rom(board):
    for j, _, u, _ in dirent(board):
        if j == 0x24:
            for k, _, uu, _ in dirent(u):
                if k == 3:
                    rev = cstr(uu)
                    if rev.endswith('GC 1.1'):
                        return '1.1', rev
                    if rev.startswith('100a16'):
                        return '1.0a16', rev
                    sys.exit('unknown RevLevel %r' % rev)
    sys.exit('no RevLevel')

# ----------------------------------------------------------------- check --
LINE = re.compile(r'^  ([0-9a-f]{6}):  (.*)$')
def listed_bytes(ln):
    """(addr, bytes) of a listing line, or None."""
    m = LINE.match(ln)
    if not m:
        return None
    hb = []
    for tok in m.group(2).split(' '):
        if not re.fullmatch('[0-9a-f]{2}', tok):
            break
        hb.append(tok)
    return int(m.group(1), 16), bytes.fromhex(''.join(hb))

def check(paths, ranges):
    """every listed byte column equals the ROM, and the lines of each file
    cover their range [start, end) without gaps or overlaps"""
    n = bad = 0
    for p, (start, end) in zip(paths, ranges):
        prev = start
        for ln in open(p):
            r = listed_bytes(ln.rstrip('\n'))
            if not r:
                continue
            a, b = r
            n += 1
            if not b or d[a:a + len(b)] != b:
                bad += 1
                print('MISMATCH %s: %s' % (p, ln.rstrip()))
            if a != prev:
                bad += 1
                print('GAP/OVERLAP %s at %06x (expected %06x)' % (p, a, prev))
            prev = a + len(b)
        if prev != end:
            bad += 1
            print('%s ends at %06x, region ends at %06x' % (p, prev, end))
    return n, bad

# ------------------------------------------------------------------ main --
def main():
    global d, NOTES, EXTRA_SEEDS, BLOCKS, LINES, PROFILE, TAGS, FIELDS
    rom, outdir = sys.argv[1], sys.argv[2]
    d = open(rom, 'rb').read()
    os.makedirs(outdir, exist_ok=True)
    fb = len(d) - 20
    top = off24(fb)
    board = dirent(top)[0][2]
    name, rev = which_rom(board)
    PROFILE = PROFILES[name]
    NOTES, EXTRA_SEEDS, BLOCKS, LINES = PROFILE['notes'], PROFILE['seeds'], PROFILE['blocks'], PROFILE['lines']
    FIELDS = PROFILE.get('fields')
    print('ROM %s (RevLevel %r)' % (name, rev))
    refs = {f: parse_ref(os.path.join(REF_DIR, f + '.s')) for f in ('PrimaryInit', 'SecondaryInit', 'VideoDriver')}
    TAGS = ref_tags([r for rs in refs.values() for r in rs])
    pi = board_entry(board, 0x22)
    si = board_entry(board, 0x26)
    pi_code, si_code = pi + 8 + u32(pi + 8), si + 8 + u32(si + 8)
    # driver: from the first video sRsrc's driver directory
    vid = dirent(top)[1][2]
    ddir = [u for j, _, u, _ in dirent(vid) if j == 4][0]
    dblk = dirent(ddir)[0][2]
    dlen = u32(dblk)
    dh = dblk + 4
    drv_entries = [dh + u16(dh + o) for o in (8, 10, 12, 14, 16) if u16(dh + o)]
    ctl, sts = dh + u16(dh + 12), dh + u16(dh + 14)

    regions = [Region('PrimaryInit', pi_code, pi + u32(pi), [pi_code], 'PrimaryInit'),
               Region('SecondaryInit', si_code, si + u32(si), [si_code], 'SecondaryInit'),
               Region('VideoDriver', dblk, dblk + dlen, drv_entries, 'VideoDriver')]
    RV = regions[2]
    for T in sorted(RV.tables):
        if ctl < T < sts:
            RV.labels[T] = 'ControlJumpTable'; RV.name_table(T, CTL_NAMES, 'Ctl_')
        elif T > sts:
            RV.labels[T] = 'StatusJumpTable'; RV.name_table(T, STS_NAMES, 'Sts_')
    for R in regions:
        apply_notes(R)
        R.align(refs[R.name])
    for R in regions:
        R.ref_names()
    for a in sorted(set(LINES) | set(BLOCKS)):
        R = next((R for R in regions if R.inside(a)), None)
        if R is None or (a not in R.ins and any(b < a < b + R.ins[b][2] for b in R.ins)):
            print('warning: LINES/BLOCKS $%04X is not the start of a listed line' % a)

    files, ranges = [], []
    R = regions[0]
    hdr = header('PrimaryInit', [
        'sExecBlock at $%04X (board sRsrc id $22): length $%X, rev %d, cpu %d; code $%04X-$%04X.'
        % (pi, u32(pi), d[pi + 4], d[pi + 5], pi_code, pi + u32(pi)),
        'Entry: A0 = SEBlock (seSlot at +0).'])
    files.append(('PrimaryInit.s', R.render(hdr)))
    ranges.append((R.start, R.end))
    R = regions[1]
    hdr = header('SecondaryInit', [
        'sExecBlock at $%04X (board sRsrc id $26): length $%X, rev %d, cpu %d; code $%04X-$%04X.'
        % (si, u32(si), d[si + 4], d[si + 5], si_code, si + u32(si)),
        'Entry: A0 = SEBlock.'])
    files.append(('SecondaryInit.s', R.render(hdr)))
    ranges.append((R.start, R.end))
    R = RV
    R.labels[dh] = 'DRVRHeader'
    names = ['drvrFlags', 'drvrDelay', 'drvrEMask', 'drvrMenu', 'drvrOpen', 'drvrPrime',
             'drvrCtl', 'drvrStatus', 'drvrClose']
    hdr = header('VideoDriver  (%s)' % d[dh + 19:dh + 19 + d[dh + 18]].decode('mac_roman'), [
        'DRVR sBlock at $%04X (driver directory $%04X, id $02 sMacOS68020), length $%X,'
        % (dblk, ddir, dlen),
        'driver header at $%04X: flags $%04X, Open $%04X, Prime %s, Control $%04X, Status $%04X, Close $%04X.'
        % (dh, u16(dh), dh + u16(dh + 8), '-' if not u16(dh + 10) else '$%04X' % (dh + u16(dh + 10)),
           ctl, sts, dh + u16(dh + 16)),
        'Control/Status dispatch on csCode through the word tables ControlJumpTable /',
        'StatusJumpTable (csCode names as in Video.h; the 1.0 driver has the same calls).'])
    hl = []
    for k in range(9):
        x = dh + 2 * k
        hl.append('  %06x:  %-20s %-8s $%04X  ; %s%s' % (x, '%02x %02x' % (d[x], d[x + 1]), 'dc.w', u16(x), names[k],
                  (' -> %s' % R.labels.get(dh + u16(x), '$%04X' % (dh + u16(x)))) if k >= 4 and u16(x) else ''))
    nl = d[dh + 18]
    x = dh + 18
    hl.append("  %06x:  %-20s %-8s $%02X  ; drvrName length" % (x, '%02x' % nl, 'dc.b', nl))
    R.special[dh] = (19, hl)
    R.special[dblk] = (4, ['  %06x:  %-20s %-8s $%08X  ; sBlock length' % (dblk, d[dblk:dblk + 4].hex(' '), 'dc.l', dlen)])
    files.append(('VideoDriver.s', R.render(hdr)))
    ranges.append((R.start, R.end))
    paths = []
    for fn, ls in files:
        p = os.path.join(outdir, fn)
        open(p, 'w', encoding='utf-8').write('\n'.join(ls) + '\n')
        paths.append(p)
    open(os.path.join(outdir, 'sResources.txt'), 'w', encoding='utf-8').write('\n'.join(sresources(rom)) + '\n')
    for R in regions:
        n, eq, pair, new, gone, nold = R.stats
        subs = sorted(a for a in R.labels if a in R.ins and (a in R.calls or a in NOTES or not R.labels[a].startswith('L')))
        m = [a for a in subs if a in R.oldlabel or (a in NOTES and NOTE10.search(NOTES[a][1]))]
        print('%-13s %4d instructions: %4d as in 1.0, %3d changed, %3d new; %3d of 1.0\'s %4d without counterpart; '
              'routines %d, matched to 1.0 %d%s' % (R.name, n, eq, pair, new, gone, nold, len(subs), len(m),
              (' (unmatched: %s)' % ' '.join('%s' % R.labels[a] for a in subs if a not in m)) if len(m) < len(subs) else ''))
    n, bad = check(paths, ranges)
    print('check: %d listing lines with bytes, %d mismatches/gaps' % (n, bad))
    return 1 if bad else 0

if __name__ == '__main__':
    sys.exit(main())
