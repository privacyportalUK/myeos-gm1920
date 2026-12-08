// myeos-carrier: run the main modem on a carrier settings file that allows 5G,
// from MyeOS Android. What pmaports/main/myeos-modem/carrier-config does in
// MyeOS Linux, where qmicli and ModemManager are at hand; Android has neither,
// so this speaks to the modem itself.
//
// The modem picks a carrier settings file (MBN) by the SIM at every start. The
// UK operators' files leave 5G out of their radio policy; ROW_Commercial, also
// in the modem, has no policy of its own, so 5G is allowed (docs/5G.md). The
// choice lasts until the modem next starts, so each system has to make it.
//
//   myeos-carrier run [SECONDS]   wait for the SIM, then put WANT in place of any
//                                 file in REPLACE and keep watch for SECONDS
//                                 (default 600): what init starts
//   myeos-carrier status          the SIM, the network, the carrier files; changes nothing
//
// WANT and REPLACE come from carrier.conf (/vendor/etc/myeos on Android,
// /etc/myeos on MyeOS Linux, where this runs too, for testing).
//
// How it talks: QMI over QRTR, the router between the phone's processors. The
// modem is node 0. Its services are found by asking the name service (a
// NEW_LOOKUP to the control port), and a QMI message is a 7-byte header
// (kind, transaction, message, length) and a list of type-length-value fields,
// sent as one datagram. Three services are used: UIM (is the SIM waiting for
// its PIN), NAS (is the modem on the network) and PDC (the carrier files).
// A PDC request is acknowledged at once and answered later in an indication
// that carries the request's token.
//
// What it learnt from MyeOS Linux on 8 December 2026: a switch made while the
// SIM waits for its PIN is only left pending, and one made in the seconds after
// the PIN does not hold either. So nothing is tried until the SIM is ready, and
// after a PIN not until the modem is on the network again. Three switches at
// most, so that it never keeps restarting the radio.

use std::fs;
use std::io::Write;
use std::os::unix::net::UnixDatagram;
use std::process::exit;
use std::thread::sleep;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const AF_QIPCRTR: i32 = 42;
const SOCK_DGRAM: i32 = 2;
const POLLIN: i16 = 1;
const QRTR_PORT_CTRL: u32 = 0xffff_fffe;
const QRTR_TYPE_NEW_SERVER: u32 = 4;
const QRTR_TYPE_NEW_LOOKUP: u32 = 10;

const MODEM: u32 = 0;
const SVC_NAS: u32 = 3;
const SVC_UIM: u32 = 11;
const SVC_PDC: u32 = 36;

const QMI_REQUEST: u8 = 0;
const QMI_RESPONSE: u8 = 2;
const QMI_INDICATION: u8 = 4;

const NAS_GET_SERVING_SYSTEM: u16 = 0x0024;
const UIM_GET_CARD_STATUS: u16 = 0x002f;
const PDC_GET_SELECTED: u16 = 0x0022;
const PDC_SET_SELECTED: u16 = 0x0023;
const PDC_LIST: u16 = 0x0024;
const PDC_ACTIVATE: u16 = 0x0027;
const PDC_GET_INFO: u16 = 0x0028;
const PDC_SOFTWARE: u32 = 1;

#[repr(C)]
#[derive(Clone, Copy)]
struct SockaddrQrtr {
    family: u16,
    node: u32,
    port: u32,
}

#[repr(C)]
struct PollFd {
    fd: i32,
    events: i16,
    revents: i16,
}

extern "C" {
    fn socket(domain: i32, kind: i32, protocol: i32) -> i32;
    fn close(fd: i32) -> i32;
    fn getsockname(fd: i32, addr: *mut SockaddrQrtr, len: *mut u32) -> i32;
    fn sendto(fd: i32, buf: *const u8, len: usize, flags: i32, addr: *const SockaddrQrtr, alen: u32) -> isize;
    fn recvfrom(fd: i32, buf: *mut u8, len: usize, flags: i32, addr: *mut SockaddrQrtr, alen: *mut u32) -> isize;
    fn poll(fds: *mut PollFd, n: u64, timeout_ms: i32) -> i32;
}

type Res<T> = Result<T, String>;

fn log(text: &str) {
    eprintln!("myeos-carrier: {text}");
    // Android's log, where there is one: a header (buffer, thread, time) and
    // priority, tag and text, in one datagram
    if let Ok(s) = UnixDatagram::unbound() {
        let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
        let mut m = vec![0u8];
        m.extend_from_slice(&(std::process::id() as u16).to_le_bytes());
        m.extend_from_slice(&(now.as_secs() as u32).to_le_bytes());
        m.extend_from_slice(&now.subsec_nanos().to_le_bytes());
        m.push(4);
        m.extend_from_slice(b"myeos-carrier\0");
        m.extend_from_slice(text.as_bytes());
        m.push(0);
        let _ = s.send_to(&m, "/dev/socket/logdw");
    }
}

struct Qrtr {
    fd: i32,
    node: u32,
    txn: u16,
}

impl Drop for Qrtr {
    fn drop(&mut self) {
        unsafe { close(self.fd) };
    }
}

impl Qrtr {
    fn open() -> Res<Qrtr> {
        let fd = unsafe { socket(AF_QIPCRTR, SOCK_DGRAM, 0) };
        if fd < 0 {
            return Err(format!("no QRTR socket: {}", std::io::Error::last_os_error()));
        }
        let mut addr = SockaddrQrtr { family: 0, node: 0, port: 0 };
        let mut len = std::mem::size_of::<SockaddrQrtr>() as u32;
        if unsafe { getsockname(fd, &mut addr, &mut len) } < 0 {
            let e = std::io::Error::last_os_error();
            unsafe { close(fd) };
            return Err(format!("QRTR socket has no address: {e}"));
        }
        Ok(Qrtr { fd, node: addr.node, txn: 0 })
    }

    fn send(&self, node: u32, port: u32, data: &[u8]) -> Res<()> {
        let to = SockaddrQrtr { family: AF_QIPCRTR as u16, node, port };
        let n = unsafe { sendto(self.fd, data.as_ptr(), data.len(), 0, &to, std::mem::size_of::<SockaddrQrtr>() as u32) };
        if n < 0 {
            return Err(format!("send to {node}:{port}: {}", std::io::Error::last_os_error()));
        }
        Ok(())
    }

    /// One datagram, or None when `until` has passed.
    fn receive(&self, until: Instant) -> Res<Option<(SockaddrQrtr, Vec<u8>)>> {
        let left = until.saturating_duration_since(Instant::now());
        if left.is_zero() {
            return Ok(None);
        }
        let mut p = PollFd { fd: self.fd, events: POLLIN, revents: 0 };
        let n = unsafe { poll(&mut p, 1, left.as_millis().min(60_000) as i32) };
        if n < 0 {
            return Err(format!("poll: {}", std::io::Error::last_os_error()));
        }
        if n == 0 {
            return Ok(None);
        }
        let mut buf = vec![0u8; 65536];
        let mut from = SockaddrQrtr { family: 0, node: 0, port: 0 };
        let mut len = std::mem::size_of::<SockaddrQrtr>() as u32;
        let got = unsafe { recvfrom(self.fd, buf.as_mut_ptr(), buf.len(), 0, &mut from, &mut len) };
        if got < 0 {
            return Err(format!("receive: {}", std::io::Error::last_os_error()));
        }
        buf.truncate(got as usize);
        Ok(Some((from, buf)))
    }

    /// One request and its response's fields. With `token`, also the
    /// indication that answers it, whose fields are returned instead.
    fn call(&mut self, port: u32, message: u16, fields: &[u8], token: Option<u32>) -> Res<Vec<u8>> {
        self.txn = self.txn.wrapping_add(1).max(1);
        let mut m = vec![QMI_REQUEST];
        m.extend_from_slice(&self.txn.to_le_bytes());
        m.extend_from_slice(&message.to_le_bytes());
        m.extend_from_slice(&(fields.len() as u16).to_le_bytes());
        m.extend_from_slice(fields);
        self.send(MODEM, port, &m)?;

        let until = Instant::now() + Duration::from_secs(if token.is_some() { 30 } else { 8 });
        let mut response: Option<Vec<u8>> = None;
        let mut indication: Option<Vec<u8>> = None;
        loop {
            if let Some(r) = &response {
                match token {
                    None => return Ok(r.clone()),
                    Some(_) => {
                        if let Some(i) = indication.take() {
                            return Ok(i);
                        }
                    }
                }
            }
            let Some((from, d)) = self.receive(until)? else {
                return Err(format!(
                    "message 0x{message:04x}: no {} from the modem",
                    if response.is_none() { "answer" } else { "result" }
                ));
            };
            if from.node != MODEM || from.port != port || d.len() < 7 {
                continue;
            }
            let (kind, txn, msg) = (d[0], u16::from_le_bytes([d[1], d[2]]), u16::from_le_bytes([d[3], d[4]]));
            let len = u16::from_le_bytes([d[5], d[6]]) as usize;
            if msg != message || d.len() < 7 + len {
                continue;
            }
            let body = d[7..7 + len].to_vec();
            if kind == QMI_RESPONSE && txn == self.txn {
                let r = field(&body, 0x02).ok_or(format!("message 0x{message:04x}: answer without a result"))?;
                if r.len() < 4 || r[0] != 0 || r[1] != 0 {
                    let e = if r.len() >= 4 { u16::from_le_bytes([r[2], r[3]]) } else { 0 };
                    return Err(format!("message 0x{message:04x}: the modem refused it (QMI error {e})"));
                }
                response = Some(body);
            } else if kind == QMI_INDICATION {
                if let (Some(want), Some(t)) = (token, field(&body, 0x10)) {
                    if t.len() == 4 && u32::from_le_bytes([t[0], t[1], t[2], t[3]]) == want {
                        let r = field(&body, 0x01).unwrap_or(&[]);
                        if r.len() < 2 || r[0] != 0 || r[1] != 0 {
                            let e = if r.len() >= 2 { u16::from_le_bytes([r[0], r[1]]) } else { 0xffff };
                            return Err(format!("message 0x{message:04x}: the modem's result was error {e}"));
                        }
                        indication = Some(body);
                    }
                }
            }
        }
    }
}

/// The value of the first field of type `t` in a list of type-length-value fields.
fn field(fields: &[u8], t: u8) -> Option<&[u8]> {
    let mut i = 0;
    while i + 3 <= fields.len() {
        let len = u16::from_le_bytes([fields[i + 1], fields[i + 2]]) as usize;
        if i + 3 + len > fields.len() {
            return None;
        }
        if fields[i] == t {
            return Some(&fields[i + 3..i + 3 + len]);
        }
        i += 3 + len;
    }
    None
}

fn tlv(t: u8, value: &[u8]) -> Vec<u8> {
    let mut v = vec![t];
    v.extend_from_slice(&(value.len() as u16).to_le_bytes());
    v.extend_from_slice(value);
    v
}

/// The modem's port for a service, from the name service. A socket of its own:
/// the name service goes on sending news to whoever asked.
fn lookup(service: u32) -> Res<u32> {
    let q = Qrtr::open()?;
    let mut ask = Vec::new();
    for v in [QRTR_TYPE_NEW_LOOKUP, service, 0, 0, 0] {
        ask.extend_from_slice(&v.to_le_bytes());
    }
    q.send(q.node, QRTR_PORT_CTRL, &ask)?;
    let until = Instant::now() + Duration::from_secs(3);
    let mut found = None;
    while let Some((_, d)) = q.receive(until)? {
        if d.len() < 20 {
            continue;
        }
        let w: Vec<u32> = (0..5).map(|i| u32::from_le_bytes([d[i * 4], d[i * 4 + 1], d[i * 4 + 2], d[i * 4 + 3]])).collect();
        if w[0] != QRTR_TYPE_NEW_SERVER {
            continue;
        }
        if w[1] == 0 && w[2] == 0 && w[3] == 0 && w[4] == 0 {
            break;
        }
        // the 5G modem has a PDC service of its own, on another node
        if w[1] == service && w[3] == MODEM && found.is_none() {
            found = Some(w[4]);
        }
    }
    found.ok_or(format!("the modem offers no service {service} yet"))
}

#[derive(Clone, Copy, PartialEq, Debug)]
enum Sim {
    Absent,
    WaitsForCode,
    Ready,
    Other(u8),
}

/// The state of the SIM's main application: from UIM "Get Card Status".
fn sim(q: &mut Qrtr) -> Res<Sim> {
    let r = q.call(lookup(SVC_UIM)?, UIM_GET_CARD_STATUS, &[], None)?;
    let s = field(&r, 0x10).ok_or("card status without its field")?;
    if s.len() < 9 {
        return Err("card status too short".into());
    }
    let primary = u16::from_le_bytes([s[0], s[1]]);
    if primary == 0xffff {
        return Ok(Sim::Absent);
    }
    let (want_card, want_app) = ((primary >> 8) as usize, (primary & 0xff) as usize);
    let cards = s[8] as usize;
    let mut i = 9;
    for card in 0..cards {
        if i + 6 > s.len() {
            break;
        }
        let (card_state, apps) = (s[i], s[i + 5] as usize);
        i += 6;
        for app in 0..apps {
            if i + 7 > s.len() {
                return Err("card status cut short".into());
            }
            let state = s[i + 1];
            let aid = s[i + 6] as usize;
            let pins = i + 7 + aid;
            if pins + 7 > s.len() {
                return Err("card status cut short".into());
            }
            let pin1 = s[pins + 1];
            if card == want_card && app == want_app {
                return Ok(match (card_state, state, pin1) {
                    (c, _, _) if c != 1 => Sim::Absent,
                    (_, 7, _) => Sim::Ready,
                    // PIN or PUK asked for, or PIN1 switched on and not given yet
                    (_, 2, _) | (_, 3, _) | (_, _, 1) => Sim::WaitsForCode,
                    (_, other, _) => Sim::Other(other),
                });
            }
            i = pins + 7;
        }
    }
    Ok(Sim::Absent)
}

/// Is the modem registered on a network: from NAS "Get Serving System".
fn registered(q: &mut Qrtr) -> Res<bool> {
    let r = q.call(lookup(SVC_NAS)?, NAS_GET_SERVING_SYSTEM, &[], None)?;
    Ok(field(&r, 0x01).map(|v| !v.is_empty() && v[0] == 1).unwrap_or(false))
}

struct Config {
    id: Vec<u8>,
    name: String,
}

struct Files {
    all: Vec<Config>,
    active: Option<Vec<u8>>,
    pending: Option<Vec<u8>>,
}

impl Files {
    fn name_of(&self, id: &Option<Vec<u8>>) -> String {
        id.as_ref()
            .and_then(|i| self.all.iter().find(|c| &c.id == i))
            .map(|c| c.name.clone())
            .unwrap_or_default()
    }
}

fn type_with_id(id: &[u8]) -> Vec<u8> {
    let mut v = PDC_SOFTWARE.to_le_bytes().to_vec();
    v.push(id.len() as u8);
    v.extend_from_slice(id);
    v
}

/// Every software carrier file in the modem with its name, and which is
/// active and which is pending.
fn files(q: &mut Qrtr) -> Res<Files> {
    let port = lookup(SVC_PDC)?;
    let mut token = 0u32;
    let mut next = || {
        token += 1;
        token
    };

    let t = next();
    let mut ask = tlv(0x11, &PDC_SOFTWARE.to_le_bytes());
    ask.extend(tlv(0x10, &t.to_le_bytes()));
    let r = q.call(port, PDC_LIST, &ask, Some(t))?;
    let list = field(&r, 0x11).ok_or("list of carrier files without its field")?;
    let mut ids = Vec::new();
    let mut i = 1;
    for _ in 0..*list.first().unwrap_or(&0) {
        if i + 5 > list.len() {
            break;
        }
        let len = list[i + 4] as usize;
        if i + 5 + len > list.len() {
            break;
        }
        ids.push(list[i + 5..i + 5 + len].to_vec());
        i += 5 + len;
    }

    let t = next();
    let mut ask = tlv(0x01, &PDC_SOFTWARE.to_le_bytes());
    ask.extend(tlv(0x10, &t.to_le_bytes()));
    let r = q.call(port, PDC_GET_SELECTED, &ask, Some(t))?;
    let id_of = |f: u8| field(&r, f).filter(|v| !v.is_empty() && v.len() == 1 + v[0] as usize).map(|v| v[1..].to_vec());
    let (active, pending) = (id_of(0x11), id_of(0x12));

    let mut all = Vec::new();
    for id in ids {
        let t = next();
        let mut ask = tlv(0x01, &type_with_id(&id));
        ask.extend(tlv(0x10, &t.to_le_bytes()));
        let name = match q.call(port, PDC_GET_INFO, &ask, Some(t)) {
            Ok(r) => field(&r, 0x12)
                .filter(|v| !v.is_empty() && v.len() >= 1 + v[0] as usize)
                .map(|v| String::from_utf8_lossy(&v[1..1 + v[0] as usize]).into_owned())
                .unwrap_or_default(),
            Err(_) => String::new(),
        };
        all.push(Config { id, name });
    }
    Ok(Files { all, active, pending })
}

/// Select a carrier file and activate it: what `qmicli --pdc-activate-config` does.
fn activate(q: &mut Qrtr, id: &[u8]) -> Res<()> {
    let port = lookup(SVC_PDC)?;
    let mut ask = tlv(0x01, &type_with_id(id));
    ask.extend(tlv(0x10, &1001u32.to_le_bytes()));
    q.call(port, PDC_SET_SELECTED, &ask, Some(1001))?;
    let mut ask = tlv(0x01, &PDC_SOFTWARE.to_le_bytes());
    ask.extend(tlv(0x10, &1002u32.to_le_bytes()));
    q.call(port, PDC_ACTIVATE, &ask, Some(1002))?;
    Ok(())
}

/// WANT and REPLACE from carrier.conf, which is written for the shell: KEY="value".
fn settings() -> (String, Vec<String>) {
    let mut want = String::from("ROW_Commercial");
    let mut replace: Vec<String> =
        ["UK-VoLTE-Vodafone", "Telefonica_UK_Commercial", "H3G_UK_Commercial"].iter().map(|s| s.to_string()).collect();
    for path in ["/vendor/etc/myeos/carrier.conf", "/etc/myeos/carrier.conf"] {
        let Ok(text) = fs::read_to_string(path) else { continue };
        for line in text.lines() {
            let Some((key, value)) = line.split_once('=') else { continue };
            let value = value.trim().trim_matches('"');
            match key.trim() {
                "WANT" if !value.is_empty() => want = value.to_string(),
                "REPLACE" => replace = value.split_whitespace().map(|s| s.to_string()).collect(),
                _ => {}
            }
        }
        break;
    }
    (want, replace)
}

fn status() -> Res<()> {
    let mut q = Qrtr::open()?;
    println!("SIM: {:?}", sim(&mut q)?);
    println!("on a network: {}", if registered(&mut q)? { "yes" } else { "no" });
    let f = files(&mut q)?;
    let (want, replace) = settings();
    println!("wanted: {want}; replaced: {}", replace.join(" "));
    for c in &f.all {
        let mark = if Some(&c.id) == f.active.as_ref() {
            "active"
        } else if Some(&c.id) == f.pending.as_ref() {
            "pending"
        } else {
            ""
        };
        println!("  {:8} {}", mark, c.name);
    }
    Ok(())
}

/// Until `ok` says so or `secs` have passed, asking every `every` seconds.
fn wait_for(secs: u64, every: u64, mut ok: impl FnMut() -> bool) -> bool {
    let until = Instant::now() + Duration::from_secs(secs);
    loop {
        if ok() {
            return true;
        }
        if Instant::now() >= until {
            return false;
        }
        sleep(Duration::from_secs(every));
    }
}

fn run(watch: u64) -> Res<()> {
    let (want, replace) = settings();

    // The modem's services may not be there yet when Android has just started
    let mut said = false;
    while Qrtr::open().and_then(|mut q| sim(&mut q)).is_err() {
        if !said {
            log("the modem does not answer yet; waiting for it");
            said = true;
        }
        sleep(Duration::from_secs(5));
    }
    let mut q = Qrtr::open()?;

    // A SIM that waits for its PIN: however long that takes
    let mut waited = false;
    let mut last = None;
    loop {
        let s = sim(&mut q).unwrap_or(Sim::Other(0));
        if s == Sim::Ready {
            break;
        }
        if Some(s) != last {
            match s {
                Sim::WaitsForCode => log("the SIM waits for its PIN; nothing is switched until it has it"),
                Sim::Absent => log("no SIM; nothing to do until there is one"),
                _ => {}
            }
            last = Some(s);
        }
        waited = waited || s == Sim::WaitsForCode;
        sleep(Duration::from_secs(5));
    }
    if waited {
        log("the SIM has its PIN; waiting for the modem to be on the network");
        wait_for(120, 3, || registered(&mut q).unwrap_or(false));
        sleep(Duration::from_secs(10));
        log("the SIM is unlocked");
    }

    // The modem picks by the SIM again late in its own start: keep watch
    let until = Instant::now() + Duration::from_secs(watch);
    let mut switched = 0;
    let mut told = String::new();
    loop {
        match files(&mut q) {
            Ok(f) => {
                let active = f.name_of(&f.active);
                if replace.iter().any(|r| *r == active) {
                    let Some(w) = f.all.iter().find(|c| c.name == want) else {
                        log(&format!("{want} is not loaded in the modem"));
                        return Ok(());
                    };
                    if switched >= 3 {
                        log(&format!("the modem went back to {active} three times; leaving it"));
                        return Ok(());
                    }
                    log(&format!("modem chose {active}; using {want} instead"));
                    if let Err(e) = activate(&mut q, &w.id) {
                        log(&format!("the switch failed: {e}"));
                    }
                    switched += 1;
                } else if !active.is_empty() && active != told {
                    log(&format!("modem uses {active}"));
                    told = active;
                }
            }
            Err(e) => log(&format!("the carrier files could not be read: {e}")),
        }
        if Instant::now() >= until {
            return Ok(());
        }
        sleep(Duration::from_secs(30));
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let r = match args.get(1).map(|s| s.as_str()) {
        Some("status") => status(),
        Some("run") => run(args.get(2).and_then(|s| s.parse().ok()).unwrap_or(600)),
        _ => {
            let _ = writeln!(std::io::stderr(), "usage: myeos-carrier run [SECONDS] | status");
            exit(2);
        }
    };
    if let Err(e) = r {
        log(&e);
        exit(1);
    }
}
