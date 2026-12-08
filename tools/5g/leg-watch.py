#!/usr/bin/env python3
"""Watch the mobile connection for SECS seconds, a line a second: is there a
5G leg, how strong are 4G and 5G, how fast is data moving, how warm is the
phone. Makes no traffic of its own: run it beside a download.

Columns: seconds on the kernel's clock; the access technologies ModemManager
gives; 4G RSRP; 5G RSRP and SNR (a dash when the modem measures no 5G);
Mbit/s in and out on the mobile interface; the modem's and the hottest
core's temperature.

Run as root on the phone:
    leg-watch.py SECS [OUT]
"""
import glob
import subprocess
import sys
import time


def run(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def keys(text):
    out = {}
    for line in text.splitlines():
        k, _, v = line.partition(":")
        out[k.strip()] = v.strip()
    return out


def zones():
    found = {}
    for z in glob.glob("/sys/class/thermal/thermal_zone*"):
        try:
            found[open(z + "/type").read().strip()] = z + "/temp"
        except OSError:
            pass
    return found


def temp(path):
    try:
        return int(open(path).read()) / 1000
    except (OSError, ValueError):
        return None


def level(value):
    """ModemManager gives -32768 for a level the modem does not measure."""
    try:
        return "--" if float(value) < -3000 else f"{float(value):.1f}"
    except (TypeError, ValueError):
        return "--"


def counter(dev, which):
    return int(open(f"/sys/class/net/{dev}/statistics/{which}_bytes").read())


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    secs = float(sys.argv[1])
    out = open(sys.argv[2], "w", buffering=1) if len(sys.argv) > 2 else sys.stdout
    dev = run("nmcli", "-g", "GENERAL.IP-IFACE", "device", "show", "qrtr0").strip()
    if not dev:
        sys.exit("leg-watch: no mobile data")
    run("mmcli", "-m", "any", "--signal-setup=1")
    z = zones()
    cores = [p for name, p in z.items() if name.startswith("cpu")]
    end = time.monotonic() + secs
    t_last, rx_last, tx_last = time.monotonic(), counter(dev, "rx"), counter(dev, "tx")
    print("# time  access  4G-RSRP  5G-RSRP  5G-SNR  in-Mbit/s  out-Mbit/s  modem-C  core-C", file=out)
    while time.monotonic() < end:
        time.sleep(max(0, 1 - (time.monotonic() - t_last)))
        modem = keys(run("mmcli", "-m", "any", "-K"))
        signal = keys(run("mmcli", "-m", "any", "--signal-get", "-K"))
        tech = "+".join(v for k, v in sorted(modem.items())
                        if k.startswith("modem.generic.access-technologies.value")) or "none"
        now, rx, tx = time.monotonic(), counter(dev, "rx"), counter(dev, "tx")
        span = now - t_last
        hot = max((t for t in map(temp, cores) if t is not None), default=None)
        mt = temp(z.get("modem-thermal", ""))
        print(f"{now:.2f} {tech} {level(signal.get('modem.signal.lte.rsrp'))} "
              f"{level(signal.get('modem.signal.5g.rsrp'))} {level(signal.get('modem.signal.5g.snr'))} "
              f"{(rx - rx_last) * 8 / span / 1e6:.1f} {(tx - tx_last) * 8 / span / 1e6:.1f} "
              f"{mt if mt is not None else '--'} {hot if hot is not None else '--'}", file=out)
        t_last, rx_last, tx_last = now, rx, tx


if __name__ == "__main__":
    main()
