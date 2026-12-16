# What changed, 25 November - 16 December 2026

A summary of the work from the exact decryption of the firmware
(`35a63a3`) onwards, grouped by topic. The commit log has the details; the
appendix of [`control-panel/HOST_CARD_PROTOCOL.md`](control-panel/HOST_CARD_PROTOCOL.md)
lists the earlier statements this work corrected.

## Since the 29 November release

* The later declaration ROM 1.1 is commented from the 1.0 listings (49 of its
  55 routines matched to 1.0, the six new ones annotated by hand), and the
  prerelease 1.0a16 is listed for the first time, with every difference from
  1.0 in `extracted-source/rom-1.0a16/README.md` (`rom11_dasm.py` does both
  and checks every listed byte).
* New in 1.1: per-monitor start-up colours (most likely the 21" "Page-White
  correction"), the grey level in the blue channel on mono monitors
  (as 1.0's SetEntries already did), and a 16th word in each timing record. 1.0a16's GetBaseAddr
  lacks the video-memory offset, and one of its 4 bpp modes points to the
  12" monitor's parameters.
* A 28th bug: 1.0's SecondaryInit `$2FD0` clears low-memory byte `$30`
  instead of its parameter block's spTBMask (fixed in 1.1).
* A cross-reference check of all docs (about 2,300 cited addresses, every
  section reference and link) fixed five errors.
* `control-panel/rebuild_check.py` regenerates every generated file in a
  scratch copy and compares it with the committed one (45 files, 53 with
  both newer ROMs: all identical).
* The README starts with a reading path.
* `extracted-source/jmfb-comparison.md` compares the declaration ROM with the
  original 8•24's ROMs (MDC 1.0.1, 1.2) and its System 7.1 source. Of the
  driver's 1288 instructions that have a counterpart, 704 are identical.
  Findings:
  * The SecondaryInit `$30` bug is inherited.
  * A second inherited bug: SetGamma frees the wrong gamma pointer. Per
    System 7.1's Memory Manager, DisposePtr then reads the end of the gamma
    table's name as a block header and corrupts the system heap.
  * Two new GC slips: GetPages and GrayScreen.
  * Storage `$14` is the gamma block head.
  * GFlags bit 8 has the opposite sense to the JMFB's.
  * Five driver subroutines now have their source names.

## The firmware, exact

* The "second mask" was a running 32-bit XOR key per section, removed by the
  driver's `ACEFLoad` (`35a63a3`). Every section of both programs in both
  releases is now plaintext, and every generated listing can be rebuilt byte
  for byte from the resource forks (README, "Rebuilding the generated
  files").
* All 709 Antelope functions are named, with subsystem banners in
  `text.asm`; the System 6 kernel and Antelope are compared with System 7's
  (620 of about 770 code labels identical).
* System 6's `gc24` is disassembled (`gc24_sw11.s`) and all 200 of its
  functions named, 164 after their System 7 counterparts.

## The protocol

* Command arguments always go through the pointer at `packet+$54`; only the
  host returns reply 2.
* StretchBits releases the Mac early once every pixmap it touches is on the
  card, and the next command waits for completion. The patches wait for the
  card only where 68K code is about to touch pixels; QDDone never waits.
* The error-report mailbox stays unarmed by default and nothing on the Mac
  reads it; the calls that would are used by no program found.
* Only the GC in the lowest slot is brought up; a card without a monitor can
  still accelerate.
* `gc24` 32 does the whole boot-time bring-up in both releases. System 7's
  Boot3 and the start-up patches of System 6.0.5 and later load it. The control
  panel's restart routine and the probe behind Status 10 are the same code
  in both.
* The driver's Control and Status calls, including the ones no program
  uses, are traced in both releases.

## The hardware

* The card's registers are mapped (section 10): `$44000028` is the
  Am29000's run control, `$46800000` a National DP8531 pixel-clock
  synthesiser (identified from the board photo; every mode's clock decoded),
  `$44800000` most likely a configuration chain inside the MFB, and the
  RAMDAC a Brooktree "RAMDAC 428" on data bits 31-24.
* Every video mode's timing is decoded from the declaration ROM, and the
  RAMDAC's pixel-multiplex bits explained from the original 8•24's source.
* The board's parts: 64 KB SRAM (the kernel's instruction memory, filled
  exactly), 2 MB VRAM (also the program memory on a stock card), two empty
  DRAM SIMM sockets. Where everything sits in memory is mapped for a stock
  card and with SIMMs.
* The timing generator is the original card's Stopwatch: its control bits
  (soft reset, vertical and line interrupt disable) and the status bit the
  host polls (VSP~) come from System 7.1's JMFB source. MAME's emulation of
  the original 8•24 agrees with section 10 where they overlap; no emulator
  has the GC (section 10.11).
* How the Am29000 gets from reset to `Boot` is narrowed with AMD's manuals
  but not settled.

## The ROMs and the releases

* No other software release exists on this disk: the Legacy Recovery CD's
  copies of 1.1 and 7.0.1 are identical to the repo's. System 6.0.5 and
  later load `gc24` 32 themselves, like System 7's Boot3.
* Three more declaration ROMs were compared: the prerelease 1.0a16 (June
  1990), the later 1.1 (341-0266, 1991: 16" and 21" Color, 16 bpp on an
  AC842A, unfiltered TV; listed in `extracted-source/rom-1.1/`) and the
  original 8•24's MDC 1.0.1 and 1.2, which confirm the System 7.1 JMFB tables.
* The System 7.0.1 software works with the 1.1 ROM unchanged: Antelope draws
  16 bpp, and the kernel already knows the new monitors.

## Bugs, documentation

* 31 entries of bugs and slips in the shipping software are listed in the
  README with addresses and effects, among them the give-up routine's unscaled
  restore loop, the inverted cursor replay, QDDone's answer for other
  ports, and the control panel's retry that rejects a working card.
* About 200 lines of wrong or stale comments in the 68k listings and the
  declaration-ROM sources were rewritten (only comments changed), and the protocol document's
  older sections were checked against the exact listings and renumbered.
* New: [`HOW_IT_WORKS.md`](HOW_IT_WORKS.md), a one-page overview;
  [`READING_THE_LISTINGS.md`](READING_THE_LISTINGS.md), a guide to the
  listings; the README's open questions and bug table;
  [`HARDWARE.html`](HARDWARE.html), the memory layout and every register as
  an HTML reference.

## Tools

* `control-panel/packet_decode.py` decodes a dump of the command packet:
  status words, request mailbox, the selector by name, its arguments, the
  StretchBits block, and the drawing stream through `dmo_decode.py`.
* `control-panel/ghidra_export.py` writes Ghidra scripts for Antelope, the
  kernel, `gc24`, the driver, the control panel and the INITs (both
  releases). They place each program at its run address and apply the names
  and comments of the listings; the card's programs need a 29K processor
  module for disassembly.
