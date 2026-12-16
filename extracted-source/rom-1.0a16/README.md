# Prerelease declaration ROM 1.0a16

A prerelease of the 8•24 GC declaration ROM: 32 KB, the shipping ROM's
layout (data `$2000`-`$7383`, format block `$7FEC`, length `$6000`, CRC
`$4740028D`, valid). VendorInfo: VendorId 'Apple Computer INC.', RevLevel
'100a16 2729344499' (version 1.0a16 and a Mac date in seconds: 27 June 1990
15:14:59), PartNum '341-0812'. The board name ('Macintosh Display Card 8•24
GC'), BoardId `$2C`, the sense map and the 16 video sRsrcs are 1.0's.

| File | Contents |
|------|----------|
| `PrimaryInit.s`, `SecondaryInit.s`, `VideoDriver.s` | 68020 listings with the 1.0 listings' comments carried over (see `../rom-1.1/README.md`, "How the comments are made"), the differences marked |
| `sResources.txt` | format block, sRsrc directory, board sRsrc, the 16 video sRsrcs with mode lists and VPBlocks |

Regenerate (and check that every listed byte matches the ROM):
`python3 -E -P control-panel/rom11_dasm.py <ROM> extracted-source/rom-1.0a16`.
The ROM image is not in the repo. It is `Dolphin_1.0A16.BIN` in the same
`Mac_ROMs.zip` folder as the 1.1 ROM ("Dolphin" is the collector's folder
name; no codename appears in the ROM).

Matched to 1.0: 669 of PrimaryInit's 674 instructions are identical,
SecondaryInit 130 of 131 (+1 paired), the driver 1184 of 1295 (+109 paired,
nearly all the storage offsets below). All 48 routine labels have a 1.0
counterpart; the boot and driver timing tables are named by the 1.0 `lea`
that reaches them.

## Layout

The parts are 1.0's in 1.0's order, shifted:

| part | 1.0 | 1.0a16 |
|------|-----|--------|
| PrimaryInit sExecBlock | `$2098`, `$E5C` bytes | `$2094`, `$E1E` bytes |
| VendorInfo | `$2EF4` | `$2EB2` |
| SecondaryInit sExecBlock | `$2F44`, `$1B0` | `$2EF4`, `$1B0` |
| `$41` monitor names | `$30F4` | `$30A4` |
| video sRsrcs | `$322C`-`$3530` | `$31D8`-`$34DC` |
| DRVR | `$358C`, `$2E5A` bytes | `$3534`, `$2E2E` bytes |
| driver tables, code | `$35C0`, `$52EE`-`$63E5` | `$356C`, `$529A`-`$6361` |
| shared data (VPBlocks, gamma) | `$63E6`-`$7403` | `$6362`-`$7383` |

## Every difference from 1.0

Code (marked in the listings; "1.0:" lines show the 1.0 instruction):

* PrimaryInit `$212C`: the register reset does not set MFB register `+$90`
  (`$04000090`) to -1 (1.0 `$2130`-`$2136`).
* PrimaryInit `$21C2`: D3 = `$F0` is set before the sense read (1.0 `$224C`,
  after it); same effect.
* PrimaryInit `$223C`-`$2404`: the fallback for code 9 (unknown extended
  sense) follows the sense map inline, with its own exit; 1.0 put the same
  instructions after the main path (`$26BC`-`$287C`).
* PrimaryInit has no ModeTimingOffsets table (1.0 `$29E8`-`$2A1B`, 13 longs
  that no 1.0 instruction references); its tables start at `$29DA`.
* SecondaryInit `$3072`: GFlags is at `$18` of the driver storage (1.0
  `$30C2`: `$1C`), the layout below.
* Driver storage `$2A` bytes (1.0 `$2E`): no gamma block head
  (saveGammaPtrHead, `../jmfb-comparison.md`), so VideoOpen does not keep
  the sGetBlock pointer (1.0 `$54CC`, `$54F8`), Close frees saveGammaPtr
  instead, and every field
  from `$14` on sits 4 bytes lower (saveGammaPtr `$14`, GFlags `$18`,
  moreGFlags `$1A`, saveModeTbl `$1C`, saveHardBase `$20`, saveID `$24`,
  saveDepth `$26`, savePageCfg `$28`). Nearly all the paired instructions
  are these.
* GetBaseAddr `$5BFA`: base = slot base + page offset; 1.0 adds `$0C000000`
  (`$5C5A`), the VRAM base, so 1.0a16 returns an address in the card's
  register space. 1.0 fixed this.
* ChkMode `$5C5E`: 24 bpp sets DirectModeFlag before its tests and is refused
  for an odd monitor code or sRsrc32Bit; 8 bpp is always legal. 1.0 refuses
  8 bpp on the Two-Page with sRsrc32Bit, lets RAM512KFlag skip the odd-code
  and UnderScan test for 24 bpp, and sets DirectModeFlag only for a legal
  24 bpp. `$5CA4`-`$5CAF` are 12 unreachable bytes.

Timing (timing registers as in `HOST_CARD_PROTOCOL.md` 10.8: horizontal
values are register + 2, total = registers 3-6 + 8):

| table | 1.0 | 1.0a16 |
|-------|-----|--------|
| PrimaryInit NTSC 640×480 (`$2C52`; 1.0 `$2C94`) | H bp/fp 38/42, total 780 | 42/56, total 798 |
| driver NTSC 640×480, 1 bpp record only (`$3E5C`; 1.0 `$3EB0`) | 38/42, 780 | 42/46, 788 |
| PrimaryInit and all driver NTSC 512×384 records (`$2CEA`, `$4428`; 1.0 `$2D2C`, `$447C`) | e.g. 98/110 | back porch +8, front porch -8, total 780 |
| PrimaryInit PAL 768×576 (`$2D82`; 1.0 `$2DC4`) | 53/54, register 2 `$15E` | 51/56, `$160` |
| PrimaryInit PAL 640×480 (`$2E1A`; 1.0 `$2E5C`) | H 640/117/69/118 (944), V 528/87/5/5 half-lines, register 2 `$120` | H 616/169/70/105 (960), V 518/97/5/5, `$E9`: 616×460 |

The other four boot tables, the other driver records and the driver's PAL
tables equal 1.0's; the clock values are 1.0's everywhere. The PAL 640×480
driver table and VPBlocks say 640×480 while the boot table and the name
record say 616×460. Reading: a prerelease with the PAL boot screen not yet
widened and the NTSC timings still being adjusted.

sResources and data:

* VendorInfo strings (above; 1.0: '© Apple Computer, Inc. 1989-1990',
  'MDC 8•24 GC 1.0', '341-0812-02').
* Board sRsrc: one vendor entry `$70` (4 bytes `$80 $8F $80 $0F` at `$31D4`)
  in place of 1.0's `$14` (`$C0 $7F $80 $00`) and `$15` (`$00 $00 $00 $10`).
* `$41` name of `$A0`/`$B0`: 'PAL Display 616*460' (1.0: 'PAL Display
  640*480').
* Every mode's mPageCnt (id 3) is 0 (1.0: 1).
* sRsrc `$A6` (13", A bank), mode `$82` (4 bpp) points to the 12"'s VPBlock
  `$6EBE` (512×384, rowBytes 256); `$B6` and 1.0 use the 13" one (640×480,
  rowBytes 320). A slip that 1.0 fixed.
* Two-Page gamma table: entries 1-3 are `$0B $13 $1C` (1.0 `$0A $14 $1D`).
* A mode parameter directory that no decoded mode list points to (1.0a16
  `$6FA4`, 1.0 `$7024`) has an entry id 2, offset `$FFFFFF` where 1.0 has
  id 3 = 0.
* All offsets and the CRC differ accordingly. Nothing else differs (checked:
  the code by the listings' alignment, the tables byte for byte, the
  sResources by their decoding with addresses masked).
