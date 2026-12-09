#!/usr/bin/env python3
"""check.py: every check this repository has, in one command.

    tools/check.py                 syntax, packages, identifiers, the tools' index, and the tests that run anywhere
    tools/check.py --quick         the same without the tests (what the pre-push hook runs)
    tools/check.py --phone [HOST]  also what needs the phone (default HOST: myeos): the tests in its own
                                   shell, the Rust programs built without a warning, the self-tests
    tools/check.py --history       the identifier checks over every commit, not only the files as they are
    tools/check.py --install-hook  link tools/hooks/pre-push into .git/hooks
    tools/check.py --collect [HOST] [--add KIND VALUE]...
                                   write the private list of this phone's identifiers (below)

What is checked:
  syntax       every shell script (sh -n, bash -n), Python file and JSON file that git tracks
  packages     every APKBUILD: its checksums are there, match the files, and are in the order of its
               sources (abuild pairs them by position); no SKIP for a file that is here
  identifiers  nothing that names one phone or one person: MAC addresses, IMEI- and SIM-like numbers,
               UUIDs, public IP addresses, private keys (patterns; tools/check-allow.txt lists the
               harmless ones), and, word for word, every entry of the private list
  index        every file under tools/ is named in the nearest README.md at or above its folder, and every
               folder there in tools/README.md, whose last section has the rule
  commits      (pre-push, and --history) no AI attribution lines, and the project's author address
  tests        the scripted tests; with --phone the ones that need Linux, busybox or root

The private list is ~/.config/myeos/never-publish.txt (or $MYEOS_NEVER_PUBLISH): one "kind<TAB>value" a
line, never in the repository. --collect fills it from the phone (serial numbers, IMEI, SIM numbers,
network addresses, disk and partition UUIDs, saved Wi-Fi names) without showing any of them; --add puts
in what the phone cannot know (a server's address, a private e-mail address). Without the list the
word-for-word check is skipped and says so.

Exit status 0 when everything passed. Needs git, sh, bash and Python 3.8 or later; nothing is installed.
"""
import ast, hashlib, io, json, os, re, shutil, subprocess, sys, tarfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(REPO)
NEVER = os.environ.get("MYEOS_NEVER_PUBLISH", os.path.expanduser("~/.config/myeos/never-publish.txt"))
ALLOW = "tools/check-allow.txt"
AUTHOR_EMAILS = {"privacyportal@mail.com"}
ATTRIBUTION = re.compile(r"(?im)^\s*co-authored-by:.*(claude|anthropic|copilot|chatgpt|openai)|generated with .{0,40}(claude|copilot|chatgpt)")

failures = []

def report(ok, name, detail="", lines=()):
    print("%-5s %s%s" % ("ok" if ok else "FAIL", name, (" (" + detail + ")") if detail else ""))
    for l in lines:
        print("        " + l)
    if not ok:
        failures.append(name)

def git(*args, **kw):
    return subprocess.run(["git", *args], capture_output=True, text=True, errors="replace", **kw).stdout

def tracked():
    return [f for f in git("ls-files", "-z").split("\0") if f and os.path.isfile(f)]

def text_of(path):
    """A tracked file's text, or None for a binary file."""
    with open(path, "rb") as f:
        data = f.read()
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", "replace")

# ---------------------------------------------------------------- syntax

def shebang(path):
    try:
        with open(path, "rb") as f:
            first = f.readline(200).decode("utf-8", "replace")
    except OSError:
        return ""
    return first.strip() if first.startswith("#!") else ""

def check_syntax(files):
    bad, n_sh, n_py, n_json = [], 0, 0, 0
    for f in files:
        sb = shebang(f)
        base = os.path.basename(f)
        shell = None
        if re.search(r"\b(ba)?sh\b|\bash\b", sb) and "openrc-run" not in sb:
            shell = "bash" if "bash" in sb else "sh"
        elif base == "APKBUILD":
            shell = "sh"
        if shell:
            n_sh += 1
            p = subprocess.run([shell, "-n", f], capture_output=True, text=True)
            if p.returncode:
                bad.append("%s: %s" % (f, p.stderr.strip().splitlines()[-1] if p.stderr.strip() else "syntax error"))
        elif f.endswith(".py") or "python" in sb:
            n_py += 1
            try:
                ast.parse(open(f, encoding="utf-8").read(), f)
            except SyntaxError as e:
                bad.append("%s:%s: %s" % (f, e.lineno, e.msg))
        elif f.endswith(".json"):
            n_json += 1
            try:
                json.load(open(f, encoding="utf-8"))
            except ValueError as e:
                bad.append("%s: %s" % (f, e))
    report(not bad, "syntax", "%d shell, %d Python, %d JSON files" % (n_sh, n_py, n_json), bad)

# ---------------------------------------------------------------- packages

def apkbuild_var(text, name):
    m = re.search(r'(?m)^%s="([^"]*)"' % re.escape(name), text) or re.search(r"(?m)^%s=(\S*)" % re.escape(name), text)
    return m.group(1) if m else ""

def check_packages(files):
    bad, n = [], 0
    for a in [f for f in files if os.path.basename(f) == "APKBUILD"]:
        n += 1
        d = os.path.dirname(a)
        t = open(a, encoding="utf-8").read()
        # every one-line NAME=value or NAME="value" at the start of a line, for the names used in source=
        # (a value may use other names, as in pkgname=linux-$_flavor; a command substitution is left alone)
        simple = {m.group(1): m.group(2) if m.group(2) is not None else m.group(3)
                  for m in re.finditer(r'(?m)^(\w+)=(?:"([^"\n(]*)"|([^\s"\'(]*))[ \t]*(?:#.*)?$', t)}
        def expand(s):
            for _ in range(3):
                s = re.sub(r"\$\{?(\w+)\}?", lambda m: simple.get(m.group(1), m.group(0)), s)
            return s
        sources = []
        for s in apkbuild_var(t, "source").split():
            s = expand(s)
            name = s.split("::")[0] if "::" in s else s.rsplit("/", 1)[-1]
            sources.append(name)
        sums = [l.split() for l in apkbuild_var(t, "sha512sums").strip().splitlines() if l.strip()]
        if any(len(x) != 2 for x in sums):
            bad.append("%s: a sha512sums line is not 'checksum  name'" % a)
            continue
        names = [x[1] for x in sums]
        if names != sources:
            missing = [s for s in sources if s not in names]
            extra = [s for s in names if s not in sources]
            if missing or extra:
                bad.append("%s: sources without a checksum: %s; checksums without a source: %s" % (a, missing or "none", extra or "none"))
            else:
                first = next(i for i, (x, y) in enumerate(zip(names, sources)) if x != y)
                bad.append("%s: checksums are not in the order of the sources (from '%s'); abuild pairs them by position" % (a, sources[first]))
            continue
        for h, name in sums:
            path = os.path.join(d, name)
            if not os.path.isfile(path):
                continue                    # fetched or generated at build time: not here to check
            if h == "SKIP":
                bad.append("%s: SKIP for %s, which is in the repository" % (a, name))
            elif hashlib.sha512(open(path, "rb").read()).hexdigest() != h:
                bad.append("%s: the checksum for %s is stale" % (a, name))
        for s in expand(apkbuild_var(t, "install")).split():
            if not os.path.isfile(os.path.join(d, s)):
                bad.append("%s: install script %s is missing" % (a, s))
    report(not bad, "packages", "%d APKBUILDs" % n, bad)

# ---------------------------------------------------------------- identifiers

def luhn(digits):
    total = 0
    for i, c in enumerate(reversed(digits)):
        d = int(c)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0

PRIVATE_NETS = re.compile(r"^(0\.|10\.|127\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.|192\.168\.|22[4-9]\.|23\d\.|24\d\.|25[0-5]\.|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.)")
PATTERNS = [
    ("mac", re.compile(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:])")),
    ("imei-like", re.compile(r"(?<![0-9A-Za-z.])\d{15}(?![0-9A-Za-z])")),
    ("sim-like", re.compile(r"(?<![0-9A-Za-z.])89\d{17,18}(?![0-9A-Za-z])")),
    ("uuid", re.compile(r"(?<![0-9A-Fa-f-])[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}(?![0-9A-Fa-f-])")),
    ("ipv4", re.compile(r"(?<![0-9.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![0-9.])")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]

def load_allow():
    allow = {}
    if os.path.isfile(ALLOW):
        for line in open(ALLOW, encoding="utf-8"):
            line = line.split("#", 1)[0].strip()
            if ":" in line:
                kind, rx = line.split(":", 1)
                allow.setdefault(kind.strip(), []).append(re.compile(rx.strip(), re.I))
    return allow

def harmless(kind, value, allow):
    v = value.lower()
    if kind == "mac" and v in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
        return True
    if kind == "uuid" and set(v) <= set("0-"):
        return True
    if kind == "ipv4" and PRIVATE_NETS.match(v):
        return True
    if kind == "imei-like" and not luhn(v):
        return False                        # not an IMEI, but 15 digits standing alone is still worth a look
    return any(rx.fullmatch(value) for rx in allow.get(kind, []))

def load_never():
    """The private list as (kind, compiled alternation) or None."""
    if not os.path.isfile(NEVER):
        return None
    kinds = {}
    for line in open(NEVER, encoding="utf-8"):
        line = line.rstrip("\n")
        if not line or line.startswith("#") or "\t" not in line:
            continue
        kind, value = line.split("\t", 1)
        value = value.strip()
        if len(value) >= 4:
            kinds[value.lower()] = kind
    if not kinds:
        return None
    alt = "|".join(re.escape(v) for v in sorted(kinds, key=len, reverse=True))
    return kinds, re.compile(r"(?<![0-9A-Za-z])(?:%s)(?![0-9A-Za-z])" % alt, re.I)

def scan_text(where, text, allow, never, found):
    """where: a function from a 1-based line number to "file:line"."""
    for no, line in enumerate(text.splitlines(), 1):
        for kind, rx in PATTERNS:
            for m in rx.finditer(line):
                if not harmless(kind, m.group(0), allow):
                    # shown: these are unknown values that only look like identifiers, so the reader can judge
                    found.append("%s: looks like a %s: %s" % (where(no), kind, m.group(0)))
        if never:
            kinds, rx = never
            for m in rx.finditer(line):
                # never shown: this one is known to be private
                found.append("%s: an entry of the private list (%s)" % (where(no), kinds[m.group(0).lower()]))

def check_identifiers(files):
    allow, never, found, n = load_allow(), load_never(), [], 0
    for f in files:
        if f == ALLOW:
            continue
        t = text_of(f)
        if t is None:
            continue
        n += 1
        scan_text(lambda no, f=f: "%s:%d" % (f, no), t, allow, never, found)
    note = "%d text files; " % n + ("%d private entries" % len(never[0]) if never else "NO private list at %s: word-for-word check skipped" % NEVER)
    report(not found, "identifiers", note, found[:40])

# ---------------------------------------------------------------- index

def named(text, name):
    """Is this file name in the text, as a name of its own? ("a.sh" is not named by "a.sh.in" or "xa.sh")"""
    return re.search(r"(?<![A-Za-z0-9_.-])" + re.escape(name) + r"(?![A-Za-z0-9_-]|\.[A-Za-z0-9])", text) is not None

def named_dir(text, name):
    """The same for a folder written with its slash; what follows the slash does not matter."""
    return re.search(r"(?<![A-Za-z0-9_.-])" + re.escape(name), text) is not None

def check_index(files):
    """tools/ stays findable: every file is named in the nearest README.md at or above its folder. A folder's
    own README may cover a whole sub-folder by naming it with its slash, and a numbered patch beside it by
    its number. tools/README.md, the last stop, must name every folder directly under tools/, and each file
    of a folder with no README of its own by its path from tools/."""
    tools = [f for f in files if f.startswith("tools/")]
    readmes = {os.path.dirname(f): text_of(f) or "" for f in tools if os.path.basename(f) == "README.md"}
    if "tools" not in readmes:
        report(False, "index", "", ["tools/README.md is missing"])
        return
    def nearest(d):
        while d not in readmes:
            d = os.path.dirname(d)
        return d
    bad, n = [], 0
    for d in sorted({f.split("/")[1] for f in tools if f.count("/") >= 2}):
        if not named_dir(readmes["tools"], d + "/"):
            bad.append("tools/README.md does not name the folder %s/" % d)
    for f in tools:
        d, base = os.path.split(f)
        if base == "README.md":
            if d != "tools":                # a folder's own page must be reachable from the one above
                up = nearest(os.path.dirname(d))
                rel = os.path.relpath(d, up) + "/"
                if not named_dir(readmes[up], rel):
                    bad.append("%s/README.md does not name %s, which has a README of its own" % (up, rel))
            continue
        n += 1
        up = nearest(d)
        rel, text = os.path.relpath(f, up), readmes[up]
        ok = named(text, rel)
        if not ok and up != "tools":
            parts = rel.split("/")
            ok = any(named_dir(text, "/".join(parts[:i]) + "/") for i in range(1, len(parts)))
            number = re.match(r"(\d{4})-.*\.patch$", rel)
            if not ok and number:
                ok = named(text, number.group(1))
        if not ok:
            bad.append("%s is not named in %s/README.md" % (f, up))
    report(not bad, "index", "%d files under tools/, %d READMEs" % (n, len(readmes)), bad[:40])

# ---------------------------------------------------------------- commits

def added_lines(rev_args):
    """(commit, file, line number, text) for every line the commits add."""
    out = git("log", "-p", "-U0", "--no-color", "--no-renames", "--format=commit %H", *rev_args)
    commit = path = None
    no = 0
    for line in out.splitlines():
        if line.startswith("commit ") and len(line) == 47:
            commit = line[7:]
        elif line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@ "):
            m = re.match(r"@@ -\S+ \+(\d+)", line)
            no = int(m.group(1)) - 1 if m else 0
        elif line.startswith("+") and not line.startswith("+++"):
            no += 1
            if path and path != ALLOW:
                yield commit, path, no, line[1:]

def check_commits(rev_args, what):
    allow, never, found = load_allow(), load_never(), []
    for commit, path, no, text in added_lines(rev_args):
        scan_text(lambda _no, c=commit, p=path, n=no: "%s %s:%d" % (c[:9], p, n), text, allow, never, found)
    found = sorted(set(found))
    n = 0
    for rec in git("log", "--format=%H%x00%ae%x00%ce%x00%B%x01", *rev_args).split("\x01"):
        rec = rec.strip("\n")
        if not rec:
            continue
        n += 1
        h, ae, ce, body = rec.split("\0", 3)
        if ATTRIBUTION.search(body):
            found.append("%s: its message has an AI attribution line" % h[:9])
        for who, mail in (("author", ae), ("committer", ce)):
            if mail not in AUTHOR_EMAILS:
                found.append("%s: the %s address is not the project's (%s)" % (h[:9], who, ", ".join(sorted(AUTHOR_EMAILS))))
    report(not found, what, "%d commits" % n, found[:40])

# ---------------------------------------------------------------- tests

LOCAL_TESTS = [
    ["sh", "pmaports/main/myeos-security/test-myeos-ssh.sh"],
    ["sh", "pmaports/main/myeos-power/test-charge-hold.sh"],
    ["sh", "pmaports/main/myeos-modem/test-data-back.sh"],
    ["sh", "pmaports/main/myeos-modem/test-carrier-switch.sh"],
    [sys.executable, "pmaports/main/myeos-call-audio/call-audio", "--selftest"],
    [sys.executable, "pmaports/main/myeos-call-audio/alert-slider", "--selftest"],
    [sys.executable, "pmaports/main/myeos-call-audio/ear-watch", "--selftest"],
    [sys.executable, "tools/proximity/ssc-watch.py", "--selftest"],
    [sys.executable, "pmaports/main/myeos-modem/ims-settings", "--selftest"],
    # the call screen's logic, where there is a JavaScript to run it with (the phone has gjs)
    *([["node", "pmaports/main/myeos-call-audio/test-call-screen.js"]] if shutil.which("node") else []),
    ["sh", "tools/upgrade/test-rollback.sh"],
    [sys.executable, "tools/upgrade/report.py", "--selftest"],
    [sys.executable, "tools/5g/sip-log.py", "--selftest"],
]

def check_tests():
    for cmd in LOCAL_TESTS:
        p = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        out = (p.stdout + p.stderr).strip().splitlines()
        report(p.returncode == 0, "test " + " ".join(cmd[1:]), out[-1] if out else "no output",
               [l for l in out if "FAIL" in l][:10] if p.returncode else ())

PHONE_SCRIPT = r'''
set -u
cd "$1" || exit 1
run() { # NAME COMMAND...: one RESULT line, with the last line of output
	name=$1; shift
	out=$("$@" 2>&1); rc=$?
	printf 'RESULT\t%s\t%s\t%s\n' "$name" "$rc" "$(printf '%s' "$out" | tail -n 1 | cut -c1-90)"
	[ "$rc" = 0 ] || printf '%s\n' "$out" | grep -E 'FAIL|error|warning' | head -n 8 | sed 's/^/DETAIL\t/'
}
run "test-myeos-ssh.sh (busybox ash)" busybox ash pmaports/main/myeos-security/test-myeos-ssh.sh
run "test-charge-hold.sh (busybox ash)" busybox ash pmaports/main/myeos-power/test-charge-hold.sh
run "test-data-back.sh (busybox ash)" busybox ash pmaports/main/myeos-modem/test-data-back.sh
run "test-carrier-switch.sh (busybox ash)" busybox ash pmaports/main/myeos-modem/test-carrier-switch.sh
run "test-initramfs-functions.sh (root)" sudo -n busybox ash pmaports/main/myeos-boost/test-initramfs-functions.sh
run "test-rollback.sh (busybox ash)" busybox ash tools/upgrade/test-rollback.sh
run "report.py --selftest" python3 tools/upgrade/report.py --selftest
run "sahara-selftest.py" python3 tools/5g/sahara-selftest.py
run "low-power-session --selftest" python3 pmaports/main/myeos-power/low-power-session --selftest
run "call-audio --selftest" python3 pmaports/main/myeos-call-audio/call-audio --selftest
run "alert-slider --selftest" python3 pmaports/main/myeos-call-audio/alert-slider --selftest
run "ear-watch --selftest" python3 pmaports/main/myeos-call-audio/ear-watch --selftest
run "ssc-watch.py --selftest" python3 tools/proximity/ssc-watch.py --selftest
run "ims-settings --selftest" python3 pmaports/main/myeos-modem/ims-settings --selftest
run "test-call-screen.js (gjs)" gjs -m pmaports/main/myeos-call-audio/test-call-screen.js
for c in pmaports/main/myeos-slot pmaports/main/myeos-boost tools/android/vendor-extra/myeos-carrier; do
	# a warning is a failure: the build prints "warning:" lines and still exits 0
	run "cargo build ${c##*/} (no warnings)" sh -c "cd $c && out=\$(cargo build --release --frozen 2>&1); rc=\$?; echo \"\$out\" | grep -B1 -A6 '^warning' | head -n 20; echo \"\$out\" | tail -n 1; [ \$rc = 0 ] && ! echo \"\$out\" | grep -q '^warning'"
done
if [ -d gpt-save ]; then
	cp tools/slot/gpt-check.py tools/slot/output-tests.py .
	run "output-tests.py (slot change with nobody reading)" python3 output-tests.py "$1/pmaports/main/myeos-slot/target/release/myeos-slot" "$1/pmaports/main/myeos-slot/slot.conf"
else
	printf 'SKIP\toutput-tests.py: no saved partition tables (GPT_SAVE=DIR on the computer)\n'
fi
'''

def check_phone(host, files):
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host]
    where = subprocess.run(ssh + ["mktemp -d /tmp/myeos-check.XXXXXX"], capture_output=True, text=True)
    if where.returncode:
        report(False, "phone", "no connection to " + host, [where.stderr.strip()[:200]])
        return
    tmp = where.stdout.strip()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for f in files:
            if f.startswith(("pmaports/main/", "tools/slot/", "tools/upgrade/", "tools/5g/sahara", "tools/proximity/",
                             "tools/android/vendor-extra/myeos-carrier/")):
                tar.add(f)
        save = os.environ.get("GPT_SAVE")
        if save and os.path.isdir(save):
            for n in sorted(os.listdir(save)):
                tar.add(os.path.join(save, n), arcname="gpt-save/" + n)
    subprocess.run(ssh + ["tar -xzf - -C " + tmp], input=buf.getvalue(), check=True)
    p = subprocess.run(ssh + ["sh -s -- " + tmp], input=PHONE_SCRIPT, capture_output=True, text=True, errors="replace")
    subprocess.run(ssh + ["rm -rf " + tmp])
    details, seen = [], 0
    pending = None
    def flush():
        nonlocal pending, details
        if pending:
            report(pending[1] == "0", "phone: " + pending[0], pending[2], details)
        pending, details = None, []
    for line in p.stdout.splitlines():
        parts = line.split("\t")
        if parts[0] == "RESULT" and len(parts) >= 4:
            flush(); pending = parts[1:4]; seen += 1
        elif parts[0] == "DETAIL":
            details.append(parts[1] if len(parts) > 1 else "")
        elif parts[0] == "SKIP":
            flush(); print("skip  phone: " + parts[1])
    flush()
    if not seen:
        report(False, "phone", "the checks did not run", (p.stderr.strip()[:300],))

# ---------------------------------------------------------------- the private list

COLLECT_SCRIPT = r'''
emit() { [ -n "$2" ] && printf '%s\t%s\n' "$1" "$2"; }
for w in $(cat /proc/cmdline); do
	case "$w" in
	androidboot.serialno=*) emit serial "${w#*=}" ;;
	pmos_boot_uuid=*|pmos_root_uuid=*) emit uuid "${w#*=}" ;;
	androidboot.*mac*=*|androidboot.btmacaddr=*) emit mac "${w#*=}" ;;
	esac
done
emit serial "$(cat /sys/devices/soc0/serial_number 2>/dev/null)"
emit machine-id "$(cat /etc/machine-id 2>/dev/null)"
for a in /sys/class/net/*/address /sys/class/bluetooth/*/address; do
	[ -r "$a" ] || continue
	v=$(cat "$a")
	case "$v" in 00:00:00:00:00:00|"") ;; *:*:*:*:*:*) emit mac "$v"; emit mac "$(echo "$v" | tr -d :)" ;; esac
done
# the Bluetooth controller's address is not in /sys on this phone
bluetoothctl show 2>/dev/null | sed -n 's/^Controller \([0-9A-Fa-f:]\{17\}\).*/\1/p' | while read -r v; do
	emit mac "$v"; emit mac "$(echo "$v" | tr -d :)"
done
blkid -s UUID -s PARTUUID -o value 2>/dev/null | while read -r v; do emit uuid "$v"; done
mm=$(mmcli -m any -K 2>/dev/null)
echo "$mm" | sed -n 's/^modem\.3gpp\.imei *: *//p; s/^modem\.generic\.equipment-identifier *: *//p' | sort -u | while read -r v; do emit imei "$v"; done
echo "$mm" | sed -n 's/^modem\.generic\.own-numbers\.value\[[0-9]*\] *: *//p' | while read -r v; do emit phone-number "$v"; emit phone-number "${v#+}"; done
sim=$(echo "$mm" | sed -n 's/^modem\.generic\.sim *: *//p')
[ -n "$sim" ] && [ "$sim" != "--" ] && mmcli -i "$sim" -K 2>/dev/null |
	sed -n 's/^sim\.properties\.imsi *: */imsi\t/p; s/^sim\.properties\.iccid *: */iccid\t/p; s/^sim\.properties\.eid *: */eid\t/p' | grep -v '\t--$'
for f in /etc/NetworkManager/system-connections/*; do
	[ -f "$f" ] || continue
	sed -n 's/^ssid=/wifi-name\t/p' "$f"
	sed -n 's/^seen-bssids=//p; s/^bssid=//p; s/^cloned-mac-address=//p; s/^mac-address=//p' "$f" | tr ',;' '\n\n' |
		grep -E '^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$' | while read -r v; do emit wifi-address "$v"; done
done
nmcli -t -f ACTIVE,BSSID dev wifi 2>/dev/null | sed -n 's/^yes://p' | sed 's/\\:/:/g' | while read -r v; do emit wifi-address "$v"; done
exit 0
'''
GENERIC = {"--", "unknown", "0", "none", "n/a", "00000000-0000-0000-0000-000000000000"}

def collect(host, extra):
    entries = {}
    if os.path.isfile(NEVER):
        for line in open(NEVER, encoding="utf-8"):
            line = line.rstrip("\n")
            if line and not line.startswith("#") and "\t" in line:
                kind, value = line.split("\t", 1)
                entries[value.strip()] = kind
    before = len(entries)
    counts = {}
    if host:
        p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host, "sudo -n sh -s"],
                           input=COLLECT_SCRIPT, capture_output=True, text=True, errors="replace")
        if p.returncode:
            sys.exit("could not read the phone's identifiers from %s" % host)
        for line in p.stdout.splitlines():
            if "\t" in line:
                kind, value = line.split("\t", 1)
                value = value.strip()
                if len(value) >= 4 and value.lower() not in GENERIC:
                    entries.setdefault(value, kind)
                    counts[kind] = counts.get(kind, 0) + 1
    for kind, value in extra:
        entries.setdefault(value.strip(), kind)
        counts[kind] = counts.get(kind, 0) + 1
    os.makedirs(os.path.dirname(NEVER), mode=0o700, exist_ok=True)
    fd = os.open(NEVER + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("# What must never be in the myeos-gm1920 repository, one \"kind<TAB>value\" a line.\n"
                "# Written by tools/check.py --collect; add lines by hand or with --add. Keep this file private.\n")
        for value, kind in sorted(entries.items(), key=lambda kv: (kv[1], kv[0])):
            f.write("%s\t%s\n" % (kind, value))
    os.replace(NEVER + ".new", NEVER)
    # counts by kind only: the values themselves are never printed
    print("%s: %d entries (%d before). Read this time: %s" % (NEVER, len(entries), before,
          ", ".join("%d %s" % (n, k) for k, n in sorted(counts.items())) or "nothing"))

# ---------------------------------------------------------------- main

def install_hook():
    hook = os.path.join(git("rev-parse", "--git-path", "hooks").strip(), "pre-push")
    target = os.path.relpath(os.path.join(REPO, "tools/hooks/pre-push"), os.path.dirname(os.path.abspath(hook)))
    if os.path.lexists(hook):
        if os.path.islink(hook) and os.readlink(hook) == target:
            print("the pre-push hook is already linked"); return
        sys.exit("%s is there already and is not this repository's: look at it first" % hook)
    os.makedirs(os.path.dirname(hook), exist_ok=True)
    os.symlink(target, hook)
    print("linked %s -> %s" % (hook, target))

def main():
    a = sys.argv[1:]
    if "-h" in a or "--help" in a:
        print(__doc__); return 0
    if "--install-hook" in a:
        install_hook(); return 0
    if "--collect" in a:
        i = a.index("--collect")
        host = a[i + 1] if len(a) > i + 1 and not a[i + 1].startswith("--") else "myeos"
        extra = [(a[j + 1], a[j + 2]) for j, x in enumerate(a) if x == "--add" and len(a) > j + 2]
        collect(None if "--no-phone" in a else host, extra); return 0
    files = tracked()
    if "--push" in a:
        # git's pre-push lines on stdin: <local ref> <local sha> <remote ref> <remote sha>
        zero = "0" * 40
        for line in sys.stdin.read().splitlines():
            parts = line.split()
            if len(parts) != 4 or parts[1] == zero:
                continue                    # a deleted branch: nothing goes out
            rng = [parts[1], "--not", "--remotes"] if parts[3] == zero else ["%s..%s" % (parts[3], parts[1])]
            check_commits(rng, "commits going to %s" % parts[2])
    check_syntax(files)
    check_packages(files)
    check_identifiers(files)
    check_index(files)
    if "--history" in a:
        check_commits(["--all"], "history")
    if "--quick" not in a and "--push" not in a:
        check_tests()
    if "--phone" in a:
        i = a.index("--phone")
        check_phone(a[i + 1] if len(a) > i + 1 and not a[i + 1].startswith("--") else "myeos", files)
    print()
    if failures:
        print("%d FAILED: %s" % (len(failures), "; ".join(failures)))
        return 1
    print("all passed")
    return 0

if __name__ == "__main__":
    sys.exit(main())
