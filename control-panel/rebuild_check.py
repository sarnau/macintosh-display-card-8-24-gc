#!/usr/bin/env python3
"""Regenerate every generated file in a scratch copy and compare it with the
committed one (README, "Rebuilding the generated files").

    python3 -s -E control-panel/rebuild_check.py [--rom11 ROM] [--rom-a16 ROM]
                                                [--s6 RSRC] [--keep]

It copies control-panel/ and extracted-source/ into a temporary directory,
runs the rebuild steps there (so the repo is never written), and reports
every generated file that differs from the committed one, is missing, or
was not produced. Exit status 0 means all checked files are identical.

* The System 6 resource fork is read from the file's ..namedfork/rsrc
  (macOS only); pass --s6 for a copy elsewhere, or the System 6 steps are
  skipped with a note.
* The capstone steps (gc24_sw11.s, the ROM listings) run with -E -P, so
  capstone may live in the user site-packages. Without capstone they are
  skipped with a note.
* The ROM 1.1 and 1.0a16 images are not in the repo; their listings are
  checked only when --rom11 / --rom-a16 are given.
"""
import argparse
import filecmp
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
S7 = os.path.join(ROOT, 'Macintosh Control Panel', '824GC.rsrc')
S6 = os.path.join(ROOT, 'Apple 8•24 GC Software', '8•24 GC SW 1.1 (for System 6)',
                  '8•24 GC SW', '..namedfork', 'rsrc')

# directories (relative to the repo) whose files the steps regenerate
FIRMWARE = {
    'r7': ['control-panel/firmware/ACEF_1_Runtime',
           'control-panel/firmware/ACEF_100_Antelope',
           'control-panel/firmware/disasm'],
    'r6': ['control-panel/firmware/sw11/ACEF_1_Runtime',
           'control-panel/firmware/sw11/ACEF_100_Antelope',
           'control-panel/firmware/sw11/disasm'],
}
HAND_WRITTEN = {'Hand.asm', 'Boot.asm'}   # annotated by hand, not regenerated


class Run:
    def __init__(self, cwd):
        self.cwd, self.notes, self.failed = cwd, [], False

    def py(self, *args, capstone=False):
        flags = ['-E', '-P'] if capstone else ['-s', '-E']
        cmd = [sys.executable] + flags + list(args)
        r = subprocess.run(cmd, cwd=self.cwd, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True)
        if r.returncode:
            self.failed = True
            print('FAILED: %s\n%s' % (' '.join(args), r.stdout[-2000:]))
        return r.returncode == 0


def has_capstone():
    r = subprocess.run([sys.executable, '-E', '-P', '-c', 'import capstone'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return r.returncode == 0


def build_release(run, tag, rsrc, out, names_from=None):
    o = os.path.join(out, tag)
    os.makedirs(o, exist_ok=True)
    fw = 'firmware' if tag == 'r7' else 'firmware/sw11'
    ok = run.py('extract_resources.py', rsrc, o, 'ACEF', 'gc24')
    ok = ok and run.py('acef_unpack.py', os.path.join(o, 'ACEF_1.bin'), fw + '/ACEF_1_Runtime')
    ok = ok and run.py('acef_unpack.py', os.path.join(o, 'ACEF_100.bin'), fw + '/ACEF_100_Antelope')
    args = ['antelope_dasm.py', os.path.join(o, 'ACEF_100.bin'), fw + '/disasm']
    if names_from:
        args += ['--names-from', names_from]
    ok = ok and run.py(*args)
    boot = os.path.join(out, 'boot_' + tag)
    ok = ok and run.py('runtime_dasm.py', os.path.join(o, 'ACEF_1.bin'), boot, '--no-hand')
    if not ok:
        return False
    shutil.copy(os.path.join(boot, 'RuntimeData.asm'), os.path.join(run.cwd, fw, 'disasm'))
    scratch = os.path.join(out, 'scratch_' + tag)
    os.makedirs(scratch, exist_ok=True)
    asm = []
    for f in ('text.asm', 'Code.asm', 'lit.asm', 'data.asm'):
        shutil.copy(os.path.join(run.cwd, fw, 'disasm', f), scratch)
        asm.append(os.path.join(scratch, f))
    return run.py('apply_reloc.py', os.path.join(o, 'ACEF_100.bin'), *asm,
                  fw + '/ACEF_100_Antelope/symbols.txt',
                  fw + '/ACEF_100_Antelope/firmware_image.bin',
                  fw + '/ACEF_100_Antelope/firmware_image.map.txt')


def compare(tmp, rel_dirs, files=(), skip=()):
    """Compare the committed files under rel_dirs (and files) with tmp's."""
    bad, n = [], 0
    paths = list(files)
    for d in rel_dirs:
        for f in sorted(os.listdir(os.path.join(ROOT, d))):
            if f not in skip and os.path.isfile(os.path.join(ROOT, d, f)):
                paths.append(os.path.join(d, f))
    for p in paths:
        a, b = os.path.join(ROOT, p), os.path.join(tmp, p)
        n += 1
        if not os.path.exists(b):
            bad.append('not produced: ' + p)
        elif not filecmp.cmp(a, b, shallow=False):
            bad.append('differs:      ' + p)
    # files produced but not committed
    for d in rel_dirs:
        for f in sorted(os.listdir(os.path.join(tmp, d))):
            if f not in skip and not os.path.exists(os.path.join(ROOT, d, f)):
                bad.append('extra:        ' + os.path.join(d, f))
    return n, bad


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--rom11', help='341-0266_1.1.BIN (from Mac_ROMs.zip)')
    ap.add_argument('--rom-a16', help='Dolphin_1.0A16.BIN (from Mac_ROMs.zip)')
    ap.add_argument('--s6', default=S6, help='the System 6 resource fork')
    ap.add_argument('--keep', action='store_true', help='keep the scratch directory')
    a = ap.parse_args()

    tmp = tempfile.mkdtemp(prefix='gc-rebuild-')
    for d in ('control-panel', 'extracted-source'):
        shutil.copytree(os.path.join(ROOT, d), os.path.join(tmp, d))
    cp = os.path.join(tmp, 'control-panel')
    out = os.path.join(tmp, 'out')
    run = Run(cp)
    cap = has_capstone()
    total, bad, skipped = 0, [], []

    if build_release(run, 'r7', S7, out):
        n, b = compare(tmp, FIRMWARE['r7'], skip=HAND_WRITTEN)
        total += n
        bad += b
    s6 = os.path.exists(a.s6)
    if not s6:
        skipped.append('System 6 (no resource fork at %s; take it from the .img and pass --s6)' % a.s6)
    elif build_release(run, 'r6', a.s6, out, names_from=os.path.join(out, 'r7', 'ACEF_100.bin')):
        n, b = compare(tmp, FIRMWARE['r6'], skip=HAND_WRITTEN)
        total += n
        bad += b
        if not cap:
            skipped.append('gc24_sw11.s (capstone not found)')
        elif run.py('gc24_sw11_dasm.py', os.path.join(out, 'r6', 'gc24_-4048.bin'),
                    'gc24_sw11_notes.py', 'gc24_sw11.s', capstone=True):
            n, b = compare(tmp, [], files=['control-panel/gc24_sw11.s'])
            total += n
            bad += b

    for opt, sub in ((a.rom11, 'rom-1.1'), (a.rom_a16, 'rom-1.0a16')):
        d = 'extracted-source/' + sub
        if not opt:
            skipped.append('%s (pass the ROM image)' % d)
        elif not cap:
            skipped.append('%s (capstone not found)' % d)
        elif run.py('rom11_dasm.py', os.path.abspath(opt), os.path.join('..', d), capstone=True):
            n, b = compare(tmp, [d], skip={'README.md'})
            total += n
            bad += b

    print('checked %d generated files: %d identical, %d problems' % (
        total, total - len([x for x in bad if not x.startswith('extra')]), len(bad)))
    for x in bad:
        print('  ' + x)
    for s in skipped:
        print('  skipped: ' + s)
    if a.keep:
        print('scratch copy kept at ' + tmp)
    else:
        shutil.rmtree(tmp)
    sys.exit(1 if bad or run.failed else 0)


if __name__ == '__main__':
    main()
