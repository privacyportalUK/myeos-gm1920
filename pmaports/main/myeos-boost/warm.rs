// myeos-warm: reads the files GNOME Shell needs at its start into the page cache early in the boot.
//
// The session's shell starts about 9 s after the kernel and then waited for the disk for about 0.5 s
// (perf, 6 December 2026): files read for the first time in the boot, through read() and page faults.
// This reads them in ahead of it, from about 5 s, at idle priority (myeos-warm.service). With it the
// shell's disk waits went from 495 ms to 7 ms, and the lock screen came 0.7 s sooner.
//
//   myeos-warm boot      what the unit runs: "record" on the first boot and when asked, else "warm"
//   myeos-warm record    notes every file the shell opens (fanotify, on the root file system) until
//                        15 s after the shell appeared, then which parts of each are in the page cache
//                        (mincore), and writes them to the list, in the order the shell opened them
//                        (about 1300 files, 190 MB)
//   myeos-warm warm      reads the list's parts, in order; a file under /usr whose size or time has
//                        changed (an update) is left out and the next boot records the list again,
//                        while the shell's state and caches in the home folder are read as they are
//   myeos-warm again     makes the next boot record the list again
//   myeos-warm status    shows the list's size and its largest files
//
// Standard library only, like myeos-boost; the few system calls it needs are declared here.
use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::{Read, Write};
use std::os::unix::fs::{FileExt, MetadataExt, OpenOptionsExt};
use std::os::unix::io::{AsRawFd, FromRawFd};
use std::time::Instant;

const DIR: &str = "/var/lib/myeos-warm";
const LIST: &str = "/var/lib/myeos-warm/shell.list";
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
}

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

fn uptime() -> f64 {
    fs::read_to_string("/proc/uptime")
        .ok()
        .and_then(|s| s.split_whitespace().next().and_then(|x| x.parse().ok()))
        .unwrap_or(0.0)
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
fn page_map(path: &str, page: usize) -> Option<(u64, i64, Vec<u8>)> {
    let f = open_file(path)?;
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
    let (size, mtime, vec) = page_map(path, page)?;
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
    fs::create_dir_all(DIR).map_err(|e| e.to_string())?;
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

fn warm() -> Result<(), String> {
    let t0 = uptime();
    let start = Instant::now();
    let list = fs::read_to_string(LIST).map_err(|e| format!("{LIST}: {e}"))?;
    let (mut files, mut bytes, mut stale) = (0, 0u64, 0);
    // Plain reads, one at a time and in the order the shell opened the files: POSIX_FADV_WILLNEED and
    // readahead() read at most about 1.25 MB per call here (the device's largest request), and a
    // single stream leaves the disk free for the rest of the boot between requests.
    let mut buf = vec![0u8; 1 << 20];
    for line in list.lines() {
        let f: Vec<&str> = line.split('\t').collect();
        if f.len() != 5 {
            stale += 1;
            continue;
        }
        // A system file that changed (an update) makes the list out of date; the shell's own state and
        // caches in the home folder change at every start and are read in as they are.
        let system = f[0].starts_with("/usr/");
        let file = match open_file(f[0]) {
            Some(x) => x,
            None => {
                stale += system as usize;
                continue;
            }
        };
        match file.metadata() {
            Ok(md) if md.size().to_string() == f[1] && md.mtime().to_string() == f[2] => {}
            _ if !system => {}
            _ => {
                stale += 1;
                continue;
            }
        }
        for r in f[4].split(',') {
            let Some((o, l)) = r.split_once('+') else { continue };
            let (Ok(mut off), Ok(l)) = (o.parse::<u64>(), l.parse::<u64>()) else { continue };
            let end = off + l;
            while off < end {
                let n = ((end - off) as usize).min(buf.len());
                match file.read_at(&mut buf[..n], off) {
                    Ok(0) | Err(_) => break,
                    Ok(k) => {
                        off += k as u64;
                        bytes += k as u64;
                    }
                }
            }
        }
        files += 1;
    }
    if stale > 0 {
        let _ = fs::write(AGAIN, b"");
    }
    println!(
        "read {} files, {:.1} MB, from {:.2} s to {:.2} s{}",
        files,
        bytes as f64 / 1e6,
        t0,
        t0 + start.elapsed().as_secs_f64(),
        if stale > 0 { format!("; {stale} changed since the list was made, so the next boot records it again") } else { String::new() }
    );
    Ok(())
}

fn main() {
    let mode = std::env::args().nth(1).unwrap_or_else(|| "boot".into());
    let r = match mode.as_str() {
        "boot" => {
            if fs::metadata(LIST).is_err() || fs::metadata(AGAIN).is_ok() {
                record()
            } else {
                warm()
            }
        }
        "record" => record(),
        "warm" => warm(),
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
            println!("{} files, {:.1} MB{}", v.len(), total as f64 / 1e6,
                     if fs::metadata(AGAIN).is_ok() { "; the next boot records it again" } else { "" });
            for (p, b) in v.iter().take(15) {
                println!("  {:7.2} MB  {p}", *b as f64 / 1e6);
            }
            Ok(())
        }
        _ => Err("usage: myeos-warm boot|record|warm|again|status".into()),
    };
    if let Err(e) = r {
        eprintln!("myeos-warm: {e}");
        std::process::exit(1);
    }
}
