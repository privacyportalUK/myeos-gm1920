#!/usr/bin/env python3
"""output-tests.py NEW_BIN CONF [OLD_BIN]: myeos-slot must finish whatever happens to its output.

std's println! panics when the write fails, and myeos-slot aborts on a panic. Until 7 December 2026 that
meant a `set-active` or `switch` whose output stopped being read (an SSH connection that dropped, `| head`)
was killed where it stood: after the last "written and read back" line that is just before the UFS boot
LUN is set, which would leave a phone with slot B's tables and slot A's boot LUN.

Run on the phone in a folder with gpt-check.py and gpt-save/ (the saved GPTs, as for slot-tests.sh); it
works on sparse copies and never opens /dev. Two cases for each program given:
  1. nobody reads from the start (a pipe whose reader has gone);
  2. the reader goes away right after the first "written and read back" line.
A program passes when it exits 0 and its tables equal those of a run whose output was read to the end.
With OLD_BIN (a build from before the fix) the same cases show what used to happen.
"""
import os, shutil, struct, subprocess, sys

new, conf = sys.argv[1], sys.argv[2]
old = sys.argv[3] if len(sys.argv) > 3 else None
BS = 4096

def stamp(img, part, magic):
    with open(img, "r+b") as f:
        f.seek(BS); h = f.read(BS); pe, n, esz = struct.unpack_from("<QII", h, 72)
        f.seek(pe * BS); arr = f.read(n * esz)
        for i in range(n):
            e = arr[i * esz:(i + 1) * esz]
            if e[56:128].decode("utf-16-le").rstrip("\0") == part:
                f.seek(struct.unpack_from("<Q", e, 32)[0] * BS); f.write(magic); return
    raise SystemExit("no partition %s in %s" % (part, img))

def make(d):
    shutil.rmtree(d, ignore_errors=True)
    subprocess.run([sys.executable, "gpt-check.py", "make", "gpt-save", d], stdout=subprocess.DEVNULL, check=True)
    stamp(d + "/sde.img", "boot_b", b"ANDROID!")     # set-active refuses a slot with no boot image
    stamp(d + "/sde.img", "vbmeta_b", b"AVB0")

def args(binary, d):
    return [binary, "--images", d, "--config", conf, "--current", "a", "set-active", "b"]

def nobody_reading(binary, d):
    r, w = os.pipe(); os.close(r)                   # every write to it fails with EPIPE
    p = subprocess.run(args(binary, d), stdout=w, stderr=w); os.close(w)
    return p.returncode

def reader_leaves(binary, d):
    p = subprocess.Popen(args(binary, d), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    for line in p.stdout:
        if b"written and read back" in line:
            break
    p.stdout.close()                                # the connection drops here
    return p.wait()

def changed(a, b):
    p = subprocess.run([sys.executable, "gpt-check.py", "diff", a, b], capture_output=True, text=True)
    if p.returncode:
        return None                                 # a table is not valid
    return len([l for l in p.stdout.splitlines() if "->" in l])

make("out-ref")
p = subprocess.run(args(new, "out-ref"), capture_output=True, text=True)
if p.returncode:
    raise SystemExit("the reference run failed: " + p.stderr.strip())
failed = 0
for name, binary in (("old", old), ("new", new)):
    if not binary:
        continue
    for case, fn in (("nobody reads", nobody_reading), ("the reader leaves part way", reader_leaves)):
        d = "out-" + name; make(d)
        rc = fn(binary, d)
        short = changed("out-ref", d)
        ok = rc == 0 and short == 0
        how = "exit %d" % rc if rc >= 0 else "killed by signal %d" % -rc
        tables = "a table is not valid" if short is None else ("finished" if short == 0 else "%d fields short of a finished change" % short)
        print("%s program, %s: %s, %s%s" % (name, case, how, tables, "" if name == "old" else ("  PASS" if ok else "  FAIL")))
        if name == "new" and not ok:
            failed += 1
for d in ("out-ref", "out-old", "out-new"):
    shutil.rmtree(d, ignore_errors=True)
sys.exit(1 if failed else 0)
