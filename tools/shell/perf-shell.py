#!/usr/bin/env python3
"""Where the session shell's main thread spends its start, from a `perf-boot.sh fetch` directory.

    python3 perf-shell.py DIR [FROM [TO]]

FROM and TO are seconds since the kernel's start (CLOCK_MONOTONIC, as in `journalctl -o short-monotonic`);
by default the window runs from systemd starting the shell to `autolock@myeos: locked`. It prints:

  - the main thread's states: running, waiting for the disk (D), sleeping in a poll or on a lock (S),
    and runnable but waiting for a CPU (preempted, or woken and not yet run);
  - which CPUs it ran on (SM8150: 0-3 Cortex-A55 1.79 GHz, 4-6 A76 2.42 GHz, 7 A76 2.84 GHz) and at what
    clock;
  - its time by kind of work, from the call stacks (on CPU, disk waits, sleeps);
  - the longest sleeps, the tasks that took its CPU, and the shell's other threads.

On-CPU time comes from cpu-clock samples (1 ms each); the rest from the scheduler's switches and wake-ups.
SpiderMonkey's own code has no symbols or frame pointers on the phone, so time in it shows as "JS".
"""
import bisect, collections, gzip, os, re, sys

HDR = re.compile(r'^\s*(\S.*?)\s+(\d+)/(\d+)\s+\[(\d+)\]\s+([\d.]+):\s+(\d+)\s+(\S+):\s*(.*)$')
FRAME = re.compile(r'^\s+([0-9a-f]+)\s+(.*?)\s+\((.*)\)$')
CORE = {0: 'A55', 1: 'A55', 2: 'A55', 3: 'A55', 4: 'A76', 5: 'A76', 6: 'A76', 7: 'A76 prime'}

# kinds of work, by a function or library name in the stack; the first that matches wins
KINDS = [
    ('libwacom tablet database', 'libwacom_database_new'),
    ('libwacom, per input device', 'libwacom_new_from_path'),
    ('app list (.desktop files)', 'shell_global_get_app_cache'),
    ('Mesa driver load', 'gbm_create_device'),
    ('Mesa drirc', 'driParseConfigFiles'),
    ('XKB keymap', 'xkb_keymap_new'),
    ('XKB layout names (gnome-desktop)', 'gnome_xkb_info'),
    ('libinput and udev', 'libinput_udev_assign_seat'),
    ('St theme CSS parse', 'cr_parser_parse'),
    ('St theme', 'st_theme'),
    ('fonts (pango, fontconfig)', 'pango_fc'),
    ('JS module load', 'JS::ModuleLink'),
    ('JS promise jobs', 'js::RunJobs'),
    ('GI typelib load', 'gi_typelib'),
    ('dlopen', 'dlopen'),
    ('GResource', 'g_resource'),
    ('GSettings', 'g_settings'),
    ('D-Bus call, synchronous', 'send_message_with_reply_sync'),
    ('Cogl and GL', 'cogl_'),
    ('Clutter', 'clutter_'),
    ('JS (SpiderMonkey, unnamed)', 'libmozjs'),
    ('GJS', 'libgjs'),
]


def events(path):
    cur = None
    with gzip.open(path, 'rt', errors='replace') as f:
        for line in f:
            m = HDR.match(line)
            if m:
                if cur:
                    yield cur
                cur = dict(comm=m.group(1).strip(), tid=int(m.group(3)), cpu=int(m.group(4)), t=float(m.group(5)),
                           ev=m.group(7), trace=m.group(8), stack=[])
                continue
            fm = FRAME.match(line)
            if fm and cur is not None:
                cur['stack'].append((fm.group(2), os.path.basename(fm.group(3))))
    if cur:
        yield cur


def kind(stack):
    for name, pat in KINDS:
        if any(pat in s or pat in d for s, d in stack):
            return name
    return 'other'


def user(stack, n=6):
    return ' < '.join([s for s, d in stack if d != '[kernel.kallsyms]' and s != '[unknown]'][:n])


def main():
    d = sys.argv[1]
    jt = open(os.path.join(d, 'journal.txt')).read()
    pid = int(re.search(r'gnome-shell\[(\d+)\]: Running GNOME Shell', jt).group(1))
    t_start = float(re.search(r'\[\s*([\d.]+)\] \S+ systemd\[\d+\]: Starting GNOME Shell', jt).group(1))
    t_run = float(re.search(r'\[\s*([\d.]+)\] .*Running GNOME Shell', jt).group(1))
    t_lock = float(re.search(r'\[\s*([\d.]+)\] .*autolock@myeos: locked', jt).group(1))
    t0 = float(sys.argv[2]) if len(sys.argv) > 2 else t_start
    t1 = float(sys.argv[3]) if len(sys.argv) > 3 else t_lock
    print(f'shell {pid}: unit started {t_start:.3f} s, mutter running {t_run:.3f} s, locked {t_lock:.3f} s')

    # the main thread's switches in and out, and wake-ups, from every task's events
    swin, swout, wake = [], [], []
    with gzip.open(os.path.join(d, 'all.txt.gz'), 'rt', errors='replace') as f:
        for line in f:
            if f'gnome-shell:{pid} ' not in line:
                continue
            m = HDR.match(line)
            if not m:
                continue
            t, ev, tr = float(m.group(5)), m.group(7), m.group(8)
            if ev == 'sched:sched_switch':
                if tr.startswith(f'gnome-shell:{pid} '):
                    swout.append((t, tr.split(']')[1].split()[0], re.sub(r':\d+ \[.*', '', tr.split('==> ')[1])))
                else:
                    swin.append(t)
            elif ev == 'sched:sched_wakeup':
                wake.append(t)
    swin.sort()

    def back_in(t):
        i = bisect.bisect_right(swin, t)
        return min(swin[i], t1) if i < len(swin) else t1

    # states over the window
    tl = sorted([(t, 'in', None) for t in swin] + [(t, 'out', s) for t, s, _ in swout] + [(t, 'wake', None) for t in wake])
    state, last, acc = 'running', t0, collections.Counter()
    for t, k, s in tl:
        if t >= t0:
            if t > t1:
                break
            acc[state] += t - last
            last = t
        if k == 'in':
            state = 'running'
        elif k == 'out':
            state = {'R': 'preempted, waiting for a CPU', 'D': 'waiting for the disk (D)'}.get(s[0], 'sleeping (poll, lock)')
        elif state in ('sleeping (poll, lock)', 'waiting for the disk (D)'):
            state = 'woken, waiting for a CPU'
    acc[state] += t1 - last
    span = t1 - t0
    print(f'\nmain thread, {t0:.3f} to {t1:.3f} s ({span * 1000:.0f} ms):')
    for k, v in acc.most_common():
        print(f'  {k:30s} {v * 1000:6.0f} ms  {100 * v / span:4.1f} %')

    # CPU frequency changes, for the clock at each sample
    freq = collections.defaultdict(list)
    with gzip.open(os.path.join(d, 'freq.txt.gz'), 'rt') as f:
        for line in f:
            m = re.search(r'([\d.]+):\s+power:cpu_frequency: state=(\d+) cpu_id=(\d+)', line)
            if m:
                freq[int(m.group(3))].append((float(m.group(1)), int(m.group(2))))

    def clock(cpu, t):
        lst = freq.get(cpu, [])
        i = bisect.bisect_right(lst, (t, 1 << 62))
        return lst[i - 1][1] / 1e6 if i else 0

    on, disk, sleep, other = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
    cores, sleeps, dkind = collections.Counter(), [], collections.Counter()
    for e in events(os.path.join(d, 'shell.txt.gz')):
        if not (t0 <= e['t'] <= t1):
            continue
        if e['tid'] != pid:
            if e['ev'].startswith('cpu-clock'):
                other[e['comm']] += 1
            continue
        k = kind(e['stack'])
        if e['ev'].startswith('cpu-clock'):
            on[k] += 1
            cores[(CORE[e['cpu']], round(clock(e['cpu'], e['t']), 2))] += 1
        elif e['ev'] == 'sched:sched_switch':
            s = e['trace'].split(']')[1].split()[0]
            dur = back_in(e['t']) - e['t']
            if s.startswith('D'):
                disk[k] += dur
                ks = [x for x, dso in e['stack'] if dso == '[kernel.kallsyms]']
                dk = 'page fault' if 'do_page_fault' in ks else 'read()' if any('sys_read' in x for x in ks) else \
                    'open, lookup' if any('openat' in x or 'lookup' in x for x in ks) else 'other'
                dkind[dk] += dur
            elif s.startswith('S'):
                sleep[k] += dur
                sleeps.append((dur, e['t'], user(e['stack'])))

    print(f'\non CPU {sum(on.values())} ms, by core and clock (GHz):')
    by_core = collections.Counter()
    for (c, f), n in cores.items():
        by_core[c] += n
    for c, n in by_core.most_common():
        print(f'  {c:10s} {n:5d} ms   ' + ', '.join(f'{f:.2f}: {m}' for (cc, f), m in
                                                    sorted(cores.items(), key=lambda x: -x[1]) if cc == c and m >= 10))

    print('\nby kind of work (ms):            on CPU   disk  sleep')
    for k in sorted(set(on) | set(disk) | set(sleep), key=lambda k: -(on[k] + disk[k] * 1000 + sleep[k] * 1000)):
        print(f'  {k:32s} {on[k]:6.0f} {disk[k] * 1000:6.0f} {sleep[k] * 1000:6.0f}')
    print('\ndisk waits by kind: ' + ', '.join(f'{k} {v * 1000:.0f} ms' for k, v in dkind.most_common()))

    print('\nlongest sleeps:')
    for dur, t, s in sorted(sorted(sleeps, reverse=True)[:8], key=lambda x: x[1]):
        print(f'  {t:.3f} s {dur * 1000:6.1f} ms  {s[:170]}')

    took = collections.Counter()
    for t, s, nxt in swout:
        if s.startswith('R') and t0 <= t <= t1:
            took[nxt] += back_in(t) - t
    print('\npreempted by (time until it ran again): ' +
          ', '.join(f'{k} {v * 1000:.0f} ms' for k, v in took.most_common(10)))
    print('other shell threads on CPU: ' + ', '.join(f'{k} {v} ms' for k, v in other.most_common(8)))


if __name__ == '__main__':
    main()
