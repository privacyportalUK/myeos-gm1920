#!/usr/bin/env python3
"""report.py: what an upgrade changes, read from files. Runs on the phone; on-phone.sh calls it.

  report.py at-risk DB AUDIT-SYSTEM AUDIT-BACKUP PLAN
        Before an upgrade: the files changed by hand that belong to a package the upgrade replaces.
        DB is apk's record (/lib/apk/db/installed), the two AUDIT files are `apk audit --system` and
        `apk audit --backup` as printed, PLAN has "kind name old new" lines.
  report.py trial LIVE TRIAL DB AUDIT-SYSTEM LOG KEEP-ORIGINS
        After a trial: what the upgrade in the copy TRIAL changed against the running system LIVE, and
        whether the programs the upgrade did not replace (those of the packages MyeOS builds itself,
        named by source in KEEP-ORIGINS, and those in no package) still find their libraries in TRIAL.
        Exit 1 when apk's log has errors or one of those programs no longer loads.
  report.py etc-changes BEFORE-ETC ETC
        After the real upgrade: what differs in ETC from the copy made before it, as lines for
        rollback.sh: "C path" changed, "A path" added, "D path" deleted.

Changes nothing. `--selftest` runs it on small made-up trees.
"""
import filecmp, fnmatch, os, re, stat, subprocess, sys, tempfile

# Files that packages' scripts write anew at every install: not anybody's work lost.
GENERATED = [
    "boot/initramfs", "boot/boot.img", "boot/*.dtb", "etc/ld.so.cache", "etc/ssl/certs/*", "etc/ca-certificates.conf",
    "usr/lib/udev/hwdb.bin", "etc/udev/hwdb.bin", "usr/lib/gio/modules/giomodule.cache",
    "usr/lib/gdk-pixbuf-2.0/*/loaders.cache", "usr/lib/gtk-*/*/immodules.cache", "usr/lib/modules/*/modules.*",
    "usr/share/applications/mimeinfo.cache", "usr/share/glib-2.0/schemas/gschemas.compiled",
    "usr/share/icons/*/icon-theme.cache", "usr/share/mime/*", "usr/share/fonts/*", "usr/share/info/dir",
    "usr/share/cracklib/*", "usr/lib/systemd/catalog/database",
    "etc/apk/world", "etc/group-", "etc/passwd-", "etc/shadow-", "usr/lib/apk/db/*",
]


_real = {}


def canon(root, path):
    """path with its folder named as where it leads under root: apk records usr/sbin/x for what is
    usr/bin/x on a merged /usr."""
    folder, name = os.path.split(path)
    key = (root, folder)
    if key not in _real:
        base = os.path.realpath(root)
        _real[key] = os.path.relpath(os.path.realpath(os.path.join(base, folder)), base) if folder else ""
    return os.path.join(_real[key], name) if _real[key] not in ("", ".") else name


def owners(db, root):
    """apk's record: {path: package} for every file a package installed, paths as canon() names them."""
    own, pkg, folder = {}, None, ""
    with open(db, errors="replace") as f:
        for line in f:
            tag, val = line[:2], line[2:].rstrip("\n")
            if tag == "P:":
                pkg = val
            elif tag == "F:":
                folder = val
            elif tag == "R:":
                own[canon(root, folder + "/" + val if folder else val)] = pkg
    return own


def origins(db):
    """{package: the source package it was built from}."""
    out, pkg = {}, None
    with open(db, errors="replace") as f:
        for line in f:
            if line.startswith("P:"):
                pkg = line[2:].rstrip("\n")
            elif line.startswith("o:"):
                out[pkg] = line[2:].rstrip("\n")
    return out


def is_elf(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def link_errors(root, rel):
    """What the C library's loader says is missing for a program or library in root: [] when it loads."""
    try:
        p = subprocess.run(["chroot", root, "/usr/bin/ldd", "/" + rel], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return ["could not be checked: %s" % e]
    text = (p.stdout + p.stderr).decode(errors="replace")
    return [l.strip() for l in text.splitlines() if re.match(r"\s*Error (loading shared library|relocating) ", l)]


def plan_names(path):
    return {l.split()[1] for l in open(path) if len(l.split()) >= 2}


def audit(path, root):
    """`apk audit` lines as (letter, path), paths as canon() names them."""
    out = []
    for l in open(path, errors="replace"):
        if len(l) > 2 and l[1] == " ":
            out.append((l[0], canon(root, l[2:].rstrip("\n"))))
    return out


def same(a, b):
    sa, sb = os.lstat(a), os.lstat(b)
    if stat.S_IFMT(sa.st_mode) != stat.S_IFMT(sb.st_mode):
        return False
    if stat.S_ISLNK(sa.st_mode):
        return os.readlink(a) == os.readlink(b)
    if not stat.S_ISREG(sa.st_mode):
        return True
    if stat.S_IMODE(sa.st_mode) != stat.S_IMODE(sb.st_mode) or (sa.st_uid, sa.st_gid) != (sb.st_uid, sb.st_gid):
        return False
    if sa.st_size != sb.st_size:
        return False
    if sa.st_mtime_ns == sb.st_mtime_ns:
        return True  # a copy made with cp -a keeps the time: same size and time is the same file
    return filecmp.cmp(a, b, shallow=False)


def real_dir(p):
    return os.path.isdir(p) and not os.path.islink(p)


def compare(a, b, rel=""):
    """(letter, path) for what differs in b from a: C changed, A only in b, D only in a.
    A folder on one side only is one entry; what is under a mount point of a is not looked at."""
    da, db = os.path.join(a, rel), os.path.join(b, rel)
    na, nb = set(os.listdir(da)), set(os.listdir(db))
    for n in sorted(na | nb):
        r = os.path.join(rel, n) if rel else n
        pa, pb = os.path.join(a, r), os.path.join(b, r)
        if n not in nb:
            yield "D", r
        elif n not in na:
            yield "A", r
        elif real_dir(pa) and real_dir(pb):
            yield from compare(a, b, r)
        elif real_dir(pa) != real_dir(pb) or not same(pa, pb):
            yield "C", r


def files_under(root, rel):
    """rel itself, or every file and link under it when it is a folder."""
    p = os.path.join(root, rel)
    if not real_dir(p):
        yield rel
        return
    for d, _, names in os.walk(p):
        for n in names:
            yield os.path.relpath(os.path.join(d, n), root)


def generated(path):
    return any(fnmatch.fnmatch(path, g) for g in GENERATED)


def show(title, items, limit=40):
    if not items:
        return
    print("%s (%d)" % (title, len(items)))
    for i in items[:limit]:
        print("  " + i)
    if len(items) > limit:
        print("  ... and %d more" % (len(items) - limit))


def initramfs_names(path):
    for tool in (["zstd", "-dc"], ["gzip", "-dc"], ["cat"]):
        try:
            data = subprocess.run(tool + [path], capture_output=True).stdout
            p = subprocess.run(["cpio", "-t"], input=data, capture_output=True)
        except OSError:
            continue
        names = set(p.stdout.decode(errors="replace").split("\n")) - {""}
        if len(names) > 10:
            return names
    return None


def at_risk(db, audit_system, audit_backup, plan, root="/"):
    own, names = owners(db, root), plan_names(plan)
    lost = sorted(p for k, p in audit(audit_system, root) if k == "U" and own.get(p) in names)
    conf = sorted("%s (%s)" % (p, own[p]) for k, p in audit(audit_backup, root) if k == "U" and own.get(p) in names)
    show("STOP: package files changed by hand that the upgrade would overwrite", ["%s (%s)" % (p, own[p]) for p in lost])
    show("configuration changed on this phone, in packages the upgrade replaces: kept as it is, "
         "the package's new version arrives beside it as .apk-new", conf)
    if not lost and not conf:
        print("none belongs to a package the upgrade replaces")
    return 1 if lost else 0


def trial(live, root, db, audit_system, log, keep):
    own = owners(db, live)
    hand = {p for k, p in audit(audit_system, live) if k == "U"}
    text = open(log, errors="replace").read().splitlines()
    errors = [l for l in text if l.startswith("ERROR") or " ERROR: " in l]
    warnings = [l for l in text if l.startswith("WARNING")]
    done = {}
    for l in text:
        m = re.match(r"\( *\d+/\d+\) (Upgrading|Installing|Purging|Downgrading|Replacing|Reinstalling) ", l)
        if m:
            done[m.group(1)] = done.get(m.group(1), 0) + 1
    print("apk: " + (", ".join("%s %d" % kv for kv in sorted(done.items())) or "did nothing"))
    show("apk's errors", errors)
    show("apk's warnings", warnings)
    # the packages' own words; mkinitfs's step-by-step log (lines with a time) is left to the log itself
    show("messages from the packages' scripts",
         [l for l in text if l.startswith("*") and l.strip("* ") and not re.match(r"\* \d\d:\d\d:\d\d\.\d+ ", l)], 60)

    changed, added, removed = [], [], []
    for top in ("usr", "etc", "boot"):
        if not os.path.isdir(os.path.join(root, top)):
            continue
        for k, p in compare(live, root, top):
            if top == "boot" and p == "boot/lost+found":
                continue
            {"C": changed, "A": added, "D": removed}[k].append(p)
    n_added = sum(1 for p in added for _ in files_under(root, p))
    n_removed = sum(1 for p in removed for _ in files_under(live, p))
    print("files: %d changed, %d added, %d removed" % (len(changed), n_added, n_removed))

    # what nobody's package owned and the upgrade wrote over or took away
    untracked = [p for p in changed if p not in own]
    untracked += [f for p in removed for f in files_under(live, p) if f not in own]
    regen = sorted(p for p in untracked if generated(p))
    look = sorted(p for p in untracked if not generated(p))
    show("LOOK AT: files that belong to no package and that the upgrade replaced or removed", look, 60)
    if regen:
        print("written anew by the packages' scripts, as at every install: %d files" % len(regen))
    show("LOOK AT: package files changed by hand that the upgrade overwrote",
         sorted("%s (%s)" % (p, own.get(p, "?")) for p in changed if p in hand))
    show("configuration kept as it is on this phone; the package's new version is beside it",
         sorted(p for p in added if p.endswith(".apk-new")))

    def unit_link(p, where):
        return (re.match(r"(etc|usr/lib)/systemd/(system|user)/.*\.(wants|requires)/", p)
                and os.path.islink(os.path.join(where, p)))
    show("units the upgrade switches on", sorted(f for p in added for f in files_under(root, p) if unit_link(f, root)))
    show("units the upgrade switches off", sorted(f for p in removed for f in files_under(live, p) if unit_link(f, live)))
    show("units masked or unmasked in /etc", sorted(
        p for p in changed + added + removed if re.match(r"etc/systemd/(system|user)/[^/]+$", p)))

    a, b = os.path.join(live, "boot/initramfs"), os.path.join(root, "boot/initramfs")
    if os.path.exists(a) and os.path.exists(b) and not filecmp.cmp(a, b, shallow=False):
        na, nb = initramfs_names(a), initramfs_names(b)
        if na is None or nb is None:
            print("initramfs: made anew by the trial; its list of files could not be read")
        else:
            print("initramfs: made anew by the trial: %d files, %d before" % (len(nb), len(na)))
            show("  no longer in it", sorted(na - nb), 20)
            show("  new in it", sorted(nb - na), 20)
    elif os.path.exists(b):
        print("initramfs: not made anew by the trial")

    # Programs the upgrade left as they were, against the libraries it brought: those of MyeOS's own
    # packages (built against the old ones) and those in no package (built or copied by hand).
    kept = {l.strip() for l in open(keep) if l.strip()}
    mine = {p for p, o in origins(db).items() if o in kept}
    now = owners(os.path.join(root, "usr/lib/apk/db/installed"), root)
    todo = sorted(p for p, pkg in now.items() if pkg in mine and p.startswith("usr/"))
    for top in ("usr/bin", "usr/libexec", "usr/local", "usr/lib"):
        for d, dirs, names in os.walk(os.path.join(root, top)):
            if top == "usr/lib":
                dirs[:] = [x for x in dirs if x not in ("modules", "firmware", "debug") and not x.startswith("python")]
            for n in names:
                r = os.path.relpath(os.path.join(d, n), root)
                if r not in now:
                    todo.append(r)
    broken, checked = [], 0
    for r in sorted(set(todo)):
        full = os.path.join(root, r)
        if os.path.islink(full) or not os.path.isfile(full) or not is_elf(full):
            continue
        checked += 1
        for e in link_errors(root, r):
            broken.append("%s: %s" % (r, e))
    print("programs and libraries of MyeOS's own packages and of no package, against the upgraded libraries: "
          "%d checked, %d no longer load" % (checked, len({b.split(":")[0] for b in broken})))
    show("STOP: no longer load", broken, 60)
    return 1 if errors or broken else 0


def etc_changes(before, etc):
    for k, p in compare(before, etc):
        print(k, p)
    return 0


def selftest():
    t = tempfile.mkdtemp()
    def put(path, text, mode=0o644):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").write(text)
        os.chmod(path, mode)
    for root in ("live", "trial"):
        put(t + "/%s/usr/bin/tool" % root, "v1" if root == "live" else "v2")
        put(t + "/%s/usr/lib/same" % root, "same")
        put(t + "/%s/usr/libexec/mine" % root, "by hand" if root == "live" else "from a package")
        put(t + "/%s/etc/a.conf" % root, "a")
        put(t + "/%s/usr/share/mime/types" % root, "cache " + root)
    put(t + "/live/usr/lib/gone/x", "x")
    for root in ("live", "trial"):
        os.symlink("bin", t + "/%s/usr/sbin" % root)
    put(t + "/trial/etc/a.conf.apk-new", "new")
    put(t + "/trial/usr/lib/new/y", "y")
    os.makedirs(t + "/trial/etc/systemd/system/multi-user.target.wants")
    os.symlink("/usr/lib/systemd/system/bolt.service", t + "/trial/etc/systemd/system/multi-user.target.wants/bolt.service")
    os.utime(t + "/trial/usr/lib/same", ns=(1, os.lstat(t + "/live/usr/lib/same").st_mtime_ns))
    put(t + "/db", "P:tool\nF:usr/sbin\nR:tool\nF:usr/lib\nR:same\n\nP:gone\nF:usr/lib/gone\nR:x\n\nP:mime\nF:etc\nR:a.conf\n")
    put(t + "/audit", "U usr/sbin/tool\nU usr/lib/modules/1/a.ko\n")
    put(t + "/audit-b", "U etc/a.conf\nA etc/other\n")
    put(t + "/plan", "Upgrading tool 1 2\nUpgrading mime 1 2\nInstalling bolt - 1\n")
    put(t + "/keep", "tool\n")
    put(t + "/trial/usr/lib/apk/db/installed", "P:tool\no:tool\nF:usr/sbin\nR:tool\n")
    put(t + "/live/usr/lib/apk/db/installed", "P:tool\no:tool\nF:usr/sbin\nR:tool\n")
    put(t + "/log", "(1/2) Upgrading tool (1 -> 2)\n(2/2) Installing bolt (1)\nExecuting busybox.trigger\nOK: 1 MiB in 2 packages\n")
    got = sorted(compare(t + "/live", t + "/trial"))
    want = [("A", "etc/a.conf.apk-new"), ("A", "etc/systemd"), ("A", "usr/lib/new"), ("C", "usr/bin/tool"),
            ("C", "usr/libexec/mine"), ("C", "usr/share/mime/types"), ("D", "usr/lib/gone")]
    bad = []
    if got != want:
        bad.append("compare: %r" % (got,))
    class Cap:
        def __init__(self): self.s = ""
        def write(self, x): self.s += x
        def flush(self): pass
    def out(fn, *a):
        cap, old = Cap(), sys.stdout
        sys.stdout = cap
        try:
            rc = fn(*a)
        finally:
            sys.stdout = old
        return rc, cap.s
    rc, s = out(at_risk, t + "/db", t + "/audit", t + "/audit-b", t + "/plan", t + "/live")
    if rc != 1 or "usr/bin/tool (tool)" not in s or "etc/a.conf (mime)" not in s or "a.ko" in s:
        bad.append("at-risk: %d %r" % (rc, s))
    rc, s = out(trial, t + "/live", t + "/trial", t + "/db", t + "/audit", t + "/log", t + "/keep")
    for need in ("apk: Installing 1, Upgrading 1", "files: 3 changed, 3 added, 1 removed", "usr/libexec/mine",
                 "written anew by the packages' scripts, as at every install: 1 files", "usr/bin/tool (tool)",
                 "etc/a.conf.apk-new", "multi-user.target.wants/bolt.service", "0 checked, 0 no longer load"):
        if need not in s:
            bad.append("trial lacks %r in %r" % (need, s))
    if rc != 0 or "usr/lib/gone/x" in s:
        bad.append("trial: exit %d, or a package's own removed file was reported" % rc)
    put(t + "/log", "ERROR: tool-2: failed to execute post-upgrade script\n")
    rc, s = out(trial, t + "/live", t + "/trial", t + "/db", t + "/audit", t + "/log", t + "/keep")
    if rc != 1 or "apk's errors (1)" not in s:
        bad.append("trial with an error: %d %r" % (rc, s))
    rc, s = out(etc_changes, t + "/live/etc", t + "/trial/etc")
    if s != "A a.conf.apk-new\nA systemd\n":
        bad.append("etc-changes: %r" % s)
    import shutil
    shutil.rmtree(t)
    for b in bad:
        print("FAIL: " + b)
    print("report.py selftest: %s" % ("%d failed" % len(bad) if bad else "passed"))
    return 1 if bad else 0


def main(argv):
    if argv[1:] == ["--selftest"]:
        return selftest()
    if len(argv) == 6 and argv[1] == "at-risk":
        return at_risk(*argv[2:])
    if len(argv) == 8 and argv[1] == "trial":
        return trial(*argv[2:])
    if len(argv) == 4 and argv[1] == "etc-changes":
        return etc_changes(*argv[2:])
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
