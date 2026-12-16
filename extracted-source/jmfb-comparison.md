# The GC declaration ROM against the original 8•24 ("JMFB")

How much of the GC's PrimaryInit, SecondaryInit and `.Display_Video_Apple_MDCGC`
driver (ROM 1.0, 341-0812) was carried over from the original Macintosh Display
Card 8•24, and what that explains.

Compared with:

* the original card's declaration ROMs in `Mac_ROMs.zip`
  (`Misc/Video cards/Apple Macintosh Display Card 8-24/Trident 8-24/`):
  `341-0801-02_1.0.1.BIN` ("MDC 1.0.1": PrimaryInit `$41E2`, SecondaryInit `$4A12`,
  driver Open `$60E0`) and `341-0868.BIN` ("MDC 1.2": PrimaryInit `$6C02`,
  SecondaryInit `$7112`, driver Open `$731A`). Neither ROM is in the repo.
* the System 7.1 source of that card's driver: `Drivers/Video/JMFBDriver.a`,
  `JMFBPrimaryInit.a`, `JMFBDepVideoEqu.a` (a later revision than either ROM:
  it has the `<4> 6/17/91` gamma fix below).

Method: both ROMs were disassembled with capstone the same way as `rom-1.1/`
(`control-panel/rom11_dasm.py`'s descent), each GC routine was paired with its
counterpart by hand, and the two instruction lists were aligned
(longest-matching subsequence). An instruction counts as *exact* when the text
is identical, branch and PC-relative targets ignored, and as *same shape* when
it differs only in constants (a storage offset, a register address, a mask).
Everything in the tables is counted. Statements about what the GC hardware
does with a carried-over value are *readings*, marked so: the GC has an MFB,
an AC842 and an Am29000 where the JMFB card has the JMFB, Stopwatch,
a CLUT chip and a National/Endeavor clock.

## Result in short

The GC driver is the MDC 1.0.1 driver with the hardware layer replaced.
Its Control and Status calls, gamma and CLUT code, interrupt install and
storage handling are carried over almost instruction for instruction. The
mode-setting core (`JMFBSetDepth`, `LoadTiming`), the screen fill and the
sense code keep the JMFB structure but have new register code. PrimaryInit keeps
the JMFB skeleton (PRAM check, pruning, table select, gray fill) around new
hardware set-up. SecondaryInit is the JMFB one with two blocks moved.

MDC 1.0.1 is the closer ancestor. Against MDC 1.2 fewer instructions match
(701 exact against 921). The 1.2 driver is `$D16` bytes long: its timing tables
moved to board sRsrc `$7E`, which the GC 1.1 ROM later did too.

| part | GC instructions | same shape as MDC 1.0.1 | exact |
|---|---:|---:|---:|
| driver, 36 routines with a counterpart | 1288 | 789 | 704 |
| driver, GC-only (`sub_5d96`, `SerialShiftOut`, `Sts_GetCurMode`) | 17 | – | – |
| SecondaryInit | 131 | 97 | 94 |
| PrimaryInit (main body) and `pGetXtndSense` | 633 | 130 | 123 |
| PrimaryInit GC-only subroutines (`SerialShiftOutReg`, `RegTouchLoop`, `WaitForVBlankCopy`) | 41 | – | – |

## Driver, routine by routine

Source names are from `JMFBDriver.a`. GC names in the first column are those of
`VideoDriver.s`. "n" is the GC routine's instruction count.

### Carried over (17 routines, 425 instructions, 380 exact)

| GC | MDC 1.0.1 | source name | n | shape | exact | GC change |
|---|---|---|---:|---:|---:|---|
| `VideoCtl` `$553C` | `$62BE` | VideoCtl | 19 | 17 | 17 | 68020 scaled index instead of `lsl` |
| `Ctl_KillIO`/`CtlDone` `$5582` | `$6302` | CtlGood / CtlDone (`CtlBad` = CtlBad) | 3 | 3 | 3 | – |
| `Ctl_SetMode` `$55AC` | `$6330` | SetVidMode | 42 | 41 | 37 | CLUT address written as a byte (AC842); no JMFBSetPage call |
| `Ctl_SetEntries` `$562A` | `$63B4` | SetEntries | 108 | 102 | 97 | register offsets |
| `GetGammaCSpec` | `$64DE` | GetGammaCSpec | 30 | 30 | 30 | none |
| `Ctl_SetGamma` `$57AA` | `$6530` | SetGamma | 108 | 106 | 93 | storage offsets; the gamma bug below is unchanged |
| `Ctl_GrayPage` `$58FA` | `$6680` | GrayPage | 51 | 47 | 45 | register offsets |
| `Ctl_SetGray` `$599A` | `$6720` | SetGray | 6 | 6 | 5 | – |
| `SetIntCom` | `$6734` | SetIntCom | 3 | 3 | 2 | – |
| `Ctl_SetInterrupt` `$59B8` | `$673E` | SetInterrupt | 8 | 8 | 8 | – |
| `Ctl_DirectSetEntries` `$5A88` | `$67D8` | DirectSetEntries | 5 | 5 | 4 | – |
| `Ctl_SetDefaultMode` `$5A9C` | `$67EC` | SetDefaultMode | 15 | 14 | 14 | – |
| `VideoStatus` `$5AF6` | `$6842` | VideoStatus | 11 | 11 | 10 | scaled index; one more csCode (10) |
| `Sts_DefaultErr`/`StatGood`/`StatDone` | `$687A` | StatBad / StatGood / StatDone | 5 | 5 | 5 | – |
| `Sts_GetGray` `$5C68` (`GetFlagCom`) | `$6982` | GetGray (GetFlagCom) | 4 | 4 | 3 | – |
| `Sts_GetInterrupt` `$5C76` | `$6990` | GetInterrupt | 2 | 2 | 2 | – |
| `GoIODone` `$5CB0` (`L5CBA`) | `$69C0` | ExitDrvr (GoIODone) | 5 | 5 | 5 | – |

### Adapted: same structure, GC hardware or storage (17 routines, 660 instructions, 311 exact)

| GC | MDC 1.0.1 | source name | n | shape | exact | what the GC changed |
|---|---|---|---:|---:|---:|---|
| `VideoOpen` `$52EE` | `$60E0` | VideoOpen | 168 | 102 | 83 | storage `$2E` bytes (MDC `$20`); per-monitor table compare tree; GFlags bit 8 inverted (below); no 512K/convolution table choice |
| `Ctl_Reset` `$558A` | `$630A` | VidReset | 10 | 7 | 6 | does not write csPage = 0; adds `bne` to CtlBad |
| `DisableVGuts` | `$6754` | DisableVGuts | 27 | 15 | 14 | timing-bank control 3 through the serial register instead of the Stopwatch |
| `EnableVGuts` | `$6790` | EnableVGuts | 32 | 20 | 18 | the same, control 1 |
| `VideoClose` `$5ACC` | `$6818` | VideoClose | 16 | 14 | 11 | frees the gamma block head (`$14`), not `saveGammaPtr`; reads the queue element before disposing the storage (below) |
| `Sts_GetMode` `$5B3A` | `$6886` | GetMode | 4 | 3 | 2 | returns page 0 (`clr.l`) instead of savePage |
| `Sts_GetEntries` `$5B48` | `$6896` | GetEntries | 51 | 38 | 38 | AC842 read-back |
| `Sts_GetPages` `$5BDC` | `$6918` | GetPage | 14 | 11 | 7 | 24-bit sRsrc picks the source's "Pages512" column; `bgt` after ChkMode (below) |
| `Sts_GetBaseAddr` `$5C0C` | `$6948` | GetPageBase | 24 | 14 | 12 | GetBaseOffset inlined (below); `+$0C000000` |
| `Sts_GetGamma` `$5C7A` | `$6994` | GetGamma | 4 | 2 | 1 | storage offset |
| `Sts_GetDefaultMode` `$5C86` | `$699C` | GetDefaultMode | 12 | 10 | 10 | – |
| `ChkMode` `$5CC0` | `$69D0` | ChkMode | 38 | 20 | 17 | only the source's 1 MB branch; see below |
| `ChkPage` `$5D3A` | `$6A2C` | ChkPage | 2 | 1 | 1 | reduced to `tst.w d0` (only page 0 is valid) |
| `WaitForVBlank` `$5D3E` | `$6A5C` | WaitVSync | 28 | 12 | 10 | same interrupt-mask handling; blanking read through the serial register (`sub_5d96`) |
| `LoadTiming` | `$6AA2` | JMFBSetDepth | 121 | 42 | 35 | same depth dispatch, interrupt mask, WaitVSync and record step; MFB/AC842/DP8531 writes |
| `GrayScreen` `$6176` | `$6CAE` | GrayScreen | 90 | 40 | 35 | same fill loops and pattern table (`GrayPatterns` = MDC `$6D6C`); 24 bpp path; GC flags |
| `VBLInterruptTask` `$62BA` | `$6D80` | BeginIH | 19 | 11 | 11 | calls the slot VBL task (`$D28`) before the acknowledge (MDC after); acknowledges by clearing (MDC writes 1) |

### Rewritten around the same idea (2 routines, 203 instructions, 13 exact)

| GC | counterpart | n | shape | exact | note |
|---|---|---:|---:|---:|---|
| `JMFBSetDepth` `$5DA8` | JMFBSetPage `$6BBA` + GetBaseOffset `$6C78` | 151 | 16 | 11 | the page base and VRAM offset logic survives; the VidComm hand-over to the Am29000 is new |
| `XtdSense` `$62F6` | pGetXtndSense (MDC PrimaryInit `$44FA`) | 52 | 2 | 2 | same algorithm and drive order (readBC, readAC, readAB = 4, 2, 1) for the MFB's tri-state registers `$2C/$30/$34` and inputs `$44/$48/$4C` |

The source's `JMFBSetDepth` is the GC's `LoadTiming`. The GC reused the name
for the new outer routine that first talks to the Am29000.

### GC-only and dropped

GC-only in the driver: `sub_5d96` (serial-register read loop), `SerialShiftOut`
(`$629C`) and `Sts_GetCurMode` (csCode 10, one `bra`).

In MDC 1.0.1 but not in the GC: the JMFB CSR sequencing in JMFBSetDepth (PIXSEL1,
VRSTB, REFEN, VIDGO), the separate JMFBSetPage and GetBaseOffset routines
(inlined), the real ChkPage (page count from the table), the 512K VRAM
handling, and the National/Endeavor clock-chip distinction (MDC 1.2's
pGetClockType). The 7.1 source also has a mono-CLUT branch; neither ROM
reaches it (below).

## PrimaryInit

Mapped against `JMFBPrimaryInit.a` and MDC 1.0.1 (`$41E2` plus the block at
`$4478`). The numbers are per GC section.

| GC | source section | n | shape | exact |
|---|---|---:|---:|---:|
| `$20A4`-`$20B3` | Begin | 5 | 3 | 3 |
| `$20B4`-`$21BD` | GC-only: register reset | 54 | 0 | 0 |
| `$21BE`-`$2249` | sVersion test, GetMonitor | 45 | 18 | 18 |
| `$224A`-`$22BD` | PRAM read, CheckInval | 41 | 37 | 35 |
| `$22BE`-`$2419` | GC-only: the `$44800000` stream | 106 | 1 | 1 |
| `$241A`-`$2489` | Prune (DisableSRsrc) | 38 | 35 | 32 |
| `$248A`-`$24FB` | HWSetUp, table select | 38 | 21 | 20 |
| `$24FC`-`$25B9` | hardware programming | 54 | 3 | 3 |
| `$25BA`-`$2605` | InitCLUT | 21 | 0 | 0 |
| `$2606`-`$267B` | GrayScrn | 34 | 7 | 6 |
| `$267C`-`$26BB` | exit, "WY1`" signature | 22 | 3 | 3 |
| `$26BC`-`$287F` | GC-only: fallback for unknown sense | 123 | 0 | 0 |

The decision logic (PRAM check, which sResources to keep or delete) is the
JMFB's, with its instructions nearly unchanged. Everything that touches
hardware is new. Dropped: SizeVRAM (the GC always has 2 MB), the clock-chip
test, and the JMFB's specialFlag code.

## SecondaryInit

131 instructions, 97 same shape, 94 exact against MDC 1.0.1 `$4A12`. The GC
changes are:

* a PRAM update after the A-bank swap (`$303A`-`$304E`);
* the `_GetVideoDefault`/`_SetVideoDefault` block is moved to the common exit (`$30D0`);
* spDrvrHW is `$1D`, where the JMFB has `$19` (drHwJMFB = 25);
* `bclr #8` of GFlags at `$30C2`, where MDC has `bset #8` (see below).

## Inherited bugs

* **SecondaryInit `$2FD0` `clr.b $30.w`**, which clears low-memory byte `$30`
  instead of spTBMask (bug table, entry for `$2FD0`). It is inherited: MDC
  1.0.1 has the same instruction (`$4A90`: `42 38 00 30`). MDC 1.2 fixed it
  (`$7190`: `clr.b $30(a0)`), as GC 1.1 did.
* **SetGamma frees `saveGammaPtr` instead of the block head.** GC SetGamma
  disposes the old gamma table with `movea.l $18(a3),a0; _DisposePtr`
  (`$5800`, `$582A`) and stores the new one in `$18` only. MDC 1.0.1
  (`$6586`/`$65B0`) and MDC 1.2 (`$7786`/`$77B0`) do the same. `$18` points
  into the block from sGetBlock (past the gamma table's name) unless the
  linear fallback was built. `$14` holds the block head, and Close frees `$14`.
  So:
  * after a ROM gamma table, the call hands _DisposePtr an interior pointer;
  * after the linear fallback, `$14` still names the freed block, so Close
    disposes it a second time.

  The 7.1 source fixed exactly this ("<4> 6/17/91 Fixed a memory leak bug in
  SetGamma when changing the size") by adding `saveGammaPtrHead` and disposing
  that. GC 1.1 is unchanged (`$2DBC`/`$2DE6` dispose `$18`).
  The bug needs a gamma table of a different size: another channel count, or
  another formula or data width.

  What happens then follows from System 7.1's Memory Manager
  (`OS/MemoryMgr/MemoryMgr.a` `DisposePtr`, `MemoryMgrInternal.a`
  `MMPPrologue`, `a24FreeBk`/`a32FreeBk`). DisposePtr finds the zone from the
  address and calls FreeBk, which does not check that the pointer starts a
  block: it reads the 8 bytes before it (12 in a 32-bit heap) as the block
  header. The ROM's only gamma table, "Mac II High-Res Gamma table" (sGammaDir
  `$6412`, block `$67A6`), has its data 30 bytes into the block, so that
  "header" is the end of the name:
  * 24-bit heap: `a table\0`. The tag bits of `$61` say "non-relocatable", so
    FreeBk turns `$207461` bytes (about 2 MB) from 8 bytes before the table
    into a free block and adds them to the zone's free count;
  * 32-bit heap: `Gamma table\0`. Tag byte `G` (`$47`) is again
    "non-relocatable", and the size field `a ta` is `$61207461` (about 1.6 GB).

  Either way the system heap is corrupted, and the Mac is likely to crash at
  a later allocation or compaction. The linear-fallback case is milder: the
  second DisposePtr in Close finds a free block (tag 0) and does nothing,
  unless the space has been allocated again in the meantime, in which case
  it frees someone else's block.

## GC slips not in the original

* **ChkMode result and Sts_GetPages.** The source ends ChkMode with
  `ST D1; TST.B D1`, and the callers test `BNE`. The GC uses `tst.w d1`, and
  GetPages (`$5BE2`) tests `bgt`. A mode below `$80` leaves `d1 = $FFFF`, which
  is negative, so GetPages goes on. It then indexes the mode table with a
  negative depth and returns a count read from before the table, with noErr.
  SetMode and GrayPage test `bne` and are fine. The repo's header ("Returns
  D1<0 (mi) if legal") is wrong: a legal mode returns with Z set (`cmp.w d1,d1`).
* **GrayScreen 24 bpp `$6262`-`$6276`.** The code is
  `btst #$f,$1e(a3); mulu.w #$3c,d2; beq`. The `mulu` replaces the flags, so
  60 rows are always cleared, not 50 on NTSC. The indexed path
  (`$61F4`-`$620A`) and the source keep the test next to the branch.
  Harmless: the rows lie in the 65 spare lines that JMFBSetDepth reports.
* **Close order (a GC fix).** MDC 1.0.1 and the 7.1 source dispose the storage
  handle before they read `saveSQElPtr` from it. The GC frees the queue
  element first. The GC also frees the block head, where MDC 1.0.1 and 1.0a16
  (`$5A8A`) free `saveGammaPtr`, an interior pointer.

## What the source explains

Each of these is a *reading*: the meaning is the JMFB's, applied to GC code
that has the same shape.

* **Storage `$14` is `saveGammaPtrHead`**, not "saveVidParms". VideoOpen
  stores the sGetBlock result there (`$54CC`), or the linear fallback in both
  `$14` and `$18` (`$54F8`/`$54FC`). Close frees it. In the source,
  `saveVidParms` is the pointer to the per-monitor table, which the GC has
  at `$20` (`saveModeTbl`). This one is established from the code, not only
  read. 1.0a16 has no such field: its driver is from before the Close fix.
* **GFlags bit 8 has the opposite sense.** In the source and MDC 1.0.1
  (`$6110`-`$6122`), `sRsrc32Bit` is set when spID bit 4 (fSRsrc24Bit) is
  *clear*. ChkMode refuses 24 bpp when it is 0 ("we're 24 bit sRsrc"). The GC
  sets bit 8 when spID bit 4 is *set* (`$531A`-`$5320`). SecondaryInit clears
  it after swapping to the A bank, and ChkMode refuses 24 bpp when it is 1.
  On the GC, then, bit 8 means "24-bit (B-bank) sRsrc", and the repo's tag
  `[GFlags.sRsrc32Bit]` names the opposite. The GC's bit-8 path in
  JMFBSetDepth (`$5E8C`-`$5EAA`) builds an `Fss`-form address and masks it to
  `Fs0` (`andi.l #$FF0FFFFF`). This is the JMFB's 24-bit-sRsrc branch
  (JMFBSetPage `@Continue`, and the same in GrayScreen).
* **`$1400` on TV is the source's `convBOfix`** ("Base offset correction for
  interlaced convolution"). On the JMFB, the hardware base must be on row 3
  of a 4-row group for convolution. QuickDraw's base is `$1400` past it, and
  the rows in between are blackened as the "phantom line". The GC keeps the
  number: the QuickDraw base is `$10000 + $1400 = $11400`. GrayScreen fills
  exactly `$1400` bytes above the base (5 × `$400` at 1-8 bpp,
  `$61B2`-`$61C6`; 2 × 2560 at 24 bpp, `$6226`-`$6234`), and PrimaryInit fills 5 rows
  (`$2626`-`$2640`). The two identical `move.l #$11400` branches in
  GetBaseAddr (`$5C42`-`$5C56`) and JMFBSetDepth (`$5E52`-`$5E62`) are the
  source's FourthVidMode split, from when the two values differed
  (defmBaseOffset12 against specBaseOffset12).
* **The four unreachable TV tables** (`$3BCA`, `$4196`, `$4762`, `$4D2E`;
  HOST_CARD_PROTOCOL 10.8) match the JMFB's 512K tables. JMFB VideoOpen picks
  the unconvolved Mode12/12u/14/14u tables when RAM512KFlag is set (one VRAM
  bank) and the convolved ones otherwise. The GC always has 2 MB, so the
  selector went and the unconvolved tables stayed behind. The table header is
  laid out as in the source: Pages1024 at −`$16`, Pages512 at −`$11`,
  RowBytes at −`$C`, Height at −2. The GC uses the −`$11` column for the
  24-bit sRsrc (`$5BF0`). The Two-Page's second column, `0,0,0,−1,−1`, is
  the JMFB's 512K "invalid depth" pattern.
* **GC GFlags bit 13 ("RAM512KFlag") and moreGFlags bit 15 ("UnderScan") have
  new jobs.** VideoOpen (`$53CC`-`$542E`) sets bit 13 when spID bit 3 is
  clear. That is the underscan sibling, which is the JMFB UnderScanFlag's role.
  It sets moreGFlags bit 15 exactly for the PAL tables (vRes 576). GrayScreen
  tests bit 13 where the JMFB tests UnderScanFlag, and uses bit 15 to choose
  60 rows against 50 (the source has 58 for PAL). JMFBSetDepth adds 5 rows
  (interlaced) and 60 (bit 13) to vRes (`$5DC4`-`$5DD6`). ChkMode is the
  source's 1 MB branch with these substitutions:
  * BigScreen becomes saveID bit 0;
  * the bit-8 test is inverted;
  * PAL overscan becomes moreGFlags 15 and not GFlags 13.

  A new rule refuses 8 bpp on the Two-Page with the 24-bit sRsrc, the
  counterpart of the JMFB's 512K rule. `$5D2E` (`bclr #$A`) follows a `bra`
  and is unreachable.
* **The 36-long TV timing records.** The source's JMFBSetDepth steps to the
  next record by `(mode − $80) · $40` only when convolution is on
  (moreGFlags ConvOnFlag in MDC 1.0.1). The GC's `LoadTiming` does the same on
  Interlaced. The TV records carry 16 extra longs (the clock-synthesiser
  writes), as the source's convolved records carry the clock line ("Line 3 -
  Programable clock generator registers (interlaced convolved only)").
* **PrimaryInit's CLUT start-up writes the same values for mono and colour**
  (`$25C8`-`$2602`). The GC tests codes 1 and 3, but both branches write
  `st`×3 / `sf`×3. The source's InitCLUT has `BRA.S @RGB ; turn on all guns
  only during PInit` before its blue-only mono branch, and MDC 1.0.1 has that
  dead branch at `$4478`-`$4490`. The GC kept the test and dropped the
  difference.
* **Extended sense codes.** The GC accepts `$14` (NTSC) and `$00` (PAL), the
  source's non-ROM `@TryPAL` path. It lacks `PALmonitor` (`$30`). MDC 1.2's
  PrimaryInit (`$6C4A`-`$6C60`) checks `$14`, `$00`, `$30` and `$2D`, the same
  set GC 1.1 added.
* **The bottom gray fill.** The source's PrimaryInit comment gives "worst case
  58" rows for the fill below the screen. GC PrimaryInit `$266E` clears
  `#$3BFF` longs, which is 256 × 60 − 1. MDC 1.0.1 clears `#$31FF`, which is
  50 rows.

## Names gained

The listing now uses these names as labels (the 1.1 and 1.0a16 listings
take them over). `LoadTiming` is named after its 1.1 counterpart, because the
GC gave the name `JMFBSetDepth` to its new outer routine; `GoIODone` and
`L5cba` keep their names, which are the other way round in the source.

| GC label (was) | source name |
|---|---|
| `GetGammaCSpec` (`sub_5758`) | GetGammaCSpec |
| `SetIntCom` (`sub_59ae`) | SetIntCom |
| `DisableVGuts` (`sub_59ce`) | DisableVGuts |
| `EnableVGuts` (`sub_5a1e`) | EnableVGuts |
| `LoadTiming` (`sub_5fd4`) | JMFBSetDepth (the source routine of that name) |
| `CtlBad` / `Ctl_KillIO` / `CtlDone` (`L557e`, -, `L5584`) | CtlBad / CtlGood / CtlDone |
| `Sts_DefaultErr` / `StatGood` / `StatDone` (-, `L5b32`, `L5b34`) | StatBad / StatGood / StatDone |
| `GoIODone` / `L5cba` | ExitDrvr / GoIODone |
| `GetFlagCom` (`L5c6a`) | GetFlagCom |
| storage `$14` | saveGammaPtrHead |

In `PrimaryInit.s`, from `JMFBPrimaryInit.a`:

| GC label (was) | source name | what |
|---|---|---|
| `pGetXtndSense` (`sub_28b0`) | pGetXtndSense | extended monitor sense |
| `pOBM100Parms` (`TimingTable_2a34`) | pOBM100Parms | Two-Page (source: Kong) |
| `pOBM57Parms` (`TimingTable_2acc`) | pOBM57Parms | Portrait |
| `pOBM30Parms` (`TimingTable_2b64`) | pOBM30Parms | 13" |
| `pOBM16Parms` (`TimingTable_2bfc`) | pOBM16Parms | 12" (source: Rubik) |
| `pOBM12CParms` / `pOBM12CuParms` (`TimingTable_2c94` / `_2d2c`) | the same | NTSC 640×480 / 512×384 |
| `pOBM14CParms` / `pOBM14CuParms` (`TimingTable_2dc4` / `_2e5c`) | the same | PAL 768×576 / 640×480 |

The tables are matched by monitor, from their active width and pixel clock
(section 10.8 of the protocol doc). The TV tables are all convolved (RAMDAC
`$C1`, interleaved layout), and the source's underscan tables (`u`) are the
smaller modes, so 512×384 and 640×480 PAL get the `Cu` names (a reading: the
GC has no unconvolved boot tables to compare with). The source's section
labels (GetMonitor, CheckInval, Prune, HWSetUp, `@setup`, InitCLUT, GrayScrn,
SwapBack/CleanUp) are marked as block comments at the matching GC addresses;
inside them the GC's branch labels stay `Lxxxx`, since the code around them
was rewritten. The 7.1 release has no source for SecondaryInit, so its labels
stay as they are.
