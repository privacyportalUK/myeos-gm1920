#!/usr/bin/python3
"""Sahara host for the SDX50M 5G modem.

Once the modem's first loader (sbl1) is running, it asks the phone for the
rest of its firmware over the MHI "SAHARA" channel, one image at a time, a
piece at a time. This answers those requests. It talks to the channel through
the character device that tools/5g/mhi-bridge provides.

  sahara-server.py --firmware /tmp/modem_b/image/sdx50m /dev/mhi0_SAHARA

Which image number is which file comes from Android's own table for this
modem (the SDX50M entries in /vendor/lib64/libmdmimgload.so on the phone).
Images 34, 16, 17 and 20 are not files but partitions on the phone's flash:
the modem's saved memory-training result and its three storage areas.
Image 99 is a OnePlus addition (liboemnvbk_img_helper.so): the modem's radio
calibration backup, which Android assembles into the mdm1oemnvbktmp partition
at every boot from mdm_oem_stanvbk and mdm_oem_dycnvbk. The copy Android left
there on its last boot is sent as it is. All of these are only read here,
never written.

A modem that has crashed says hello in "memory debug" mode instead: it wants
to hand over its memory. With --memory-debug that is collected: the modem
sends a table of regions and each is read out and saved under --out, written
through to disk as it arrives. The modem is left waiting afterwards, to be
powered off; --reset-after-dump tells it to restart instead.

The running modem uses the same exchange on its EFS channel to hand its
storage back to the phone for safekeeping, every time it has changed. With
--efs-sync the server stays on that channel and saves what it is given, one
directory per sync. It saves to files; it does not write the phone's
partitions.

Run as root on the phone. Everything is logged with the time since start.
"""
import argparse
import os
import select
import struct
import sys
import time

HELLO, HELLO_RESP, READ_DATA, END_IMAGE, DONE, DONE_RESP = 1, 2, 3, 4, 5, 6
RESET, RESET_RESP, MEM_DEBUG, MEM_READ, CMD_READY, SWITCH_MODE = 7, 8, 9, 10, 11, 12
EXECUTE, EXECUTE_RESP, EXECUTE_DATA, MEM_DEBUG64, MEM_READ64, READ_DATA64 = 13, 14, 15, 16, 17, 18

NAMES = {1: "HELLO", 2: "HELLO_RESP", 3: "READ_DATA", 4: "END_OF_IMAGE", 5: "DONE", 6: "DONE_RESP",
         7: "RESET", 8: "RESET_RESP", 9: "MEMORY_DEBUG", 10: "MEMORY_READ", 11: "CMD_READY",
         12: "SWITCH_MODE", 13: "EXECUTE", 14: "EXECUTE_RESP", 15: "EXECUTE_DATA",
         16: "MEMORY_DEBUG64", 17: "MEMORY_READ64", 18: "READ_DATA64"}
MODES = {0: "image transfer pending", 1: "image transfer complete", 2: "memory debug", 3: "command"}

# End-of-image status codes, from the published Sahara specification.
STATUS = {0x00: "success", 0x01: "invalid command", 0x02: "protocol mismatch",
          0x03: "invalid target protocol", 0x04: "invalid host protocol", 0x05: "invalid packet size",
          0x06: "unexpected image ID", 0x07: "invalid header size", 0x08: "invalid data size",
          0x09: "invalid image type", 0x0A: "invalid transmit length", 0x0B: "invalid receive length",
          0x0C: "general transmit or receive error", 0x0D: "read data error",
          0x0E: "unsupported number of program headers", 0x0F: "invalid program header size",
          0x10: "multiple shared segments", 0x11: "uninitialised program header location",
          0x12: "invalid destination address", 0x13: "invalid image header data size",
          0x14: "invalid ELF header", 0x15: "unknown host error", 0x16: "receive timeout",
          0x17: "transmit timeout", 0x18: "invalid host mode", 0x19: "invalid memory read",
          0x1A: "invalid data size request", 0x1B: "memory debug not supported",
          0x1C: "invalid mode switch", 0x1D: "command execution failure",
          0x1E: "invalid command parameter", 0x1F: "unsupported command",
          0x20: "invalid client command", 0x21: "hash table authentication failure",
          0x22: "hash verification failure", 0x23: "hash table not found",
          0x24: "target initialisation failure", 0x25: "image authentication failure",
          0x26: "invalid image hash table size"}

# image number: (kind, name). Android's table for the SDX50M.
IMAGES = {
    21: ("file", "sbl1.mbn"),
    25: ("file", "tz.mbn"),
    23: ("file", "rpm.mbn"),
    31: ("file", "mba.mbn"),
    8: ("file", "qdsp6sw.mbn"),
    6: ("file", "apps.mbn"),
    29: ("file", "acdb.mbn"),
    28: ("file", "dsp2.mbn"),
    30: ("file", "sdi.mbn"),
    34: ("partition", "mdmddr"),
    16: ("partition", "mdm1m9kefs1"),
    17: ("partition", "mdm1m9kefs2"),
    20: ("partition", "mdm1m9kefs3"),
    99: ("partition", "mdm1oemnvbktmp"),
}

T0 = time.monotonic()
LOGFILE = None


def log(msg):
    line = "%8.3fs  %s" % (time.monotonic() - T0, msg)
    print(line, flush=True)
    if LOGFILE:
        LOGFILE.write(line + "\n")
        LOGFILE.flush()


class Source:
    """One image: a file or a partition, read on request."""

    def __init__(self, image, kind, name, path):
        self.image, self.kind, self.name, self.path = image, kind, name, path
        self.fd = os.open(path, os.O_RDONLY)
        self.size = os.lseek(self.fd, 0, os.SEEK_END)
        self.requests = 0
        self.sent = 0
        self.highest = 0
        self.started = None

    def read(self, offset, length):
        data = os.pread(self.fd, length, offset) if offset < self.size else b""
        short = length - len(data)
        if short:
            log("  image %d (%s): the modem asked for %d bytes at %d, past its end at %d; "
                "sending zeros for the last %d" % (self.image, self.name, length, offset, self.size, short))
            data += bytes(short)
        if self.started is None:
            self.started = time.monotonic()
        self.sent += length
        self.highest = max(self.highest, offset + length)
        return data


class Server:
    def __init__(self, fd, args):
        self.fd = fd
        self.args = args
        self.sources = {}
        self.missing = {}
        self.done_images = []
        self.complete = False
        self.failed = None
        self.raw_expected = 0       # bytes of a command's reply still to come
        self.raw_command = None
        self.raw_data = b""
        self.current = None
        self.dumped = False
        self.syncs = 0
        self.poller = select.poll()
        self.poller.register(fd, select.POLLIN)
        for image, (kind, name) in IMAGES.items():
            base = args.firmware if kind == "file" else args.partitions
            path = os.path.join(base, name)
            try:
                self.sources[image] = Source(image, kind, name, path)
            except OSError as e:
                self.missing[image] = "%s (%s)" % (path, e.strerror)

    def send(self, data, what):
        try:
            n = os.write(self.fd, data)
        except OSError as e:
            self.failed = "sending %s failed: %s" % (what, e)
            log(self.failed)
            return False
        if n != len(data):
            self.failed = "sending %s: only %d of %d bytes went out" % (what, n, len(data))
            log(self.failed)
            return False
        return True

    def send_cmd(self, cmd, *fields, pad=0):
        body = struct.pack("<%dI" % len(fields), *fields) + bytes(pad)
        pkt = struct.pack("<II", cmd, 8 + len(body)) + body
        if self.args.verbose:
            log("-> %s %s" % (NAMES.get(cmd, hex(cmd)), pkt.hex(" ", 4)))
        return self.send(pkt, NAMES.get(cmd, hex(cmd)))

    def read_data(self, image, offset, length):
        src = self.sources.get(image)
        if src is None:
            self.failed = "the modem asked for image %d, which there is nothing to send for%s" % (
                image, ": " + self.missing[image] if image in self.missing else " (not in the table)")
            log(self.failed)
            return
        if self.current != image:
            self.current = image
            log("image %d: %s, %d bytes (%s)" % (image, src.name, src.size, src.kind))
        if self.args.verbose:
            log("   read %d bytes at %d" % (length, offset))
        src.requests += 1
        if length > self.args.max_read:
            self.failed = "the modem asked for %d bytes in one request, more than the %d allowed" % (
                length, self.args.max_read)
            log(self.failed)
            return
        # The modem asks for its main firmware (71 MB) in one request. It
        # goes out in slices: the modem takes the data as a stream.
        started = time.monotonic()
        sent = 0
        while sent < length:
            n = min(length - sent, self.args.slice)
            if not self.send(src.read(offset + sent, n), "%d bytes of image %d" % (n, image)):
                return
            sent += n
        if length > self.args.slice:
            took = time.monotonic() - started
            log("   sent %d bytes in %.2f s (%.1f MB/s)" % (length, took, length / took / 1e6))

    def end_image(self, image, status):
        src = self.sources.get(image)
        if src is not None and src.started is not None:
            took = time.monotonic() - src.started
            log("image %d (%s) ended: status %#x (%s); %d requests, %d bytes sent, highest offset %d of %d, %.2f s" % (
                image, src.name, status, STATUS.get(status, "unknown"), src.requests, src.sent, src.highest,
                src.size, took))
        else:
            log("image %d ended: status %#x (%s)" % (image, status, STATUS.get(status, "unknown")))
        if status:
            self.failed = "the modem refused image %d: %s" % (image, STATUS.get(status, hex(status)))
            return
        self.done_images.append(image)
        self.current = None
        self.send_cmd(DONE)

    def handle(self, pkt):
        if self.raw_expected:
            take = pkt[:self.raw_expected]
            self.raw_data += take
            self.raw_expected -= len(take)
            if not self.raw_expected:
                self.command_reply_done()
            return
        if len(pkt) < 8:
            log("<- short packet: %s" % pkt.hex(" "))
            return
        cmd, length = struct.unpack_from("<II", pkt)
        body = pkt[8:]
        if self.args.verbose or cmd not in (READ_DATA, READ_DATA64):
            log("<- %s (%d bytes) %s" % (NAMES.get(cmd, "command %#x" % cmd), len(pkt), pkt[:64].hex(" ", 4)))

        if cmd == HELLO and len(body) >= 16:
            version, compat, max_len, mode = struct.unpack_from("<4I", body)
            log("   hello: version %d (compatible back to %d), largest command %d bytes, mode %d (%s)" % (
                version, compat, max_len, mode, MODES.get(mode, "?")))
            if mode == 2 and not self.args.memory_debug:
                # The modem wants to hand over a memory dump: it has crashed
                # or was told to. Not collected here.
                self.failed = "the modem is in memory debug mode (it wants to upload a crash dump)"
                log(self.failed)
                return
            # version 2, compatible with 1, status 0, same mode, 6 reserved words
            self.send_cmd(HELLO_RESP, 2, 1, 0, mode, pad=24)
        elif cmd == READ_DATA and len(body) >= 12:
            self.read_data(*struct.unpack_from("<3I", body))
        elif cmd == READ_DATA64 and len(body) >= 24:
            self.read_data(*struct.unpack_from("<3Q", body))
        elif cmd == END_IMAGE and len(body) >= 8:
            self.end_image(*struct.unpack_from("<2I", body))
        elif cmd == DONE_RESP and len(body) >= 4:
            (status,) = struct.unpack_from("<I", body)
            if status == 1:
                self.complete = True
                log("   the modem reports all images received")
            else:
                log("   more images to come (status %d)" % status)
        elif cmd == CMD_READY:
            log("   command mode: asking for the reply to command %d" % self.args.command)
            self.send_cmd(EXECUTE, self.args.command)
        elif cmd == EXECUTE_RESP and len(body) >= 8:
            command, resp_len = struct.unpack_from("<2I", body)
            log("   command %d has %d bytes to give" % (command, resp_len))
            self.raw_command, self.raw_expected, self.raw_data = command, resp_len, b""
            self.send_cmd(EXECUTE_DATA, command)
            if not resp_len:
                self.command_reply_done()
        elif cmd == MEM_DEBUG64 and len(body) >= 16:
            self.memory_dump(*struct.unpack_from("<2Q", body), wide=True)
        elif cmd == MEM_DEBUG and len(body) >= 8:
            self.memory_dump(*struct.unpack_from("<2I", body), wide=False)
        elif cmd == RESET_RESP:
            log("   the modem acknowledged the reset")
            if self.dumped and self.args.efs_sync:
                self.syncs += 1
                self.dumped = False
                log("   storage sync %d complete" % self.syncs)
            elif self.dumped:
                self.complete = True
        else:
            log("   not handled")

    def recv_raw(self, length, what):
        """Collect exactly `length` bytes of raw data from the modem."""
        data = bytearray()
        while len(data) < length:
            if not self.poller.poll(self.args.idle * 1000):
                self.failed = "%s: the modem stopped after %d of %d bytes" % (what, len(data), length)
                return None
            pkt = os.read(self.fd, 0x10000)
            if not pkt:
                self.failed = "%s: the channel went away after %d of %d bytes" % (what, len(data), length)
                return None
            # Instead of data the modem may answer with an end-of-image
            # packet carrying an error
            if not data and len(pkt) == 16 and length != 16:
                cmd, plen, _, status = struct.unpack("<4I", pkt)
                if cmd == END_IMAGE and plen == 16:
                    self.failed = "%s: refused, %s" % (what, STATUS.get(status, hex(status)))
                    return None
            data += pkt
        return bytes(data[:length])

    def mem_read(self, addr, length, wide, what):
        if wide:
            pkt = struct.pack("<IIQQ", MEM_READ64, 24, addr, length)
        else:
            pkt = struct.pack("<IIII", MEM_READ, 16, addr, length)
        if not self.send(pkt, "a memory read"):
            return None
        return self.recv_raw(length, what)

    def memory_dump(self, table_addr, table_len, wide):
        """The modem has crashed and offers its memory: read the table of
        regions, then each region, into files."""
        out = os.path.join(self.args.out, "sync-%02d" % (self.syncs + 1) if self.args.efs_sync else "dump")
        os.makedirs(out, exist_ok=True)
        log("   memory table at %#x, %d bytes (%d-bit entries)" % (table_addr, table_len, 64 if wide else 32))
        table = self.mem_read(table_addr, table_len, wide, "memory table")
        if table is None:
            log(self.failed)
            return
        with open(os.path.join(out, "table.bin"), "wb") as f:
            f.write(table)
        size = 64 if wide else 52
        regions = []
        for off in range(0, len(table) - size + 1, size):
            if wide:
                pref, base, length = struct.unpack_from("<3Q", table, off)
                names = table[off + 24:off + 64]
            else:
                pref, base, length = struct.unpack_from("<3I", table, off)
                names = table[off + 12:off + 52]
            desc = names[:20].split(b"\0")[0].decode("latin1")
            fname = names[20:].split(b"\0")[0].decode("latin1")
            regions.append((pref, base, length, desc, fname))
            log("   region %-20s %-20s at %#010x, %10d bytes%s" % (
                fname, desc, base, length, "" if pref else "  (marked not to be saved)"))
        total = sum(r[2] for r in regions)
        log("   %d regions, %.1f MB in all" % (len(regions), total / 1e6))
        started = time.monotonic()
        got = 0
        for pref, base, length, desc, fname in regions:
            safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in fname) or "region-%x" % base
            if length > self.args.dump_max:
                log("   skipping %s: larger than --dump-max" % fname)
                continue
            with open(os.path.join(out, safe), "wb") as f:
                done = 0
                while done < length:
                    n = min(length - done, self.args.dump_chunk)
                    data = self.mem_read(base + done, n, wide, "region %s at %#x" % (fname, base + done))
                    if data is None:
                        log("   " + self.failed)
                        # a region the modem will not give is not the end
                        # of the dump: note it and go on to the next
                        self.failed = None
                        break
                    f.write(data)
                    done += n
                    got += n
                # on disk before going on: the first dump taken this way was
                # lost when the phone restarted seconds after it finished
                f.flush()
                os.fsync(f.fileno())
            if done == length:
                log("   saved %-20s %10d bytes" % (safe, length))
            else:
                log("   %s incomplete: %d of %d bytes" % (safe, done, length))
        took = time.monotonic() - started
        dfd = os.open(out, os.O_RDONLY)
        os.fsync(dfd)
        os.close(dfd)
        log("   memory dump: %.1f MB in %.1f s, in %s" % (got / 1e6, took, out))
        self.dumped = True
        if self.args.reset_after_dump:
            self.send_cmd(RESET)
        else:
            self.complete = True

    def command_reply_done(self):
        name = os.path.join(self.args.out, "sahara-command-%d-%s.bin" % (
            self.raw_command, time.strftime("%Y%m%d-%H%M%S")))
        with open(name, "wb") as f:
            f.write(self.raw_data)
        log("   reply to command %d: %d bytes, saved as %s" % (self.raw_command, len(self.raw_data), name))
        self.raw_command = None
        # back to sending images
        self.send_cmd(SWITCH_MODE, 0)

    def run(self):
        for image in sorted(self.sources):
            s = self.sources[image]
            log("have image %2d: %-12s %9d bytes  %s" % (image, s.name, s.size, s.kind))
        for image in sorted(self.missing):
            log("no image   %2d: %s" % (image, self.missing[image]))
        poller = self.poller
        last = time.monotonic()
        while not self.failed:
            wait = self.args.after_done if self.complete else self.args.idle
            if self.complete and self.dumped:
                break
            events = poller.poll(1000)
            if not events:
                if self.args.efs_sync:
                    continue    # the modem syncs when it has something to save
                if time.monotonic() - last > wait:
                    if self.complete:
                        log("quiet for %d s after the last image" % wait)
                    else:
                        self.failed = "nothing from the modem for %d s" % wait
                        log(self.failed)
                    break
                continue
            try:
                pkt = os.read(self.fd, 0x10000)
            except OSError as e:
                self.failed = "reading from the channel failed: %s" % e
                log(self.failed)
                break
            if not pkt:
                if self.args.efs_sync:
                    log("the channel has gone away after %d storage syncs" % self.syncs)
                    return 0
                log("the channel has gone away%s" % (
                    ": the loader has moved on" if self.complete else " before the transfer finished"))
                if not self.complete:
                    self.failed = "channel closed early"
                break
            last = time.monotonic()
            self.handle(pkt)

        log("images completed, in order: %s" % (
            ", ".join("%d (%s)" % (i, self.sources[i].name) for i in self.done_images) or "none"))
        if self.failed:
            log("RESULT: failed: %s" % self.failed)
            return 1
        if self.dumped:
            log("RESULT: memory dump collected")
            return 0
        log("RESULT: all images transferred")
        return 0


def main():
    global LOGFILE
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("device", help="the Sahara channel's character device, e.g. /dev/mhi0_SAHARA")
    ap.add_argument("--firmware", default="/tmp/modem_b/image/sdx50m",
                    help="directory holding the modem's .mbn images")
    ap.add_argument("--partitions", default="/dev/disk/by-partlabel",
                    help="directory holding the phone's partitions by name")
    ap.add_argument("--out", default=".", help="where to save anything the modem hands over")
    ap.add_argument("--log", help="also write the log to this file")
    ap.add_argument("--idle", type=int, default=30, help="give up after this many seconds of silence")
    ap.add_argument("--after-done", type=int, default=20,
                    help="after the last image, keep listening this long")
    ap.add_argument("--command", type=int, default=9,
                    help="command to run if the modem enters command mode (9: memory-training data)")
    ap.add_argument("--max-read", type=int, default=512 << 20, help="largest single request to honour")
    ap.add_argument("--slice", type=int, default=4 << 20, help="largest piece written to the channel at once")
    ap.add_argument("--memory-debug", action="store_true",
                    help="collect the memory dump of a modem that has crashed, instead of stopping")
    ap.add_argument("--dump-chunk", type=int, default=1 << 20, help="bytes asked for per memory read")
    ap.add_argument("--dump-max", type=int, default=2 << 30, help="skip regions larger than this")
    ap.add_argument("--reset-after-dump", action="store_true",
                    help="tell the modem to restart once its memory has been read")
    ap.add_argument("--fd", type=int, help="use this open descriptor instead of opening the device (tests)")
    ap.add_argument("-v", "--verbose", action="store_true", help="log every request")
    ap.add_argument("--efs-sync", action="store_true",
                    help="stay on the running modem's EFS channel and save each storage sync it sends")
    args = ap.parse_args()
    if args.efs_sync:
        args.memory_debug = args.reset_after_dump = True
    if args.log:
        LOGFILE = open(args.log, "a")
    if args.fd is not None:
        fd = args.fd
    else:
        fd = os.open(args.device, os.O_RDWR)
    log("serving %s" % args.device)
    try:
        return Server(fd, args).run()
    finally:
        os.close(fd)


if __name__ == "__main__":
    sys.exit(main())
