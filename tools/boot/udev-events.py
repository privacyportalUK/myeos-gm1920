#!/usr/bin/env python3
"""udev-events.py FILE [FROM [TO]]: a boot's device events, from `udev-events.sh fetch`.

Prints the events per subsystem and action (kernel uevents, and how long after each udev finished its rules
for it, which includes its wait in udev's queue), the events per half second, and the devices with more than
one event. Times are seconds since the kernel's start.
"""
import collections, gzip, re, sys

LINE = re.compile(r'^(KERNEL|UDEV)\s*\[([\d.]+)\]\s+(\S+)\s+(\S+)\s+\((.*)\)$')


def main():
    path = sys.argv[1]
    t0 = float(sys.argv[2]) if len(sys.argv) > 2 else 0
    t1 = float(sys.argv[3]) if len(sys.argv) > 3 else 1e9
    kern, done = [], collections.defaultdict(list)
    op = gzip.open if path.endswith('.gz') else open
    for line in op(path, 'rt', errors='replace'):
        m = LINE.match(line.rstrip())
        if not m:
            continue
        src, t, action, dev, sub = m.group(1), float(m.group(2)), m.group(3), m.group(4), m.group(5)
        if src == 'KERNEL':
            if t0 <= t <= t1:
                kern.append((t, action, dev, sub))
        else:
            done[(action, dev)].append(t)
    by = collections.defaultdict(lambda: [0, 0.0, 0.0])
    per = collections.Counter()
    devs = collections.Counter()
    for t, action, dev, sub in kern:
        k = (sub, action)
        by[k][0] += 1
        lst = done.get((action, dev), [])
        later = [x for x in lst if x >= t]
        if later:
            d = later[0] - t
            lst.remove(later[0])
            by[k][1] += d
            by[k][2] = max(by[k][2], d)
        per[int(t * 2) / 2] += 1
        devs[dev] += 1
    print(f'{len(kern)} kernel events from {kern[0][0]:.2f} to {kern[-1][0]:.2f} s')
    print(f'\n{"subsystem":22s} {"action":8s} {"events":>6s} {"mean ms":>8s} {"max ms":>8s}   (until udev was done with the event)')
    for (sub, action), (n, tot, mx) in sorted(by.items(), key=lambda x: -x[1][0])[:45]:
        print(f'{sub:22s} {action:8s} {n:6d} {tot / n * 1000:8.1f} {mx * 1000:8.1f}')
    print('\nevents per half second:')
    for k in sorted(per):
        print(f'  {k:6.1f} {per[k]:5d} ' + '#' * (per[k] // 8))
    multi = [(n, d) for d, n in devs.items() if n > 1]
    print(f'\ndevices with more than one event: {len(multi)} ({sum(n for n, d in multi)} events)')
    for n, d in sorted(multi, reverse=True)[:25]:
        acts = collections.Counter(a for t, a, dev, s in kern if dev == d)
        print(f'  {n:3d} {d[-90:]}  {dict(acts)}')


if __name__ == '__main__':
    main()
