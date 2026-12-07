#!/usr/bin/env python3
"""What the phone does during its start, from a `trace-boot.sh fetch` directory.

    python3 boot-trace.py DIR summary [FROM [TO]]        CPU use, disk reads and the busiest tasks, per step
    python3 boot-trace.py DIR task PID|COMM [FROM [TO]]  one task's runs and waits: who woke it, disk-wait stacks
    python3 boot-trace.py DIR execs [FROM [TO]]          every program started, in order
    python3 boot-trace.py DIR disk [FROM [TO]]           disk reads and writes by task, and per 100 ms

Times are seconds since the kernel's start (CLOCK_MONOTONIC, as in `journalctl -o short-monotonic`). The trace
starts when the root filesystem's /sbin/init runs, just before systemd. CPUs (SM8150): 0-3 Cortex-A55, 4-6 A76,
7 A76 prime.
"""
import collections, gzip, os, pickle, re, sys

HDR = re.compile(r'^\s*(.+?)-(\d+)\s+\[(\d+)\]\s+\S+\s+([\d.]+):\s+(\S+?):\s?(.*)$')
STACK = re.compile(r'^\s*(.+?)-(\d+)\s+\[(\d+)\]\s+\S+\s+([\d.]+):\s+<stack trace>')
SWITCH = re.compile(r'prev_comm=(.*) prev_pid=(\d+) prev_prio=-?\d+ prev_state=(\S+) ==> next_comm=(.*) next_pid=(\d+)')
WAKE = re.compile(r'comm=(.*) pid=(\d+) prio=-?\d+ target_cpu=(\d+)')
EXEC = re.compile(r'filename=(\S+) pid=(\d+)')
FORK = re.compile(r'comm=(.*) pid=(\d+) child_comm=(.*) child_pid=(\d+)')
EXIT = re.compile(r'comm=(.*) pid=(\d+) prio')
BLK_ISSUE = re.compile(r'(\d+,\d+) (\S+) (\d+) \(.*?\) (\d+) \+ (\d+) \S+ \[(.*)\]')
BLK_DONE = re.compile(r'(\d+,\d+) (\S+) \(.*?\) (\d+) \+ (\d+)')
SKIP = ('trace_event_raw_event_sched_switch', '__schedule', 'schedule', 'schedule_timeout', 'io_schedule',
        'io_schedule_timeout', 'schedule_preempt_disabled', 'bit_wait_io', 'out_of_line_wait_on_bit')


def load(d):
    """The trace's events and disk-wait stacks; parsed once, then read from DIR/trace.pickle."""
    cache = os.path.join(d, 'trace.pickle')
    src = os.path.join(d, 'trace.txt.gz')
    if os.path.exists(cache) and os.path.getmtime(cache) >= os.path.getmtime(src):
        with open(cache, 'rb') as f:
            return pickle.load(f)
    r = parse(src)
    with open(cache, 'wb') as f:
        pickle.dump(r, f, protocol=pickle.HIGHEST_PROTOCOL)
    return r


def parse(src):
    ev = []          # (t, cpu, kind, comm, tid, rest)
    stacks = {}      # (tid, time of its switch out) -> [frames]
    last_out = {}    # tid -> time of its last switch out (the stack is written just after it)
    cur = None
    with gzip.open(src, 'rt', errors='replace') as f:
        for line in f:
            if line.startswith(' => '):
                if cur is not None:
                    cur.append(line[4:].strip())
                continue
            cur = None
            m = STACK.match(line)
            if m:
                tid = int(m.group(2))
                cur = stacks.setdefault((tid, last_out.get(tid, float(m.group(4)))), [])
                continue
            m = HDR.match(line)
            if not m:
                continue
            comm, tid, cpu, t, kind, rest = m.group(1), int(m.group(2)), int(m.group(3)), float(m.group(4)), m.group(5), m.group(6)
            if kind == 'sched_switch':
                last_out[tid] = t
            ev.append((t, cpu, kind, comm, tid, rest))
    ev.sort(key=lambda e: e[0])
    return ev, stacks


def window(args, default):
    a = [float(x) for x in args]
    return (a[0] if a else default[0], a[1] if len(a) > 1 else default[1])


class Sched:
    """Per-task states from the switches and wake-ups."""

    def __init__(self, ev):
        self.names = {}
        self.segs = collections.defaultdict(list)  # tid -> [(t0, t1, state, cpu, info)]
        self.busy = collections.defaultdict(list)  # cpu -> [(t0, t1, tid)]
        self.wakers = {}                           # (tid, t) -> waker comm-tid
        state = {}                                 # tid -> (since, state, info)
        oncpu = {}                                 # cpu -> (since, tid)
        for t, cpu, kind, comm, tid, rest in ev:
            if kind == 'sched_switch':
                m = SWITCH.match(rest)
                if not m:
                    continue
                pc, pp, ps, nc, np_ = m.group(1), int(m.group(2)), m.group(3), m.group(4), int(m.group(5))
                self.names[pp], self.names[np_] = pc, nc
                if cpu in oncpu:
                    s0, tt = oncpu[cpu]
                    if tt:
                        self.busy[cpu].append((s0, t, tt))
                oncpu[cpu] = (t, np_)
                if pp:
                    if pp in state:
                        self.segs[pp].append((state[pp][0], t, state[pp][1], cpu, state[pp][2]))
                    st = 'R' if ps.startswith('R') else 'D' if ps.startswith('D') else 'S'
                    state[pp] = (t, st, None)
                if np_:
                    if np_ in state:
                        s0, st, info = state[np_]
                        self.segs[np_].append((s0, t, 'W' if st == 'S*' else st, cpu, info))
                    state[np_] = (t, 'run', cpu)
            elif kind in ('sched_wakeup', 'sched_wakeup_new'):
                m = WAKE.match(rest)
                if not m:
                    continue
                w = int(m.group(2))
                self.names[w] = m.group(1)
                if w in state and state[w][1] in ('S', 'D'):
                    s0, st, _ = state[w]
                    self.segs[w].append((s0, t, st, None, f'{comm}-{tid}'))
                    state[w] = (t, 'woken', f'{comm}-{tid}')
                elif w not in state:
                    state[w] = (t, 'woken', f'{comm}-{tid}')


def tids_for(sched, key):
    if key.isdigit():
        return [int(key)]
    return [t for t, n in sched.names.items() if n == key]


def summary(ev, stacks, t0, t1, marks):
    s = Sched(ev)
    print(f'window {t0:.3f} to {t1:.3f} s')
    if marks:
        print('journal markers: ' + ', '.join(f'{k} {v:.2f}' for k, v in marks))
    # CPU use per 250 ms, by core type
    step = 0.25
    nb = int((t1 - t0) / step) + 1
    use = [[0.0, 0.0] for _ in range(nb)]
    for cpu, lst in s.busy.items():
        for a, b, tid in lst:
            a, b = max(a, t0), min(b, t1)
            while a < b:
                i = int((a - t0) / step)
                e = min(b, t0 + (i + 1) * step)
                if e <= a:  # a is on a step's edge, and rounding put it in the step before
                    i += 1
                    e = min(b, t0 + (i + 1) * step)
                use[min(i, nb - 1)][0 if cpu < 4 else 1] += e - a
                a = e
    print('\nCPU use per 250 ms (busy cores: little A55 of 4, big A76 of 4):')
    for i, (l, b) in enumerate(use):
        print(f'  {t0 + i * step:6.2f}  little {l / step:4.1f}  big {b / step:4.1f}  ' + '#' * int((l + b) / step * 4))
    # busiest tasks
    run = collections.Counter()
    for cpu, lst in s.busy.items():
        for a, b, tid in lst:
            a, b = max(a, t0), min(b, t1)
            if b > a:
                run[f'{s.names.get(tid, "?")}-{tid}'] += b - a
    print('\nmost CPU time in the window:')
    for k, v in run.most_common(25):
        print(f'  {v * 1000:7.0f} ms  {k}')


def task(ev, stacks, key, t0, t1):
    s = Sched(ev)
    for tid in tids_for(s, key):
        segs = [x for x in s.segs[tid] if x[1] > t0 and x[0] < t1]
        if not segs:
            continue
        tot = collections.Counter()
        for a, b, st, cpu, info in segs:
            tot[st] += min(b, t1) - max(a, t0)
        print(f'{s.names.get(tid)}-{tid}: ' + ', '.join(f'{k} {v * 1000:.0f} ms' for k, v in tot.most_common()) +
              '   (run = on a CPU, R = preempted, woken = waiting for a CPU after a wake-up, D = disk/uninterruptible, S = sleeping)')
        dstk = collections.Counter()
        for a, b, st, cpu, info in segs:
            dur = (min(b, t1) - max(a, t0)) * 1000
            if st == 'D':
                fr = [f for f in stacks.get((tid, a), []) if f.split('+')[0] not in SKIP]
                dstk[' < '.join(x.split('+')[0] for x in fr[:7])] += dur
            if dur >= 3 and st in ('S', 'D', 'woken', 'R'):
                extra = ''
                if st == 'D':
                    fr = [f for f in stacks.get((tid, a), []) if f.split('+')[0] not in SKIP]
                    extra = ' < '.join(x.split('+')[0] for x in fr[:6])
                elif info:
                    extra = 'woken by ' + str(info)
                print(f'  {a:8.3f} {dur:7.1f} ms {st:5s} {extra}')
        if dstk:
            print('  disk waits by stack:')
            for k, v in dstk.most_common(10):
                print(f'    {v:7.1f} ms  {k}')


def execs(ev, t0, t1):
    for t, cpu, kind, comm, tid, rest in ev:
        if kind == 'sched_process_exec' and t0 <= t <= t1:
            m = EXEC.match(rest)
            print(f'{t:8.3f}  {m.group(2):>6s}  {m.group(1)}')


def disk(ev, t0, t1):
    issued = {}
    by = collections.defaultdict(lambda: [0, 0, 0.0])
    per = collections.defaultdict(lambda: [0, 0])
    for t, cpu, kind, comm, tid, rest in ev:
        if not (t0 <= t <= t1):
            continue
        if kind == 'block_rq_issue':
            m = BLK_ISSUE.match(rest)
            if m and m.group(1).startswith('8,'):   # the UFS disk itself, not the loop device on it
                issued[(m.group(1), m.group(4))] = (t, m.group(6), m.group(2), int(m.group(3)))
        elif kind == 'block_rq_complete':
            m = BLK_DONE.match(rest)
            if m and (m.group(1), m.group(3)) in issued:
                ti, who, rw, n = issued.pop((m.group(1), m.group(3)))
                k = (who, 'read' if 'R' in rw else 'write' if 'W' in rw else rw)
                by[k][0] += 1
                by[k][1] += n
                by[k][2] += t - ti
                b = per[round(ti - (ti - t0) % 0.1, 1)]
                b[0] += 1
                b[1] += n
    print('by task that issued the request (the loop device\'s worker issues reads for root filesystem files):')
    for (who, rw), (c, n, lat) in sorted(by.items(), key=lambda x: -x[1][1])[:20]:
        print(f'  {n / 1e6:7.1f} MB {c:6d} requests  {lat / c * 1000:5.1f} ms each  {rw:5s} {who}')
    print('per 100 ms:')
    for k in sorted(per):
        c, n = per[k]
        print(f'  {k:6.1f}  {c:5d} requests {n / 1e6:6.1f} MB  ' + '#' * int(n / 1e6))


def journal_marks(d):
    out = []
    pats = [('systemd queued', 'Queued start job for default target Graphical'), ('local-fs', 'Reached target Local File Systems'),
            ('sysinit', 'Reached target System Initialization'), ('basic', 'systemd[1]: Reached target Basic System'),
            ('gdm', 'Starting GNOME Display Manager'), ('c1', "New session 'c1'"), ('user@', 'Started User Manager for UID'),
            ('shell', 'Starting GNOME Shell'), ('locked', 'autolock@myeos: locked')]
    try:
        txt = gzip.open(os.path.join(d, 'journal.txt.gz'), 'rt', errors='replace').read()
    except OSError:
        return out
    for k, p in pats:
        m = re.search(r'\[\s*([\d.]+)\][^\n]*' + re.escape(p), txt)
        if m:
            out.append((k, float(m.group(1))))
    return out


def main():
    d, cmd, rest = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else 'summary', sys.argv[3:]
    ev, stacks = load(d)
    first, last = ev[0][0], ev[-1][0]
    if cmd == 'summary':
        t0, t1 = window(rest, (first, min(last, first + 8)))
        summary(ev, stacks, t0, t1, journal_marks(d))
    elif cmd == 'task':
        t0, t1 = window(rest[1:], (first, last))
        task(ev, stacks, rest[0], t0, t1)
    elif cmd == 'execs':
        t0, t1 = window(rest, (first, last))
        execs(ev, t0, t1)
    elif cmd == 'disk':
        t0, t1 = window(rest, (first, min(last, first + 8)))
        disk(ev, t0, t1)


if __name__ == '__main__':
    main()
