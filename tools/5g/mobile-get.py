#!/usr/bin/env python3
"""Download a URL over mobile data and say how it went: the speed in each
second, how much of what the server announced arrived, and how the
connection ended. Nothing is kept.

It makes the request itself, on a socket bound to the mobile interface, so
Wi-Fi being up does not matter. With --wifi it goes out over Wi-Fi instead,
for a comparison. Every line carries the kernel's clock, to set beside
leg-watch.py and the kernel log.

--rate holds the download to that many Mbit/s by reading no faster, to
make a fast link's download last as long as a slow one's.

--keep asks the server to leave the connection open after its answer, as a
browser does; without it the server is asked to close when it has sent
everything, which is what shows a proxy in the network that ends the
connection before it has passed everything on (docs/5G.md).

Run as root on the phone:
    mobile-get.py [--wifi] [--keep] [--max BYTES] [--rate MBIT] URL
"""
import socket
import ssl
import subprocess
import sys
import time
from urllib.parse import urlsplit


def interface(wifi):
    if wifi:
        return "wlan0"
    out = subprocess.run(["nmcli", "-g", "GENERAL.IP-IFACE", "device", "show", "qrtr0"],
                         capture_output=True, text=True).stdout.strip()
    if not out:
        sys.exit("mobile-get: no mobile data")
    return out


def resolve(host, dev):
    """The address, asked over the same interface where the system allows it."""
    out = subprocess.run(["resolvectl", "query", "-4", "-i", dev, "--legend=no", host],
                         capture_output=True, text=True).stdout
    for word in out.split():
        parts = word.split(".")
        if len(parts) == 4 and all(p.isdigit() for p in parts):
            return word
    return socket.gethostbyname(host)


def main():
    args = sys.argv[1:]
    wifi = "--wifi" in args
    if wifi:
        args.remove("--wifi")
    keep = "--keep" in args
    if keep:
        args.remove("--keep")
    limit = None
    if "--max" in args:
        i = args.index("--max")
        limit = int(args[i + 1])
        del args[i:i + 2]
    rate = None
    if "--rate" in args:
        i = args.index("--rate")
        rate = float(args[i + 1]) * 1e6 / 8
        del args[i:i + 2]
    if len(args) != 1:
        sys.exit(__doc__)
    url = urlsplit(args[0])
    tls = url.scheme == "https"
    port = url.port or (443 if tls else 80)
    dev = interface(wifi)
    addr = resolve(url.hostname, dev)

    raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    raw.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode())
    raw.settimeout(20)
    t0 = time.monotonic()
    raw.connect((addr, port))
    # suppress_ragged_eofs off: a connection cut without TLS's goodbye is told
    # apart from one the server closed on purpose.
    s = ssl.create_default_context().wrap_socket(
        raw, server_hostname=url.hostname, suppress_ragged_eofs=False) if tls else raw
    path = (url.path or "/") + ("?" + url.query if url.query else "")
    s.sendall(f"GET {path} HTTP/1.1\r\nHost: {url.hostname}\r\nUser-Agent: mobile-get\r\n"
              f"Accept: */*\r\nConnection: {'keep-alive' if keep else 'close'}\r\n\r\n".encode())

    head = b""
    while b"\r\n\r\n" not in head:
        data = s.recv(65536)
        if not data:
            sys.exit(f"mobile-get: closed before the answer's header ({len(head)} bytes)")
        head += data
    head, _, body = head.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    fields = {k.strip().lower(): v.strip() for k, _, v in (ln.partition(":") for ln in lines[1:])}
    announced = int(fields["content-length"]) if "content-length" in fields else None
    print(f"{t0:.2f} over {dev}: {lines[0]}; announced "
          f"{announced if announced is not None else 'no length'}"
          f"{'; ' + s.version() if tls else ''}", flush=True)

    got = len(body)
    mark, marked = time.monotonic(), 0
    t_body = mark
    end = "the far end closed it" + (", with TLS's goodbye" if tls else "")
    try:
        while announced is None or got < announced:
            if limit and got >= limit:
                end = f"stopped here at --max {limit}"
                break
            data = s.recv(65536 if rate else 262144)
            if not data:
                break
            got += len(data)
            now = time.monotonic()
            if rate and got / rate > now - t_body:
                time.sleep(got / rate - (now - t_body))
                now = time.monotonic()
            if now - mark >= 1:
                print(f"{now:.2f} {got / 1e6:8.1f} MB  {(got - marked) * 8 / (now - mark) / 1e6:6.1f} Mbit/s",
                      flush=True)
                mark, marked = now, got
        else:
            end = "complete"
    except ssl.SSLEOFError:
        end = "cut without TLS's goodbye"
    except ssl.SSLError as e:
        end = f"TLS error: {e.reason or e}"
    except ConnectionResetError:
        end = "reset"
    except socket.timeout:
        end = "nothing for 20 s"
    took = time.monotonic() - t0
    whole = "" if announced is None else f" of {announced}"
    print(f"{time.monotonic():.2f} end: {end}; {got}{whole} bytes in {took:.1f} s, "
          f"{got * 8 / took / 1e6:.1f} Mbit/s overall", flush=True)
    sys.exit(0 if end == "complete" or end.startswith("stopped") else 1)


if __name__ == "__main__":
    main()
