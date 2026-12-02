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
// which mutter resets at start-up (see shell_floor_keeper).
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

/// The device package gives the user session a 30 % CPU utilization floor
/// (uclamp.min 307 of 1024, set on the session's systemd and inherited), but
/// mutter resets its main thread's to 0 as it starts, and so do the apps that
/// thread starts from the launcher. Put it back, every 10 s, unless Low Power
/// Mode (which takes the floor away on purpose) is on.
fn shell_floor_keeper(floor: u32) {
    loop {
        if !Path::new("/run/myeos/low-power").exists() {
            if let Ok(dir) = fs::read_dir("/proc") {
                for e in dir.flatten() {
                    let pid = e.file_name().to_string_lossy().into_owned();
                    if !pid.bytes().all(|b| b.is_ascii_digit()) {
                        continue;
                    }
                    let p = e.path();
                    if read_trim(&p.join("comm")).as_deref() != Some("gnome-shell") {
                        continue;
                    }
                    let status = fs::read_to_string(p.join("status")).unwrap_or_default();
                    let uid: u32 = status
                        .lines()
                        .find(|l| l.starts_with("Uid:"))
                        .and_then(|l| l.split_whitespace().nth(1))
                        .and_then(|u| u.parse().ok())
                        .unwrap_or(0);
                    if uid < 1000 {
                        continue; // the login screen's shell
                    }
                    let sched = fs::read_to_string(p.join("sched")).unwrap_or_default();
                    let min: u32 = sched
                        .lines()
                        .find(|l| l.starts_with("uclamp.min"))
                        .and_then(|l| l.split(':').nth(1))
                        .and_then(|v| v.trim().parse().ok())
                        .unwrap_or(floor);
                    if min < floor {
                        let ok = std::process::Command::new("/usr/sbin/uclampset")
                            .args(["-m", &floor.to_string(), "-p", &pid])
                            .status()
                            .map(|s| s.success())
                            .unwrap_or(false);
                        eprintln!("myeos-boost: GNOME Shell ({}) had a CPU floor of {}; set to {}: {}",
                            pid, min, floor, if ok { "done" } else { "failed" });
                    }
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
