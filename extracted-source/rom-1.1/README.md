# Declaration ROM 341-0266 ("MDC 8•24 GC 1.1")

The later 8•24 GC declaration ROM (VendorInfo: '341-0266', 16-Sep-91): a 64 KB
part with data in `$0000`-`$5141` only (format block at `$FFEC`, CRC `$D722B053`,
ByteLanes `$E1`). No new code beyond PrimaryInit, SecondaryInit and the
`.Display_Video_Apple_MDCGC` driver (DRVR sBlock `$2868`, `$12D4` bytes).

| File | Contents |
|------|----------|
| `PrimaryInit.s`, `SecondaryInit.s`, `VideoDriver.s` | recursive-descent 68020 listings (capstone 5), data as `dc.b`/`dc.w`, commented from the 1.0 listings (below) and by hand where 1.1 is new |
| `sResources.txt` | format block, sRsrc directory, board sRsrc (VendorInfo, `$41` names, `$7E` timing), the 56 video sRsrcs with mode lists and VPBlocks, and each `$7E` timing sBlock (pages, rowBytes, vRes, DP8531 N/R/P/PCLK, the 40-byte depth records) |

Regenerate (and check that every listed byte matches the ROM):
`python3 -E -P control-panel/rom11_dasm.py <ROM> extracted-source/rom-1.1`.
The ROM image is not in the repo. It is `Misc/Video cards/Apple Macintosh Display Card 8-24/Dolphin 8-24GC/341-0266_1.1.BIN` in `Mac_ROMs.zip`.

## How the comments are made

`rom11_dasm.py` aligns each listing with the hand-annotated 1.0 listing of
the same part (`../PrimaryInit.s` etc.): a longest-matching-subsequence over
the instruction texts, with branch and PC-relative targets ignored, then a
second pass that pairs left-over runs of moved code. An instruction identical
to its 1.0 counterpart takes over the 1.0 comment and the block comments in
front of it; 1.0 addresses in that text are replaced by this ROM's, or marked
"(1.0)" where the code has no counterpart. Labels at matched instructions take
1.0's name, and every routine label says where it was in 1.0
("1.0: name $addr"; branch labels "; 1.0: L5326"). In a changed stretch an
instruction of the same kind shows the 1.0 instruction it replaces
("1.0: move.l (a0)+, d1"); new code is marked "not in 1.0" and dropped 1.0
code is named in a block comment. The code new in 1.1 has hand-written
comments (`NOTES_11`, `BLOCKS_11`, `LINES_11` in the script): the sense map,
the AC842A probe, the timing load from board id `$7E`, the boot CLUT, the
fallback, SecondaryInit's sibling handling, the driver's flags, the 16 bpp
paths in SetEntries/SetGamma/GrayPage/GetEntries, ChkMode, JMFBSetDepth and
LoadTiming's PCBR0/PCBR1 and clock writes.

Matched to 1.0: 544 of PrimaryInit's 751 instructions are identical, 34 more
paired; SecondaryInit 129 of 145 (+2); the driver 1090 of 1436 (+90). Of the
55 routine labels, 49 have a 1.0 counterpart; the six without one are new in
1.1: `LoadBoardTiming`, `ShiftStreamTail` (1.0 had it inline), `RAMDACProbe`,
`IsMonoCode`, `Chk16bpp`, `Trans5to8` (`DisableSRsrc` and `InsertDisabled` are
1.0 inline code made into subroutines). The script prints these numbers.
Comments carried from 1.0 keep 1.0's reading; where 1.1 changed the code they
are only on the identical instructions, so a block comment can describe a 1.0
stretch whose middle 1.1 rewrote (the hand-written "1.1:" text says what is new).

## Main differences from 1.0 (`HOST_CARD_PROTOCOL.md` section 10.10)

* The per-monitor timing moves out of the code into board sRsrc id `$7E` (one sBlock per monitor). PrimaryInit and VideoOpen read it with sGetBlock, so the driver shrinks from `$2E5A` to `$12D4` bytes.
* There are 56 video sRsrcs `$80`-`$FC`. Bits 2-0 give the monitor, bit 3 the other TV size, bit 4 the 24-bit bank, bit 5 16 bpp and bit 6 unconvolved TV, so the progressive TV timings can now be selected.
* New: the 21" Color (sense 0) and the 16" Color (extended `$2D`), with extended `$30` for PAL. Mode `$84` is 16 bpp when the AC842A probe at `$2598` succeeds, and 32 bpp moves to `$85`.
* Unchanged: the `$44800000` stream, the old monitors' timings and the driver's Control/Status calls.

Found while commenting (from the code and bytes as listed):
* PrimaryInit loads CLUT entries 0 and 1 from a per-monitor table (`BootCLUT`, `$2644`): white is `$FF`/`$F7`/`$D6` for codes 5 and 7 (16" and 21" Color), black `$05` for code 2 (12"); 1.0 wrote white and black for every monitor. Reading: this is the 21" "Page-White correction" of TIL 9913, at least for the boot screen.
* On the mono monitors (codes 1 and 3) PrimaryInit, SetMode, SetGamma and GrayPage now write R and G as 0 and the level in B, as SetEntries already did in 1.0.
* SetMode's fill colour uses all three channels of a 3-channel gamma table (1.0: the first channel; SetEntries, SetGamma and GrayPage already used all three).
* SecondaryInit clears spTBMask in its SpBlock (`$2710`); 1.0's instruction there is `clr.b $30.w`, a byte of low memory.
* The 6 bytes after record 0 of a timing sBlock are a 16th timing word (register 15), then PrimaryInit's gray-fill size (rows - 1, longs per row - 1).
