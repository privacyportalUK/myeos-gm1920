// myeos-warm: reads files the boot is about to need into the page cache before they are asked for:
// GNOME Shell's start-up files, and what systemd and the services open on the way to the shell.
//
// The session's shell starts about 9 s after the kernel and then waited for the disk for about 0.5 s
// (perf, 6 December 2026): files read for the first time in the boot, through read() and page faults.
// This reads them in ahead of it, from about 5 s, at idle priority (myeos-warm.service). With it the
// shell's disk waits went from 495 ms to 7 ms, and the lock screen came 0.7 s sooner.
//
//   myeos-warm boot      what the unit runs: "record" on the first boot and when asked, else "warm"
//   myeos-warm record    notes every file opened on the root file system (fanotify) until 15 s after
//                        the shell appeared, then which parts of each are in the page cache (mincore),
//                        and writes two lists, each in the order of the opens: what the shell opened
//                        (shell.list, about 1300 files, 190 MB) and what anything opened before the
//                        shell's first open (boot.list, about 2400 files, 360 MB: the services and
//                        the session on the way to it)
//   myeos-warm warm      reads the shell list's parts that are not in memory yet, in order; a file
//                        under /usr whose size or time has changed (an update) is left out, while
//                        state and caches outside /usr are read as they are. If such a file is in
//                        either list, the next boot records the lists again
//   myeos-warm early     what the initramfs runs, in the root file system (chroot), just before it
//                        starts systemd (hooks-cleanup/80-myeos-warm-init.sh): reads init.list, the
//                        files systemd itself needs first (whole files; written by
//                        myeos-warm-init-list), then boot.list's parts and shell.list's, in order, as
//                        one reader at normal priority. The two recorded lists are left alone on a
//                        boot that records, so that they hold what was really used
//   myeos-warm again     makes the next boot record the lists again
//   myeos-warm status    shows the lists' sizes and the shell list's largest files
//
// The services systemd starts first each waited for the disk for their own code (journald 0.34 s,
// NetworkManager 0.19 s, GDM 0.09 s in a start traced on 7 December 2026), as systemd did for its own.
// What was tried for `early` that day, each over four restarts in turn with the others:
// - It reads systemd's files first, with nothing in front of them. A version that looked at every listed
//   file before reading any (0.4 s of disk waits for 3,700 inodes) made systemd wait for its own files
//   again: its first job came 0.25 s later.
// - One reader. Three at once had everything in memory by about 4 s instead of 5.5 s, and the lock
//   screen came no sooner (the boot is short of CPU from about 3 s, not of disk), while journald's move
//   of the early log to /var took half as long again beside them.
// - It reads the shell's list too. When it left that to the unit, the unit's reads, at idle priority,
//   were held back behind this reader's until it had finished, and in one start of ten they ended 1.4 s
//   after the shell had started (the lock screen 0.5 s later). The unit still reads what is missing,
//   which is all of the shell's list when the initramfs has not run this.
//
// Standard library only, like myeos-boost; the few system calls it needs are declared here.
use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::{Read, Write};
use std::os::unix::fs::{FileExt, MetadataExt, OpenOptionsExt};
use std::os::unix::io::{AsRawFd, FromRawFd};
use std::time::Instant;

// Output must never end the program. std's println! and eprintln! panic when the write fails, which it
// does when stdout is a pipe whose reader has gone (`| head`, an SSH connection that dropped) or the
// journal's end of it has closed, and the read-ahead would stop part way.
// These two take their place for the whole file: they write and ignore the result.
macro_rules! println {
    ($($arg:tt)*) => {{
        use std::io::Write as _;
        let _ = writeln!(std::io::stdout(), $($arg)*);
    }};
}
macro_rules! eprintln {
    ($($arg:tt)*) => {{
        use std::io::Write as _;
        let _ = writeln!(std::io::stderr(), $($arg)*);
    }};
}

const DIR: &str = "/var/lib/myeos-warm";
const LIST: &str = "/var/lib/myeos-warm/shell.list";
const BOOT_LIST: &str = "/var/lib/myeos-warm/boot.list";
const INIT_LIST: &str = "/var/lib/myeos-warm/init.list";
// Not for the boot list: the journal (journald opens it; it is new at every start), and these lists
const BOOT_SKIP: [&str; 3] = ["/var/log/journal/", "/var/lib/myeos-warm/", "/var/lib/myeos-perf/"];
const AGAIN: &str = "/var/lib/myeos-warm/record-next-boot";
const SHELL: &str = "gnome-shell";

extern "C" {
    fn fanotify_init(flags: u32, event_f_flags: u32) -> i32;
    fn fanotify_mark(fd: i32, flags: u32, mask: u64, dirfd: i32, path: *const u8) -> i32;
    fn poll(fds: *mut PollFd, nfds: u64, timeout: i32) -> i32;
    fn close(fd: i32) -> i32;
    fn mmap(addr: *mut u8, len: usize, prot: i32, flags: i32, fd: i32, off: i64) -> *mut u8;
    fn munmap(addr: *mut u8, len: usize) -> i32;
    fn mincore(addr: *mut u8, len: usize, vec: *mut u8) -> i32;
    fn sysconf(name: i32) -> i64;
    fn clock_gettime(clock: i32, ts: *mut Timespec) -> i32;
}

#[repr(C)]
struct Timespec {
    sec: i64,
    nsec: i64,
}

const CLOCK_MONOTONIC: i32 = 1;

#[repr(C)]
struct PollFd {
    fd: i32,
    events: i16,
    revents: i16,
}

const FAN_CLOEXEC: u32 = 0x1;
const FAN_UNLIMITED_QUEUE: u32 = 0x10;
const FAN_MARK_ADD: u32 = 0x1;
const FAN_MARK_FILESYSTEM: u32 = 0x100;
const FAN_OPEN: u64 = 0x20;
const O_CLOEXEC: u32 = 0o2000000;
const O_NOATIME: i32 = 0o1000000;
const AT_FDCWD: i32 = -100;
const PROT_READ: i32 = 1;
const MAP_SHARED: i32 = 1;
const SC_PAGESIZE: i32 = 30;

// Seconds since the kernel's start (CLOCK_MONOTONIC, as in the journal). Not from /proc/uptime: the
// initramfs runs `early` inside the root file system before /proc is there.
fn uptime() -> f64 {
    let mut ts = Timespec { sec: 0, nsec: 0 };
    if unsafe { clock_gettime(CLOCK_MONOTONIC, &mut ts) } != 0 {
        return 0.0;
    }
    ts.sec as f64 + ts.nsec as f64 / 1e9
}

fn shell_pids() -> Vec<i32> {
    let mut v = Vec::new();
    if let Ok(rd) = fs::read_dir("/proc") {
        for e in rd.flatten() {
            if let Ok(pid) = e.file_name().to_string_lossy().parse::<i32>() {
                if fs::read_to_string(format!("/proc/{pid}/comm")).map(|c| c.trim_end() == SHELL).unwrap_or(false) {
                    v.push(pid);
                }
            }
        }
    }
    v
}

fn open_file(path: &str) -> Option<fs::File> {
    fs::OpenOptions::new()
        .read(true)
        .custom_flags(O_NOATIME)
        .open(path)
        .or_else(|_| fs::File::open(path))
        .ok()
}

// Which of a file's pages are in the page cache (mincore), with its size and time.
fn page_map(f: &fs::File, page: usize) -> Option<(u64, i64, Vec<u8>)> {
    let md = f.metadata().ok()?;
    if !md.is_file() || md.size() == 0 {
        return None;
    }
    let len = md.size() as usize;
    let mut vec = vec![0u8; (len + page - 1) / page];
    unsafe {
        let p = mmap(std::ptr::null_mut(), len, PROT_READ, MAP_SHARED, f.as_raw_fd(), 0);
        if p as isize == -1 {
            return None;
        }
        let ok = mincore(p, len, vec.as_mut_ptr()) == 0;
        munmap(p, len);
        if !ok {
            return None;
        }
    }
    Some((md.size(), md.mtime(), vec))
}

// The parts of a file in the page cache, as (offset, length) in bytes.
fn resident(path: &str, page: usize) -> Option<(u64, i64, Vec<(u64, u64)>)> {
    let (size, mtime, vec) = page_map(&open_file(path)?, page)?;
    let mut ranges = Vec::new();
    let mut i = 0;
    while i < vec.len() {
        if vec[i] & 1 != 0 {
            let s = i;
            while i < vec.len() && vec[i] & 1 != 0 {
                i += 1;
            }
            ranges.push(((s * page) as u64, ((i - s) * page) as u64));
        } else {
            i += 1;
        }
    }
    Some((size, mtime, ranges))
}

fn record() -> Result<(), String> {
    let t0 = uptime();
    let fan = unsafe { fanotify_init(FAN_CLOEXEC | FAN_UNLIMITED_QUEUE, O_CLOEXEC) };
    if fan < 0 {
        return Err(format!("fanotify_init: {}", std::io::Error::last_os_error()));
    }
    if unsafe { fanotify_mark(fan, FAN_MARK_ADD | FAN_MARK_FILESYSTEM, FAN_OPEN, AT_FDCWD, b"/\0".as_ptr()) } < 0 {
        return Err(format!("fanotify_mark: {}", std::io::Error::last_os_error()));
    }
    let mut fanf = unsafe { fs::File::from_raw_fd(fan) };
    let start = Instant::now();
    let mut opens: Vec<(i32, String, f64)> = Vec::new();
    let mut shell_seen: Option<f64> = None;
    let mut last_scan = 0.0;
    let mut buf = vec![0u8; 256 * 1024];
    loop {
        let now = t0 + start.elapsed().as_secs_f64();
        if shell_seen.is_none() && now - last_scan >= 0.5 {
            last_scan = now;
            if !shell_pids().is_empty() {
                shell_seen = Some(now);
            }
        }
        let end = match shell_seen {
            Some(t) => t + 15.0,
            None => t0 + 120.0,
        };
        if now >= end {
            break;
        }
        let mut pfd = PollFd { fd: fan, events: 1, revents: 0 };
        if unsafe { poll(&mut pfd, 1, 200) } <= 0 {
            continue;
        }
        let n = match fanf.read(&mut buf) {
            Ok(n) => n,
            Err(_) => continue,
        };
        let mut off = 0;
        while off + 24 <= n {
            let len = u32::from_ne_bytes(buf[off..off + 4].try_into().unwrap()) as usize;
            let fd = i32::from_ne_bytes(buf[off + 16..off + 20].try_into().unwrap());
            let pid = i32::from_ne_bytes(buf[off + 20..off + 24].try_into().unwrap());
            if fd >= 0 {
                if let Ok(p) = fs::read_link(format!("/proc/self/fd/{fd}")) {
                    opens.push((pid, p.to_string_lossy().into_owned(), t0 + start.elapsed().as_secs_f64()));
                }
                unsafe { close(fd) };
            }
            if len < 24 {
                break;
            }
            off += len;
        }
    }
    drop(fanf);

    let pids: HashSet<i32> = shell_pids().into_iter().collect();
    if pids.is_empty() {
        return Err("no gnome-shell running at the end; list not written".into());
    }
    let page = unsafe { sysconf(SC_PAGESIZE) } as usize;
    fs::create_dir_all(DIR).map_err(|e| e.to_string())?;

    // What anything opened before the shell's first open: the boot list.
    let t_shell = opens.iter().filter(|(p, _, _)| pids.contains(p)).map(|(_, _, t)| *t).fold(f64::MAX, f64::min);
    let mut seen = HashSet::new();
    let mut out = String::new();
    let (mut bfiles, mut bbytes) = (0, 0u64);
    for (_, path, t) in &opens {
        if *t >= t_shell {
            break;
        }
        if path.contains('\t') || path.contains('\n') || BOOT_SKIP.iter().any(|d| path.starts_with(d)) || !seen.insert(path.clone()) {
            continue;
        }
        if let Some((size, mtime, ranges)) = resident(path, page) {
            if ranges.is_empty() {
                continue;
            }
            let r: Vec<String> = ranges.iter().map(|(o, l)| format!("{o}+{l}")).collect();
            bbytes += ranges.iter().map(|(_, l)| l).sum::<u64>();
            bfiles += 1;
            out += &format!("{path}\t{size}\t{mtime}\t{t:.2}\t{}\n", r.join(","));
        }
    }
    let tmp = format!("{BOOT_LIST}.new");
    fs::File::create(&tmp).and_then(|mut f| f.write_all(out.as_bytes())).map_err(|e| e.to_string())?;
    fs::rename(&tmp, BOOT_LIST).map_err(|e| e.to_string())?;
    println!(
        "recorded the boot list: {} files, {:.1} MB in the page cache, opened before the shell's first open at {:.1} s",
        bfiles,
        bbytes as f64 / 1e6,
        t_shell
    );

    let mut seen = HashSet::new();
    let mut out = String::new();
    let (mut files, mut bytes) = (0, 0u64);
    for (pid, path, t) in &opens {
        if !pids.contains(pid) || path.contains('\t') || path.contains('\n') || !seen.insert(path.clone()) {
            continue;
        }
        if let Some((size, mtime, ranges)) = resident(path, page) {
            if ranges.is_empty() {
                continue;
            }
            let r: Vec<String> = ranges.iter().map(|(o, l)| format!("{o}+{l}")).collect();
            bytes += ranges.iter().map(|(_, l)| l).sum::<u64>();
            files += 1;
            out += &format!("{path}\t{size}\t{mtime}\t{t:.2}\t{}\n", r.join(","));
        }
    }
    let tmp = format!("{LIST}.new");
    fs::File::create(&tmp).and_then(|mut f| f.write_all(out.as_bytes())).map_err(|e| e.to_string())?;
    fs::rename(&tmp, LIST).map_err(|e| e.to_string())?;
    let _ = fs::remove_file(AGAIN);
    println!(
        "recorded {} of {} opens, by the shell ({} files, {:.1} MB in the page cache), from {:.1} s to {:.1} s",
        opens.iter().filter(|(p, _, _)| pids.contains(p)).count(),
        opens.len(),
        files,
        bytes as f64 / 1e6,
        t0,
        uptime()
    );
    Ok(())
}

// One entry of a list, as record writes them: a file, its size and time then, and the parts of it that
// were in the page cache.
struct Entry {
    path: String,
    size: String,
    mtime: String,
    parts: Vec<(u64, u64)>,
}

// A list's entries, in order, and how many of its lines are not entries.
fn entries(path: &str) -> Result<(Vec<Entry>, usize), String> {
    let list = fs::read_to_string(path).map_err(|e| format!("{path}: {e}"))?;
    let (mut v, mut bad) = (Vec::new(), 0);
    for line in list.lines() {
        let f: Vec<&str> = line.split('\t').collect();
        if f.len() != 5 {
            bad += 1;
            continue;
        }
        let parts = f[4]
            .split(',')
            .filter_map(|r| r.split_once('+'))
            .filter_map(|(o, l)| Some((o.parse::<u64>().ok()?, l.parse::<u64>().ok()?)))
            .collect();
        v.push(Entry { path: f[0].to_string(), size: f[1].to_string(), mtime: f[2].to_string(), parts });
    }
    Ok((v, bad))
}

// Reads the parts of an entry's file that are not in the page cache yet (what another reader, or the
// boot itself, has already read in is left alone). Returns the bytes read, or None when the entry is out
// of date: a system file that has changed (an update). State and caches outside /usr change at every
// start and are read in as they are.
fn read_entry(e: &Entry, buf: &mut [u8], page: usize) -> Option<u64> {
    let system = e.path.starts_with("/usr/");
    let Some(file) = open_file(&e.path) else {
        return if system { None } else { Some(0) };
    };
    match file.metadata() {
        Ok(md) if md.size().to_string() == e.size && md.mtime().to_string() == e.mtime => {}
        _ if !system => {}
        _ => return None,
    }
    let have = page_map(&file, page).map(|(_, _, v)| v).unwrap_or_default();
    let there = |pg: usize| have.get(pg).map(|b| b & 1 != 0).unwrap_or(false);
    let mut bytes = 0u64;
    for &(o, l) in &e.parts {
        let (mut off, end) = (o, o.saturating_add(l));
        while off < end {
            let pg = (off as usize) / page;
            if there(pg) {
                off = ((pg + 1) * page) as u64;
                continue;
            }
            // up to the next page that is there, or the buffer's size
            let mut stop = pg + 1;
            while ((stop * page) as u64) < end && stop - pg < buf.len() / page && !there(stop) {
                stop += 1;
            }
            let n = (((stop * page) as u64).min(end) - off) as usize;
            match file.read_at(&mut buf[..n], off) {
                Ok(0) | Err(_) => break,
                Ok(k) => {
                    off += k as u64;
                    bytes += k as u64;
                }
            }
        }
    }
    Some(bytes)
}

// Reads a list's files in, in order. Returns the files and bytes read, and how many entries are out of
// date.
fn read_list(path: &str, buf: &mut [u8]) -> Result<(usize, u64, usize), String> {
    let (list, mut stale) = entries(path)?;
    let page = unsafe { sysconf(SC_PAGESIZE) } as usize;
    let (mut files, mut bytes) = (0, 0u64);
    for e in &list {
        match read_entry(e, buf, page) {
            Some(b) => {
                files += (b > 0) as usize;
                bytes += b;
            }
            None => stale += 1,
        }
    }
    Ok((files, bytes, stale))
}

fn recording_due() -> bool {
    fs::metadata(LIST).is_err() || fs::metadata(BOOT_LIST).is_err() || fs::metadata(AGAIN).is_ok()
}

fn warm() -> Result<(), String> {
    let t0 = uptime();
    let start = Instant::now();
    // Plain reads, one at a time and in the order the shell opened the files: POSIX_FADV_WILLNEED and
    // readahead() read at most about 1.25 MB per call here (the device's largest request), and a
    // single stream leaves the disk free for the rest of the boot between requests.
    let mut buf = vec![0u8; 1 << 20];
    let (files, bytes, stale) = read_list(LIST, &mut buf)?;
    // The boot list is `early`'s to read; whether it is still good is looked at here, after the reads
    // and at this unit's idle priority, for the next boot.
    let stale = stale + stale_in(BOOT_LIST);
    if stale > 0 {
        let _ = fs::write(AGAIN, b"");
    }
    println!(
        "read {} files, {:.1} MB, that were not in memory yet, from {:.2} s to {:.2} s{}",
        files,
        bytes as f64 / 1e6,
        t0,
        t0 + start.elapsed().as_secs_f64(),
        if stale > 0 { format!("; {stale} changed since the lists were made, so the next boot records them again") } else { String::new() }
    );
    Ok(())
}

// How many entries of a list are out of date (as read_list counts them), without reading any.
fn stale_in(path: &str) -> usize {
    let mut stale = 0;
    for line in fs::read_to_string(path).unwrap_or_default().lines() {
        let f: Vec<&str> = line.split('\t').collect();
        if f.len() != 5 {
            stale += 1;
        } else if f[0].starts_with("/usr/") {
            match fs::metadata(f[0]) {
                Ok(md) if md.size().to_string() == f[1] && md.mtime().to_string() == f[2] => {}
                _ => stale += 1,
            }
        }
    }
    stale
}

// Run by the initramfs just before systemd starts (see the top). Says what it did in the kernel log:
// nothing else is listening yet.
fn early() -> Result<(), String> {
    let t0 = uptime();
    let mut buf = vec![0u8; 1 << 20];
    // systemd's own files, whole, on every boot (it reads them the same on a boot that records), and
    // before anything else: systemd is about to start
    let (mut n_init, mut b_init) = (0, 0u64);
    for l in fs::read_to_string(INIT_LIST).unwrap_or_default().lines().filter(|l| !l.is_empty()) {
        let Some(file) = open_file(&format!("/{l}")) else { continue };
        let mut off = 0u64;
        while let Ok(k) = file.read_at(&mut buf, off) {
            if k == 0 {
                break;
            }
            off += k as u64;
        }
        n_init += 1;
        b_init += off;
    }
    let t1 = uptime();
    // Then what the boot opens on its way to the shell, and what the shell opens, in that order. An
    // entry that an update has changed is left out here; the unit (`warm`) sees it too and has the next
    // boot record.
    let rest = if recording_due() {
        "the boot's and the shell's lists not read, this boot records them".to_string()
    } else {
        let page = unsafe { sysconf(SC_PAGESIZE) } as usize;
        let mut said = Vec::new();
        for (path, whose) in [(BOOT_LIST, "the boot's"), (LIST, "the shell's")] {
            let list = entries(path).unwrap_or_default().0;
            let (mut files, mut bytes, mut stale) = (0, 0u64, 0);
            for e in &list {
                match read_entry(e, &mut buf, page) {
                    Some(b) => {
                        files += (b > 0) as usize;
                        bytes += b;
                    }
                    None => stale += 1,
                }
            }
            said.push(format!(
                "{whose} {files} files, {:.1} MB, by {:.2} s{}",
                bytes as f64 / 1e6,
                uptime(),
                if stale > 0 { format!(" ({stale} have changed and were left out)") } else { String::new() }
            ));
        }
        said.join("; ")
    };
    let msg = format!(
        "myeos-warm: read ahead from {:.2} s: systemd's {} files, {:.1} MB, by {:.2} s; {}\n",
        t0,
        n_init,
        b_init as f64 / 1e6,
        t1,
        rest
    );
    let _ = fs::OpenOptions::new().write(true).open("/dev/kmsg").and_then(|mut f| f.write_all(msg.as_bytes()));
    Ok(())
}

fn main() {
    let mode = std::env::args().nth(1).unwrap_or_else(|| "boot".into());
    let r = match mode.as_str() {
        "boot" => {
            if recording_due() {
                record()
            } else {
                warm()
            }
        }
        "record" => record(),
        "warm" => warm(),
        "early" => early(),
        "again" => fs::create_dir_all(DIR).and_then(|_| fs::write(AGAIN, b"")).map_err(|e| e.to_string()),
        "status" => {
            let list = fs::read_to_string(LIST).unwrap_or_default();
            let mut per: HashMap<&str, u64> = HashMap::new();
            let mut total = 0u64;
            for line in list.lines() {
                let f: Vec<&str> = line.split('\t').collect();
                if f.len() != 5 {
                    continue;
                }
                let b: u64 = f[4].split(',').filter_map(|r| r.split_once('+')).filter_map(|(_, l)| l.parse::<u64>().ok()).sum();
                total += b;
                per.insert(f[0], b);
            }
            let mut v: Vec<_> = per.into_iter().collect();
            v.sort_by(|a, b| b.1.cmp(&a.1));
            let boot = fs::read_to_string(BOOT_LIST).unwrap_or_default();
            let bbytes: u64 = boot
                .lines()
                .filter_map(|l| l.split('\t').nth(4))
                .flat_map(|r| r.split(','))
                .filter_map(|r| r.split_once('+'))
                .filter_map(|(_, l)| l.parse::<u64>().ok())
                .sum();
            println!("boot list: {} files, {:.1} MB", boot.lines().count(), bbytes as f64 / 1e6);
            println!("shell list: {} files, {:.1} MB{}", v.len(), total as f64 / 1e6,
                     if recording_due() { "; the next boot records the lists again" } else { "" });
            for (p, b) in v.iter().take(15) {
                println!("  {:7.2} MB  {p}", *b as f64 / 1e6);
            }
            Ok(())
        }
        _ => Err("usage: myeos-warm boot|record|warm|early|again|status".into()),
    };
    if let Err(e) = r {
        eprintln!("myeos-warm: {e}");
        std::process::exit(1);
    }
}
