// myeos-boost: lift the CPU and GPU clocks' floor while the phone is being
// touched, so what a touch starts (an app opening, the launcher, unlocking,
// scrolling) runs at speed from its first moment instead of waiting for the
// governor to notice the load. Android does the same on this phone ("input
// boost"); mainline Linux has nothing like it.
//
// It reads the touchscreen and the power key (evdev), and on the first event
// after a quiet spell raises scaling_min_freq of each CPU policy and the
// GPU's devfreq min_freq to the configured values (never above the current
// maximum, so Low Power Mode's caps hold). Each further event pushes the end
// out; DURATION_MS after the last one the floors go back to what they were.
// Only those two transitions write to sysfs: events in between cost nothing
// but a channel message. Standard library only.
//
// It also keeps the session's 30 % CPU floor on GNOME Shell's main thread,
// which the thread loses now and then (see shell_floor_keeper), and gives the
// shell the big cores while it starts (see start_boost).
//
// Settings: /etc/myeos/boost.conf (see there). Measured on 2 December 2026:
// apps reach their first frame 18-21 % sooner with the cores at full speed
// (docs/PERFORMANCE.md).

use std::collections::HashMap;
use std::fs;
use std::io::Read;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::UnixDatagram;
use std::path::{Path, PathBuf};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

// Output must never end the program. std's println! and eprintln! panic when the write fails, which it
// does when stdout is a pipe whose reader has gone (`| head`, an SSH connection that dropped) or the
// journal's end of it has closed, and the boost would stop with it.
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

const CONF: &str = "/etc/myeos/boost.conf";
// Anything sent here boosts as a touch would (tests, launches not started by
// a touch); and what has happened, for checking
const KICK: &str = "/run/myeos-boost.sock";
const STATE: &str = "/run/myeos-boost.state";
const CPUFREQ: &str = "/sys/devices/system/cpu/cpufreq";

// evdev
const EV_KEY: u16 = 0x01;
const EV_ABS: u16 = 0x03;
const BTN_TOUCH: u16 = 0x14a;
const KEY_POWER: u16 = 116;
const ABS_MT_POSITION_X: u32 = 0x35;
const EVENT_SIZE: usize = 24; // struct input_event on 64-bit: timeval 16, type 2, code 2, value 4

struct Config {
    duration: Duration,
    shell_floor: u32, // uclamp.min for GNOME Shell's main thread, 0 = leave it
    cpu: HashMap<String, Target>, // cpufreq policy name -> its floor while boosting
    gpu_path: Option<PathBuf>,
    gpu: Option<Target>,
    start: Start,
}

/// What GNOME Shell's process gets while it starts (boost.conf START_*)
#[derive(Clone)]
struct Start {
    max: Duration,  // the most it lasts; zero = no start boost
    cpus: Vec<u8>,  // CPUs its threads may run on (affinity bytes), empty = leave
    nice: i32,      // 0 = leave
    floor: u32,     // uclamp.min, 0 = leave
}

#[derive(Clone, Copy, Debug)]
enum Target {
    Max,
    Value(u64), // kHz for CPUs (cpufreq), Hz for the GPU (devfreq)
}

fn read_trim(p: &Path) -> Option<String> {
    fs::read_to_string(p).ok().map(|s| s.trim().to_string())
}

fn read_u64(p: &Path) -> Option<u64> {
    read_trim(p)?.parse().ok()
}

fn write(p: &Path, v: u64) -> bool {
    match fs::write(p, v.to_string()) {
        Ok(()) => true,
        Err(e) => {
            eprintln!("myeos-boost: {}: {}", p.display(), e);
            false
        }
    }
}

fn parse_target(v: &str) -> Option<Target> {
    if v == "max" {
        Some(Target::Max)
    } else {
        v.parse().ok().map(Target::Value)
    }
}

fn load_config() -> Config {
    let mut c = Config {
        duration: Duration::from_millis(1500),
        shell_floor: 307,
        cpu: HashMap::new(),
        gpu_path: None,
        gpu: None,
        start: Start { max: Duration::from_secs(8), cpus: cpu_mask("4-7"), nice: -10, floor: 0 },
    };
    let text = fs::read_to_string(CONF).unwrap_or_default();
    for line in text.lines() {
        let line = line.split('#').next().unwrap_or("").trim();
        let Some((k, v)) = line.split_once('=') else { continue };
        let (k, v) = (k.trim(), v.trim().trim_matches('"'));
        match k {
            "DURATION_MS" => {
                if let Ok(ms) = v.parse() {
                    c.duration = Duration::from_millis(ms)
                }
            }
            "GPU" => c.gpu_path = Some(PathBuf::from(v)),
            "SHELL_FLOOR" => {
                if let Ok(f) = v.parse() {
                    c.shell_floor = f
                }
            }
            "GPU_MIN_HZ" => c.gpu = parse_target(v),
            "START_MS" => {
                if let Ok(ms) = v.parse() {
                    c.start.max = Duration::from_millis(ms)
                }
            }
            "START_CPUS" => c.start.cpus = cpu_mask(v),
            "START_NICE" => {
                if let Ok(n) = v.parse::<i32>() {
                    c.start.nice = n.clamp(-20, 19)
                }
            }
            "START_FLOOR" => {
                if let Ok(f) = v.parse::<u32>() {
                    c.start.floor = f.min(1024)
                }
            }
            k if k.starts_with("CPU_") => {
                // CPU_policy4=1612800 (kHz) or max
                if let Some(t) = parse_target(v) {
                    c.cpu.insert(k[4..].to_string(), t);
                }
            }
            _ => {}
        }
    }
    c
}

/// One clock floor that can be raised and put back
struct Floor {
    min: PathBuf,
    max: PathBuf,
    target: Target,
    saved: Option<u64>,
    raised_to: Option<u64>,
}

impl Floor {
    fn raise(&mut self) {
        let (Some(cur), Some(max)) = (read_u64(&self.min), read_u64(&self.max)) else { return };
        let want = match self.target {
            Target::Max => max,
            Target::Value(v) => v.min(max),
        };
        if want <= cur {
            return;
        }
        if write(&self.min, want) {
            self.saved = Some(cur);
            self.raised_to = Some(want);
        }
    }

    fn release(&mut self) {
        if let (Some(saved), Some(raised)) = (self.saved.take(), self.raised_to.take()) {
            // someone else (Low Power Mode, tuned) changed it meanwhile: leave theirs
            if read_u64(&self.min) == Some(raised) {
                write(&self.min, saved);
            }
        }
    }
}

fn floors(c: &Config) -> Vec<Floor> {
    let mut out = Vec::new();
    if let Ok(dir) = fs::read_dir(CPUFREQ) {
        let mut names: Vec<String> =
            dir.flatten().map(|e| e.file_name().to_string_lossy().into_owned()).collect();
        names.sort();
        for name in names {
            if let Some(t) = c.cpu.get(&name) {
                let p = Path::new(CPUFREQ).join(&name);
                out.push(Floor {
                    min: p.join("scaling_min_freq"),
                    max: p.join("scaling_max_freq"),
                    target: *t,
                    saved: None,
                    raised_to: None,
                });
            }
        }
    }
    if let (Some(path), Some(t)) = (&c.gpu_path, c.gpu) {
        out.push(Floor {
            min: path.join("min_freq"),
            max: path.join("max_freq"),
            target: t,
            saved: None,
            raised_to: None,
        });
    }
    out
}

/// Whether a hex capability bitmap from sysfs (most significant word first)
/// has a bit set
fn has_bit(bitmap: &str, bit: u32) -> bool {
    let words: Vec<&str> = bitmap.split_whitespace().collect();
    let idx = (bit / 64) as usize;
    if idx >= words.len() {
        return false;
    }
    let word = words[words.len() - 1 - idx];
    u64::from_str_radix(word, 16).map(|w| w & (1u64 << (bit % 64)) != 0).unwrap_or(false)
}

/// Touchscreens (multitouch position) and power keys
fn input_devices() -> Vec<(PathBuf, String)> {
    let mut out = Vec::new();
    let Ok(dir) = fs::read_dir("/sys/class/input") else { return out };
    for e in dir.flatten() {
        let name = e.file_name().to_string_lossy().into_owned();
        if !name.starts_with("event") {
            continue;
        }
        let dev = e.path().join("device");
        let abs = read_trim(&dev.join("capabilities/abs")).unwrap_or_default();
        let key = read_trim(&dev.join("capabilities/key")).unwrap_or_default();
        let label = read_trim(&dev.join("name")).unwrap_or_default();
        if has_bit(&abs, ABS_MT_POSITION_X) || has_bit(&key, KEY_POWER as u32) {
            out.push((PathBuf::from("/dev/input").join(&name), label));
        }
    }
    out.sort();
    out
}

fn reader(path: PathBuf, tx: mpsc::Sender<()>) {
    loop {
        match fs::File::open(&path) {
            Ok(mut f) => {
                let mut buf = [0u8; EVENT_SIZE * 64];
                loop {
                    let n = match f.read(&mut buf) {
                        Ok(0) | Err(_) => break,
                        Ok(n) => n,
                    };
                    let mut wanted = false;
                    for ev in buf[..n].chunks_exact(EVENT_SIZE) {
                        let ty = u16::from_ne_bytes([ev[16], ev[17]]);
                        let code = u16::from_ne_bytes([ev[18], ev[19]]);
                        let value = i32::from_ne_bytes([ev[20], ev[21], ev[22], ev[23]]);
                        wanted |= match ty {
                            EV_ABS => true, // a finger down or moving
                            EV_KEY => (code == BTN_TOUCH || code == KEY_POWER) && value == 1,
                            _ => false,
                        };
                    }
                    if wanted && tx.send(()).is_err() {
                        return;
                    }
                }
            }
            Err(e) => eprintln!("myeos-boost: {}: {}", path.display(), e),
        }
        thread::sleep(Duration::from_secs(2));
    }
}

// libc (musl) and the kernel, for the shell's threads
extern "C" {
    fn sched_setaffinity(pid: i32, size: usize, mask: *const u8) -> i32;
    fn sched_getaffinity(pid: i32, size: usize, mask: *mut u8) -> i32;
    fn setpriority(which: i32, who: u32, prio: i32) -> i32;
    fn syscall(num: i64, ...) -> i64;
}
const PRIO_PROCESS: i32 = 0; // with a thread id: that thread only
const SYS_SCHED_SETATTR: i64 = 274; // arm64
const MASK_BYTES: usize = 128; // cpu_set_t
const LOW_POWER: &str = "/run/myeos/low-power";

#[repr(C)]
struct SchedAttr {
    size: u32,
    policy: u32,
    flags: u64,
    nice: i32,
    priority: u32,
    runtime: u64,
    deadline: u64,
    period: u64,
    util_min: u32,
    util_max: u32,
}

/// A thread's uclamp.min (of 1024), keeping its policy, nice and maximum
fn set_floor(tid: u32, value: u32) -> bool {
    const KEEP_POLICY_PARAMS_SET_MIN: u64 = 0x08 | 0x10 | 0x20;
    let a = SchedAttr {
        size: std::mem::size_of::<SchedAttr>() as u32,
        policy: 0,
        flags: KEEP_POLICY_PARAMS_SET_MIN,
        nice: 0,
        priority: 0,
        runtime: 0,
        deadline: 0,
        period: 0,
        util_min: value,
        util_max: 0,
    };
    unsafe { syscall(SYS_SCHED_SETATTR, tid as i64, &a as *const SchedAttr, 0i64) == 0 }
}

fn floor_of(pid: u32, tid: u32) -> Option<u32> {
    fs::read_to_string(format!("/proc/{}/task/{}/sched", pid, tid))
        .ok()?
        .lines()
        .find(|l| l.starts_with("uclamp.min"))?
        .split(':')
        .nth(1)?
        .trim()
        .parse()
        .ok()
}

fn affinity(tid: u32) -> Option<Vec<u8>> {
    let mut m = vec![0u8; MASK_BYTES];
    (unsafe { sched_getaffinity(tid as i32, MASK_BYTES, m.as_mut_ptr()) } == 0).then_some(m)
}

fn set_affinity(tid: u32, m: &[u8]) -> bool {
    unsafe { sched_setaffinity(tid as i32, m.len(), m.as_ptr()) == 0 }
}

/// "4-7" or "4,5,6,7" -> an affinity mask; empty if none
fn cpu_mask(spec: &str) -> Vec<u8> {
    let mut m = vec![0u8; MASK_BYTES];
    let mut any = false;
    for part in spec.split(',').map(str::trim).filter(|p| !p.is_empty()) {
        let (a, b) = part.split_once('-').unwrap_or((part, part));
        if let (Ok(a), Ok(b)) = (a.trim().parse::<usize>(), b.trim().parse::<usize>()) {
            for c in a..=b.min(MASK_BYTES * 8 - 1) {
                m[c / 8] |= 1 << (c % 8);
                any = true;
            }
        }
    }
    if any { m } else { Vec::new() }
}

/// Fields of /proc/PID/task/TID/stat from the state on (field 3 is [0])
fn stat(pid: u32, tid: u32) -> Vec<String> {
    let s = fs::read_to_string(format!("/proc/{}/task/{}/stat", pid, tid)).unwrap_or_default();
    s.rsplit_once(')').map(|(_, r)| r.split_whitespace().map(String::from).collect()).unwrap_or_default()
}

fn nice_of(pid: u32, tid: u32) -> Option<i32> {
    stat(pid, tid).get(16)?.parse().ok()
}

fn uptime() -> f64 {
    read_trim(Path::new("/proc/uptime"))
        .and_then(|s| s.split_whitespace().next().and_then(|v| v.parse().ok()))
        .unwrap_or(0.0)
}

/// Time a thread has spent on a CPU, ns
fn on_cpu(pid: u32) -> Option<u64> {
    read_trim(Path::new(&format!("/proc/{}/task/{}/schedstat", pid, pid)))?.split_whitespace().next()?.parse().ok()
}

fn pids(cgroup: &Path) -> Vec<u32> {
    fs::read_to_string(cgroup.join("cgroup.procs"))
        .unwrap_or_default()
        .lines()
        .filter_map(|l| l.trim().parse().ok())
        .collect()
}

fn tids(pid: u32) -> Vec<u32> {
    fs::read_dir(format!("/proc/{}/task", pid))
        .map(|d| d.flatten().filter_map(|e| e.file_name().to_str()?.parse().ok()).collect())
        .unwrap_or_default()
}

/// A user's (uid 1000 and up) GNOME Shell: its pid and its systemd unit's cgroup
fn find_shell() -> Option<(u32, PathBuf)> {
    for u in fs::read_dir("/sys/fs/cgroup/user.slice").ok()?.flatten() {
        let name = u.file_name().to_string_lossy().into_owned();
        let Some(uid) = name.strip_prefix("user-").and_then(|s| s.strip_suffix(".slice")) else { continue };
        if uid.parse::<u32>().map_or(true, |u| u < 1000) {
            continue; // the login screen's
        }
        let slice = u.path().join(format!("user@{}.service/session.slice", uid));
        let Ok(units) = fs::read_dir(&slice) else { continue };
        for unit in units.flatten() {
            let n = unit.file_name().to_string_lossy().into_owned();
            if !(n.starts_with("org.gnome.Shell@") && n.ends_with(".service")) {
                continue;
            }
            for pid in pids(&unit.path()) {
                if read_trim(Path::new(&format!("/proc/{}/comm", pid))).as_deref() == Some("gnome-shell") {
                    return Some((pid, unit.path()));
                }
            }
        }
    }
    None
}

/// GNOME Shell's start, from its exec to the lock screen, is about 2.7 s of
/// its main thread's work, while the rest of the session starts beside it:
/// at 11-12 s every core is 75-90 % busy. The main thread then spent 0.25 s
/// waiting for a CPU and 0.27 s on the little cores, which the session floor
/// does not prevent once all the big ones are busy (perf, 6 December 2026).
/// For the start, the shell's threads may run on START_CPUS only, at nice
/// START_NICE and, if set, with a floor of START_FLOOR; what it starts (ibus)
/// is put back to normal as it appears. It ends when the main thread goes
/// quiet (under 20 % of a CPU for 0.5 s), or after START_MS. Only for a shell
/// that starts in the first 2 minutes after myeos-boost does, so the polling
/// (a directory listing every 20 ms) stops with the boot. Measured: the lock
/// screen 0.24 s sooner (11.40 s against 11.65 s after the kernel's start,
/// six restarts each), and no time on the little cores.
fn start_boost(s: Start, floor_after: u32) {
    let t0 = Instant::now();
    let (pid, unit) = loop {
        if let Some(found) = find_shell() {
            break found;
        }
        if t0.elapsed() > Duration::from_secs(120) {
            return;
        }
        thread::sleep(Duration::from_millis(20));
    };
    let started_at = stat(pid, pid).get(19).and_then(|v| v.parse::<f64>().ok()).unwrap_or(0.0) / 100.0;
    if uptime() - started_at > 3.0 || Path::new(LOW_POWER).exists() {
        return; // already running when myeos-boost started, or Low Power Mode
    }
    let cpus_before = affinity(pid).unwrap_or_default();
    let nice_before = nice_of(pid, pid).unwrap_or(0);
    let boost = |tid: u32| {
        let mut ok = true;
        if !s.cpus.is_empty() {
            ok &= set_affinity(tid, &s.cpus);
        }
        if s.nice != 0 {
            ok &= unsafe { setpriority(PRIO_PROCESS, tid, s.nice) } == 0;
        }
        if s.floor > 0 {
            ok &= set_floor(tid, s.floor);
        }
        ok
    };
    // what still has the start's settings goes back to what the shell had
    let normal = |p: u32, tid: u32| {
        let mut n = 0;
        if !s.cpus.is_empty() && affinity(tid).as_deref() == Some(&s.cpus[..]) && !cpus_before.is_empty() {
            n += set_affinity(tid, &cpus_before) as u32;
        }
        if s.nice != 0 && nice_of(p, tid) == Some(s.nice) {
            n += (unsafe { setpriority(PRIO_PROCESS, tid, nice_before) } == 0) as u32;
        }
        if s.floor > 0 && floor_of(p, tid) == Some(s.floor) {
            let f = if Path::new(LOW_POWER).exists() { 0 } else { floor_after };
            n += set_floor(tid, f) as u32;
        }
        (n > 0) as u32
    };
    let ok = boost(pid);
    eprintln!(
        "myeos-boost: GNOME Shell ({}) started at {:.2} s, seen at {:.2} s: start boost {}",
        pid, started_at, uptime(), if ok { "on" } else { "failed" }
    );
    let begun = Instant::now();
    let mut last: std::collections::VecDeque<u64> = std::collections::VecDeque::new();
    let why = loop {
        thread::sleep(Duration::from_millis(100));
        let Some(ns) = on_cpu(pid) else { break "the shell exited" };
        for p in pids(&unit).into_iter().filter(|&p| p != pid) {
            for t in tids(p) {
                normal(p, t);
            }
        }
        last.push_back(ns);
        if last.len() > 6 {
            last.pop_front();
        }
        if begun.elapsed() >= Duration::from_millis(1500)
            && last.len() == 6
            && ns - last[0] < 100_000_000
        {
            break "quiet";
        }
        if begun.elapsed() >= s.max {
            break "time";
        }
    };
    let mut restored = 0;
    for p in pids(&unit) {
        for t in tids(p) {
            restored += normal(p, t);
        }
    }
    eprintln!(
        "myeos-boost: GNOME Shell's start boost off at {:.2} s ({}): its main thread {:.2} s on a CPU so far, {} threads put back",
        uptime(), why, on_cpu(pid).unwrap_or(0) as f64 / 1e9, restored
    );
}

/// The device package gives the user session a 30 % CPU utilization floor
/// (uclamp.min 307 of 1024, set on the session's systemd and inherited), but
/// GNOME Shell's main thread loses it now and then (seen about a minute into
/// a boot, and after a wake from suspend; not at its start), and so do the
/// apps that thread starts from the launcher. Put it back, every 10 s, unless
/// Low Power Mode (which takes the floor away on purpose) is on.
fn shell_floor_keeper(floor: u32) {
    loop {
        if !Path::new(LOW_POWER).exists() {
            if let Some((pid, _)) = find_shell() {
                if let Some(min) = floor_of(pid, pid).filter(|&m| m < floor) {
                    let ok = set_floor(pid, floor);
                    eprintln!("myeos-boost: GNOME Shell ({}) had a CPU floor of {}; set to {}: {}",
                        pid, min, floor, if ok { "done" } else { "failed" });
                }
            }
        }
        thread::sleep(Duration::from_secs(10));
    }
}

fn kicker(tx: mpsc::Sender<()>) {
    let _ = fs::remove_file(KICK);
    let sock = match UnixDatagram::bind(KICK) {
        Ok(s) => s,
        Err(e) => {
            eprintln!("myeos-boost: {}: {}", KICK, e);
            return;
        }
    };
    // the phone's user may ask too (group plugdev is set by the service)
    let _ = fs::set_permissions(KICK, fs::Permissions::from_mode(0o660));
    let mut buf = [0u8; 16];
    while sock.recv(&mut buf).is_ok() {
        if tx.send(()).is_err() {
            return;
        }
    }
}

fn save_state(boosts: u64, boosted: bool) {
    let _ = fs::write(STATE, format!("boosts={}\nboosted={}\n", boosts, boosted as u8));
}

fn main() {
    let config = load_config();
    let mut floors = floors(&config);
    let devices = input_devices();
    if floors.is_empty() || devices.is_empty() {
        eprintln!("myeos-boost: nothing to do ({} floors, {} input devices)", floors.len(), devices.len());
        std::process::exit(1);
    }
    let names: Vec<String> = devices.iter().map(|(p, n)| format!("{} ({})", n, p.display())).collect();
    eprintln!(
        "myeos-boost: {} for {} ms after each touch; floors: {}",
        names.join(", "),
        config.duration.as_millis(),
        floors
            .iter()
            .map(|f| format!("{} -> {:?}", f.min.display(), f.target))
            .collect::<Vec<_>>()
            .join(", ")
    );

    let (tx, rx) = mpsc::channel::<()>();
    for (path, _) in devices {
        let tx = tx.clone();
        thread::spawn(move || reader(path, tx));
    }
    {
        let tx = tx.clone();
        thread::spawn(move || kicker(tx));
    }
    drop(tx);
    if config.shell_floor > 0 {
        let f = config.shell_floor;
        thread::spawn(move || shell_floor_keeper(f));
    }
    if !config.start.max.is_zero() {
        let (s, f) = (config.start.clone(), config.shell_floor);
        thread::spawn(move || start_boost(s, f));
    }
    let mut boosts: u64 = 0;
    save_state(0, false);

    let mut until: Option<Instant> = None;
    loop {
        let msg = match until {
            Some(t) => rx.recv_timeout(t.saturating_duration_since(Instant::now())),
            None => rx.recv().map_err(|_| mpsc::RecvTimeoutError::Disconnected),
        };
        match msg {
            Ok(()) => {
                if until.is_none() {
                    for f in floors.iter_mut() {
                        f.raise();
                    }
                    boosts += 1;
                    save_state(boosts, true);
                }
                until = Some(Instant::now() + config.duration);
                // take whatever else is queued without waking again
                while rx.try_recv().is_ok() {}
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {
                for f in floors.iter_mut() {
                    f.release();
                }
                until = None;
                save_state(boosts, false);
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => {
                for f in floors.iter_mut() {
                    f.release();
                }
                return;
            }
        }
    }
}
