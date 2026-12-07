// myeos-slot: A/B slot control for the OnePlus 7 Pro 5G, MyeOS Linux on slot A and MyeOS Android on slot B.
// Standard library only. qbootctl cannot be used on this phone (docs/MYEOS-ANDROID.md, "Switching slots").
//
//   myeos-slot status                 slots, attributes, where each pair's images load from, the UFS boot LUN
//   myeos-slot unbootable a|b         the bootloader will not start that slot (refused for the running slot)
//   myeos-slot bootable a|b           undoes it
//   myeos-slot successful [a|b]       marks a slot's boot successful (default the running one), so its tries stop
//   (these three change only the slot's boot entry, the one the bootloader judges a slot by)
//   myeos-slot set-active a|b         the next start uses that slot (refused for a slot marked unbootable: that
//                                     is one with nothing installed; the installer marks it bootable)
//   myeos-slot switch a|b             set-active to the other slot, then restart: what the switch tile starts
//   myeos-slot state                  writes /run/myeos/slot.state for the tile (every change also does)
//   myeos-slot boot                   at each start: marks the running slot successful, writes the state
//   myeos-slot lun                    reads the UFS boot LUN through the UFS query interface (no write)
//   myeos-slot split-userdata --disk D --userdata U --at LBA --root-uuid UUID [--write]
//                                     the one-time userdata split (below); shows the plan unless --write
//
// Options: --dry-run (show what would change), --force (skip the safety checks), --config FILE
// (default /etc/myeos/slot.conf), and for tests on copies: --images DIR (disks are DIR/sd?.img),
// --block-size N (default 4096), --current a|b (the "running" slot; default from /proc/cmdline).
//
// What the bootloader reads, from what is on this phone (both GPT copies of every LUN):
// - byte 6 of each partition's attributes (bits 48-55): priority (bits 0-1), active (2), tries left (3-5),
//   successful (6), unbootable (7). Its slot choice uses boot_a and boot_b's.
// - the early bootloader finds its images by partition type GUID: one copy of a pair carries the real type,
//   the other Qualcomm's inactive type (77036cd4-03d5-42bb-8ed1-37e5a88baa34).
// - which xbl starts first is the UFS device's bBootLunEn: 1 = xbl_a's LUN, 2 = xbl_b's.
// set-active does what the bootloader's own set_active does: the new slot's boot entry gets priority 3,
// active, 7 tries, success and unbootable cleared; the other's loses active and drops to priority 2; every
// other pair gets the active bit by slot; the real type GUIDs move to the new slot except for the pairs the
// config keeps on slot B; then the boot LUN. Tables are checked before anything is written, written backup
// first, and read back from the device afterwards.
//
// MyeOS Android (slot B) builds the same file for its vendor partition (tools/android/vendor-extra, an
// Android.bp): disks are /dev/block/sd?, the config /vendor/etc/myeos/slot.conf, the running slot comes from
// ro.boot.slot_suffix, the boot LUN goes through the downstream kernel's UFS query ioctl (as Qualcomm's boot
// control HAL does it on this phone), and there is no state file. There `switch a` is started by init when the
// switch tile sets sys.myeos.slot.request to "a NONCE"; it does not restart the phone but answers in
// vendor.myeos.slot.result ("ok NONCE", or "error NONCE: ..."), and the tile restarts it.

use std::collections::BTreeMap;
#[cfg(not(target_os = "android"))]
use std::ffi::CString;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Seek, SeekFrom, Write};
#[cfg(not(target_os = "android"))]
use std::os::raw::c_char;
use std::os::raw::c_int;
use std::os::unix::fs::FileTypeExt;
use std::os::unix::io::AsRawFd;
use std::path::{Path, PathBuf};
use std::process::exit;
use std::sync::OnceLock;

// Output must never end the program. std's println! and eprintln! panic when the write fails, which it
// does when stdout is a pipe whose reader has gone (`| head`, an SSH connection that dropped), and a panic
// here aborts (Cargo.toml): in the middle of `switch` or `set-active` that would leave the slot tables half
// changed. Seen three times with `status` piped into a command that stopped reading (2, 3 and 7 December 2026).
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

const INACTIVE_GUID: [u8; 16] = [
    0xd4, 0x6c, 0x03, 0x77, 0xd5, 0x03, 0xbb, 0x42, 0x8e, 0xd1, 0x37, 0xe5, 0xa8, 0x8b, 0xaa, 0x34,
];
const AB_OFF: usize = 54; // byte 6 of the attribute field (offset 48 in the entry)
const PRIO_MASK: u8 = 0x03;
const ACTIVE: u8 = 0x04;
const TRIES_MASK: u8 = 0x38;
const SUCCESS: u8 = 0x40;
const UNBOOTABLE: u8 = 0x80;
const BOOT_NEW: u8 = 0x03 | ACTIVE | TRIES_MASK; // priority 3, active, 7 tries

extern "C" {
    fn ioctl(fd: c_int, request: c_int, ...) -> c_int;
    #[cfg(not(target_os = "android"))]
    fn mknod(path: *const c_char, mode: u32, dev: u64) -> c_int;
    fn flock(fd: c_int, op: c_int) -> c_int;
}
const BLKFLSBUF: c_int = 0x1261;
#[cfg(not(target_os = "android"))]
const SG_IO: c_int = 0x2285;
const LOCK_EX: c_int = 2;

// Where things are on MyeOS Linux, and on MyeOS Android's vendor partition
#[cfg(not(target_os = "android"))]
const DEV_DIR: &str = "/dev";
#[cfg(not(target_os = "android"))]
const CONFIG: &str = "/etc/myeos/slot.conf";
#[cfg(target_os = "android")]
const DEV_DIR: &str = "/dev/block";
#[cfg(target_os = "android")]
const CONFIG: &str = "/vendor/etc/myeos/slot.conf";

// While switching, a failure is also written to the state file, for the tile to show
static ERROR_TO_STATE: OnceLock<PathBuf> = OnceLock::new();

fn die(msg: impl AsRef<str>) -> ! {
    eprintln!("myeos-slot: {}", msg.as_ref());
    if let Some(p) = ERROR_TO_STATE.get() {
        if let Ok(mut f) = OpenOptions::new().append(true).create(true).open(p) {
            let _ = writeln!(f, "error={}", msg.as_ref().replace('\n', " "));
        }
    }
    #[cfg(target_os = "android")]
    if let Some(n) = android::REPORT.get() {
        android::set_prop(android::RESULT, &format!("error {n}: {}", msg.as_ref()));
    }
    exit(1)
}

// ---------------------------------------------------------------- MyeOS Android only

#[cfg(target_os = "android")]
mod android {
    use std::ffi::{CStr, CString};
    use std::os::raw::{c_char, c_int};
    use std::sync::OnceLock;

    extern "C" {
        fn __system_property_set(name: *const c_char, value: *const c_char) -> c_int;
        fn __system_property_get(name: *const c_char, value: *mut c_char) -> c_int;
        pub fn posix_fadvise(fd: c_int, offset: i64, len: i64, advice: c_int) -> c_int;
    }
    pub const POSIX_FADV_DONTNEED: c_int = 4;
    pub const BLKSSZGET: c_int = 0x1268;
    pub const BLKGETSIZE64: c_int = 0x8008_1272u32 as c_int;
    pub const UFS_IOCTL_QUERY: c_int = 0x5388;
    // The switch tile sets REQUEST to "a NONCE" (a system property: an app may not set vendor ones); init
    // starts this on any value (vendor/etc/init/myeos-slot.rc). The answer, "ok NONCE" or "error NONCE: ...",
    // goes in RESULT, a vendor property the tile may read; the nonce tells it the answer is to this request.
    pub const REQUEST: &str = "sys.myeos.slot.request";
    pub const RESULT: &str = "vendor.myeos.slot.result";
    // the request's nonce, set while a failure must also go to RESULT
    pub static REPORT: OnceLock<String> = OnceLock::new();

    pub fn get_prop(name: &str) -> String {
        let n = CString::new(name).unwrap();
        let mut buf = [0 as c_char; 92]; // PROP_VALUE_MAX
        if unsafe { __system_property_get(n.as_ptr(), buf.as_mut_ptr()) } <= 0 {
            return String::new();
        }
        unsafe { CStr::from_ptr(buf.as_ptr()) }.to_string_lossy().into_owned()
    }

    pub fn set_prop(name: &str, value: &str) {
        let mut v = value.replace(['\n', '\0'], " ");
        while v.len() > 91 {
            v.pop(); // a property value holds at most 91 bytes
        }
        let (n, v) = (CString::new(name).unwrap(), CString::new(v).unwrap());
        if unsafe { __system_property_set(n.as_ptr(), v.as_ptr()) } != 0 {
            eprintln!("myeos-slot: could not set {name}");
        }
    }

    // The downstream kernel's UFS query ioctl (include/uapi/scsi/ufs/ioctl.h): a header, then the data
    #[repr(C)]
    pub struct UfsIoctlQuery {
        pub opcode: u32,
        pub idn: u8,
        pub pad: u8,
        pub buf_size: u16,
        pub buffer: [u8; 32],
    }
    const _: () = assert!(std::mem::size_of::<UfsIoctlQuery>() == 40);
}

// ---------------------------------------------------------------- CRC-32 (IEEE, as GPT uses)

fn crc32(data: &[u8]) -> u32 {
    static TABLE: OnceLock<[u32; 256]> = OnceLock::new();
    let t = TABLE.get_or_init(|| {
        let mut t = [0u32; 256];
        for (i, e) in t.iter_mut().enumerate() {
            let mut c = i as u32;
            for _ in 0..8 {
                c = if c & 1 != 0 { 0xEDB8_8320 ^ (c >> 1) } else { c >> 1 };
            }
            *e = c;
        }
        t
    });
    let mut c = 0xFFFF_FFFFu32;
    for &b in data {
        c = t[((c ^ b as u32) & 0xff) as usize] ^ (c >> 8);
    }
    !c
}

fn u32_at(b: &[u8], o: usize) -> u32 {
    u32::from_le_bytes(b[o..o + 4].try_into().unwrap())
}
fn u64_at(b: &[u8], o: usize) -> u64 {
    u64::from_le_bytes(b[o..o + 8].try_into().unwrap())
}

// ---------------------------------------------------------------- one LUN's GPT, both copies

struct Disk {
    name: String,
    path: PathBuf,
    bs: u64,
    hsz: usize,
    hdr: Vec<u8>,  // primary header block (LBA 1)
    arr: Vec<u8>,  // primary entries
    bhdr: Vec<u8>, // backup header block
    barr: Vec<u8>, // backup entries
    arr_lba: u64,
    bhdr_lba: u64,
    barr_lba: u64,
    esz: usize,
    n: usize,
    dirty: bool,
}

fn read_at(f: &mut File, off: u64, len: usize) -> io::Result<Vec<u8>> {
    f.seek(SeekFrom::Start(off))?;
    let mut v = vec![0u8; len];
    f.read_exact(&mut v)?;
    Ok(v)
}

fn write_at(f: &mut File, off: u64, data: &[u8]) -> io::Result<()> {
    f.seek(SeekFrom::Start(off))?;
    f.write_all(data)
}

fn header_crc(h: &[u8], hsz: usize) -> u32 {
    let mut c = h[..hsz].to_vec();
    c[16..20].fill(0);
    crc32(&c)
}

impl Disk {
    fn load(name: &str, path: &Path, bs: u64, size_blocks: u64) -> Result<Disk, String> {
        let e = |m: String| format!("{name}: {m}");
        let mut f = File::open(path).map_err(|x| e(format!("open: {x}")))?;
        let hdr = read_at(&mut f, bs, bs as usize).map_err(|x| e(format!("read header: {x}")))?;
        if &hdr[0..8] != b"EFI PART" {
            return Err(e("no GPT".into()));
        }
        let hsz = u32_at(&hdr, 12) as usize;
        if !(92..=bs as usize).contains(&hsz) {
            return Err(e(format!("header size {hsz}")));
        }
        if header_crc(&hdr, hsz) != u32_at(&hdr, 16) {
            return Err(e("primary header CRC wrong".into()));
        }
        let (my, alt, arr_lba) = (u64_at(&hdr, 24), u64_at(&hdr, 32), u64_at(&hdr, 72));
        let (n, esz) = (u32_at(&hdr, 80) as usize, u32_at(&hdr, 84) as usize);
        if my != 1 || esz < 128 || esz % 8 != 0 || n == 0 || n * esz > 1 << 20 {
            return Err(e(format!("odd primary header: my {my}, {n} entries of {esz}")));
        }
        if size_blocks != 0 && alt != size_blocks - 1 {
            return Err(e(format!("backup header at {alt}, disk ends at {}", size_blocks - 1)));
        }
        let arr = read_at(&mut f, arr_lba * bs, n * esz).map_err(|x| e(format!("read entries: {x}")))?;
        if crc32(&arr) != u32_at(&hdr, 88) {
            return Err(e("primary entries CRC wrong".into()));
        }
        let bhdr = read_at(&mut f, alt * bs, bs as usize).map_err(|x| e(format!("read backup: {x}")))?;
        if &bhdr[0..8] != b"EFI PART" || u32_at(&bhdr, 12) as usize != hsz {
            return Err(e("backup header missing or a different size".into()));
        }
        if header_crc(&bhdr, hsz) != u32_at(&bhdr, 16) {
            return Err(e("backup header CRC wrong".into()));
        }
        if u64_at(&bhdr, 24) != alt || u64_at(&bhdr, 32) != 1 || u32_at(&bhdr, 80) as usize != n
            || u32_at(&bhdr, 84) as usize != esz
        {
            return Err(e("backup header does not match the primary".into()));
        }
        let barr_lba = u64_at(&bhdr, 72);
        let barr = read_at(&mut f, barr_lba * bs, n * esz).map_err(|x| e(format!("read backup entries: {x}")))?;
        if crc32(&barr) != u32_at(&bhdr, 88) {
            return Err(e("backup entries CRC wrong".into()));
        }
        if arr != barr {
            return Err(e("primary and backup entries differ: not touching this disk".into()));
        }
        Ok(Disk {
            name: name.into(), path: path.into(), bs, hsz, hdr, arr, bhdr, barr, arr_lba, bhdr_lba: alt,
            barr_lba, esz, n, dirty: false,
        })
    }

    fn entry(&self, i: usize) -> &[u8] {
        &self.arr[i * self.esz..(i + 1) * self.esz]
    }

    fn names(&self) -> BTreeMap<String, usize> {
        let mut m = BTreeMap::new();
        for i in 0..self.n {
            let e = self.entry(i);
            if e[0..16].iter().all(|&b| b == 0) {
                continue;
            }
            let u: Vec<u16> = e[56..128].chunks(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
            let name: String = String::from_utf16_lossy(&u).trim_end_matches('\0').to_string();
            m.insert(name, i);
        }
        m
    }

    fn ab(&self, i: usize) -> u8 {
        self.arr[i * self.esz + AB_OFF]
    }

    fn set_ab(&mut self, i: usize, v: u8) {
        let o = i * self.esz + AB_OFF;
        if self.arr[o] != v {
            self.arr[o] = v;
            self.barr[o] = v;
            self.dirty = true;
        }
    }

    fn guid(&self, i: usize) -> [u8; 16] {
        self.entry(i)[0..16].try_into().unwrap()
    }

    fn set_guid(&mut self, i: usize, g: [u8; 16]) {
        let o = i * self.esz;
        if self.arr[o..o + 16] != g {
            self.arr[o..o + 16].copy_from_slice(&g);
            self.barr[o..o + 16].copy_from_slice(&g);
            self.dirty = true;
        }
    }

    fn first_lba(&self, i: usize) -> u64 {
        u64_at(self.entry(i), 32)
    }

    fn last_lba(&self, i: usize) -> u64 {
        u64_at(self.entry(i), 40)
    }

    fn is_used(&self, i: usize) -> bool {
        !self.entry(i)[0..16].iter().all(|&b| b == 0)
    }

    fn name_of(&self, i: usize) -> String {
        let u: Vec<u16> = self.entry(i)[56..128].chunks(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
        String::from_utf16_lossy(&u).trim_end_matches('\0').to_string()
    }

    // Replace a whole entry, in both copies
    fn set_entry(&mut self, i: usize, e: &[u8]) {
        let o = i * self.esz;
        assert_eq!(e.len(), self.esz);
        if self.arr[o..o + self.esz] != *e {
            self.arr[o..o + self.esz].copy_from_slice(e);
            self.barr[o..o + self.esz].copy_from_slice(e);
            self.dirty = true;
        }
    }

    fn last_usable(&self) -> u64 {
        u64_at(&self.hdr, 48)
    }

    // The disk is to end at new_blocks - 1: the backup header moves to the new last block, the backup
    // entries just before it, and the last usable block just before those (as for a disk of that size)
    fn set_disk_size(&mut self, new_blocks: u64) {
        let eb = ((self.n * self.esz) as u64).div_ceil(self.bs);
        let (alt, barr_lba) = (new_blocks - 1, new_blocks - 1 - eb);
        let last_usable = barr_lba - 1;
        self.hdr[32..40].copy_from_slice(&alt.to_le_bytes());
        self.hdr[48..56].copy_from_slice(&last_usable.to_le_bytes());
        self.bhdr[24..32].copy_from_slice(&alt.to_le_bytes());
        self.bhdr[48..56].copy_from_slice(&last_usable.to_le_bytes());
        self.bhdr[72..80].copy_from_slice(&barr_lba.to_le_bytes());
        self.bhdr_lba = alt;
        self.barr_lba = barr_lba;
        self.dirty = true;
    }

    // New CRCs, then backup entries, backup header, primary entries, primary header; then read back
    fn commit(&mut self) -> Result<(), String> {
        if !self.dirty {
            return Ok(());
        }
        let c = crc32(&self.arr);
        for (h, a) in [(&mut self.hdr, &self.arr), (&mut self.bhdr, &self.barr)] {
            assert_eq!(crc32(a), c);
            h[88..92].copy_from_slice(&c.to_le_bytes());
            let hc = header_crc(h, self.hsz);
            h[16..20].copy_from_slice(&hc.to_le_bytes());
        }
        let e = |m: String| format!("{}: {m}", self.name);
        let mut f = OpenOptions::new().read(true).write(true).open(&self.path).map_err(|x| e(format!("open for writing: {x}")))?;
        write_at(&mut f, self.barr_lba * self.bs, &self.barr).map_err(|x| e(format!("write backup entries: {x}")))?;
        write_at(&mut f, self.bhdr_lba * self.bs, &self.bhdr).map_err(|x| e(format!("write backup header: {x}")))?;
        f.sync_all().map_err(|x| e(format!("sync: {x}")))?;
        write_at(&mut f, self.arr_lba * self.bs, &self.arr).map_err(|x| e(format!("write entries: {x}")))?;
        write_at(&mut f, self.bs, &self.hdr).map_err(|x| e(format!("write header: {x}")))?;
        f.sync_all().map_err(|x| e(format!("sync: {x}")))?;
        let is_blk = fs::metadata(&self.path).map(|m| m.file_type().is_block_device()).unwrap_or(false);
        if is_blk {
            // drop the cached copy so the check below reads the device
            unsafe { ioctl(f.as_raw_fd(), BLKFLSBUF, 0usize) };
            // on Android BLKFLSBUF needs CAP_SYS_ADMIN, which the vendor service does not have; dropping the
            // (clean, just synced) pages through fadvise needs nothing
            #[cfg(target_os = "android")]
            unsafe { android::posix_fadvise(f.as_raw_fd(), 0, 0, android::POSIX_FADV_DONTNEED) };
        }
        drop(f);
        let size = if is_blk { 0 } else { self.bhdr_lba + 1 };
        let again = Disk::load(&self.name, &self.path, self.bs, size)?;
        if again.arr != self.arr || again.hdr != self.hdr || again.bhdr != self.bhdr {
            return Err(e("read back differs from what was written".into()));
        }
        self.dirty = false;
        Ok(())
    }
}

// ---------------------------------------------------------------- the phone's disks and A/B pairs

struct Pair {
    disk: usize,
    base: String,
    a: usize,
    b: usize,
}

struct Ctx {
    disks: Vec<Disk>,
    pairs: Vec<Pair>,
    images: bool,
    current: char,
    dry_run: bool,
    force: bool,
    stay_on_b: Vec<String>,
    state_path: PathBuf,
}

fn slot_idx(p: &Pair, s: char) -> usize {
    if s == 'a' { p.a } else { p.b }
}

fn other(s: char) -> char {
    if s == 'a' { 'b' } else { 'a' }
}

fn load_disks(images: Option<&Path>, bs_opt: u64) -> Vec<Disk> {
    let mut v = Vec::new();
    match images {
        Some(dir) => {
            let mut names: Vec<_> = fs::read_dir(dir).unwrap_or_else(|e| die(format!("{}: {e}", dir.display())))
                .filter_map(|e| e.ok())
                .map(|e| e.file_name().to_string_lossy().to_string())
                .filter(|n| n.starts_with("sd") && n.ends_with(".img"))
                .collect();
            names.sort();
            for n in names {
                let p = dir.join(&n);
                let blocks = fs::metadata(&p).map(|m| m.len()).unwrap_or(0) / bs_opt;
                match Disk::load(n.trim_end_matches(".img"), &p, bs_opt, blocks) {
                    Ok(d) => v.push(d),
                    Err(e) => die(e),
                }
            }
        }
        #[cfg(not(target_os = "android"))]
        None => {
            let mut names: Vec<_> = fs::read_dir("/sys/block").unwrap_or_else(|e| die(format!("/sys/block: {e}")))
                .filter_map(|e| e.ok())
                .map(|e| e.file_name().to_string_lossy().to_string())
                .filter(|n| n.len() == 3 && n.starts_with("sd"))
                .collect();
            names.sort();
            for n in names {
                let rd = |f: &str| fs::read_to_string(format!("/sys/block/{n}/{f}")).ok()
                    .and_then(|s| s.trim().parse::<u64>().ok());
                let (Some(bs), Some(sectors)) = (rd("queue/logical_block_size"), rd("size")) else { continue };
                match Disk::load(&n, Path::new(&format!("{DEV_DIR}/{n}")), bs, sectors * 512 / bs) {
                    Ok(d) => v.push(d),
                    Err(e) if e.ends_with("no GPT") => continue,
                    Err(e) => die(e),
                }
            }
        }
        // Android: the whole disks in /dev/block, sized by ioctl (the vendor service does not read sysfs)
        #[cfg(target_os = "android")]
        None => {
            let mut names: Vec<_> = fs::read_dir(DEV_DIR).unwrap_or_else(|e| die(format!("{DEV_DIR}: {e}")))
                .filter_map(|e| e.ok())
                .map(|e| e.file_name().to_string_lossy().to_string())
                .filter(|n| n.len() == 3 && n.starts_with("sd"))
                .collect();
            names.sort();
            for n in names {
                let p = PathBuf::from(format!("{DEV_DIR}/{n}"));
                let f = File::open(&p).unwrap_or_else(|e| die(format!("{}: {e}", p.display())));
                let (mut ssz, mut bytes): (c_int, u64) = (0, 0);
                if unsafe { ioctl(f.as_raw_fd(), android::BLKSSZGET, &mut ssz as *mut c_int) } != 0
                    || unsafe { ioctl(f.as_raw_fd(), android::BLKGETSIZE64, &mut bytes as *mut u64) } != 0
                    || ssz <= 0
                {
                    die(format!("{}: size: {}", p.display(), io::Error::last_os_error()));
                }
                drop(f);
                let bs = ssz as u64;
                match Disk::load(&n, &p, bs, bytes / bs) {
                    Ok(d) => v.push(d),
                    Err(e) if e.ends_with("no GPT") => continue,
                    Err(e) => die(e),
                }
            }
        }
    }
    if v.is_empty() {
        die("no GPT disks found");
    }
    v
}

fn find_pairs(disks: &[Disk]) -> Vec<Pair> {
    let mut pairs = Vec::new();
    for (di, d) in disks.iter().enumerate() {
        let names = d.names();
        for (n, &a) in &names {
            if let Some(base) = n.strip_suffix("_a") {
                if let Some(&b) = names.get(&format!("{base}_b")) {
                    pairs.push(Pair { disk: di, base: base.into(), a, b });
                }
            }
        }
    }
    if !pairs.iter().any(|p| p.base == "boot") {
        die("no boot_a/boot_b pair: not an A/B device");
    }
    pairs
}

#[cfg(target_os = "android")]
fn running_slot() -> Option<char> {
    match android::get_prop("ro.boot.slot_suffix").as_str() {
        "_a" => Some('a'),
        "_b" => Some('b'),
        _ => None,
    }
}

#[cfg(not(target_os = "android"))]
fn running_slot() -> Option<char> {
    let cmd = fs::read_to_string("/proc/cmdline").ok()?;
    for w in cmd.split_whitespace() {
        if let Some(v) = w.strip_prefix("androidboot.slot_suffix=_") {
            return v.chars().next();
        }
        if let Some(v) = w.strip_prefix("androidboot.slot=") {
            return v.chars().next();
        }
    }
    None
}

fn read_config(path: &Path) -> Vec<String> {
    let Ok(text) = fs::read_to_string(path) else { return Vec::new() };
    for line in text.lines() {
        let line = line.split('#').next().unwrap_or("").trim();
        if let Some((k, v)) = line.split_once('=') {
            if k.trim() == "stay_on_b" {
                return v.split_whitespace().map(String::from).collect();
            }
        }
    }
    Vec::new()
}

fn describe(v: u8) -> String {
    let mut s = format!("0x{v:02x} priority {}, {} tries", v & PRIO_MASK, (v & TRIES_MASK) >> 3);
    for (bit, name) in [(ACTIVE, "active"), (SUCCESS, "successful"), (UNBOOTABLE, "UNBOOTABLE")] {
        if v & bit != 0 {
            s += ", ";
            s += name;
        }
    }
    s
}

impl Ctx {
    fn boot(&self) -> &Pair {
        self.pairs.iter().find(|p| p.base == "boot").unwrap()
    }

    fn boot_ab(&self, s: char) -> u8 {
        let p = self.boot();
        self.disks[p.disk].ab(slot_idx(p, s))
    }

    fn active_slot(&self) -> Option<char> {
        match (self.boot_ab('a') & ACTIVE != 0, self.boot_ab('b') & ACTIVE != 0) {
            (true, false) => Some('a'),
            (false, true) => Some('b'),
            _ => None,
        }
    }

    // Where the early bootloader loads a pair from: the copy with the real type GUID
    fn real_side(&self, p: &Pair) -> Option<char> {
        let d = &self.disks[p.disk];
        match (d.guid(p.a) == INACTIVE_GUID, d.guid(p.b) == INACTIVE_GUID) {
            (false, true) => Some('a'),
            (true, false) => Some('b'),
            _ => None,
        }
    }

    // Applies f to the AB byte of every pair's copy in slot s, printing each change
    fn update_slot(&mut self, s: char, f: impl Fn(&str, u8) -> u8) -> usize {
        let mut changes = 0;
        for pi in 0..self.pairs.len() {
            let (di, i, base) = (self.pairs[pi].disk, slot_idx(&self.pairs[pi], s), self.pairs[pi].base.clone());
            let old = self.disks[di].ab(i);
            let new = f(&base, old);
            if new != old {
                println!("  {}_{s} ({}): {} -> {}", base, self.disks[di].name, describe(old), describe(new));
                self.disks[di].set_ab(i, new);
                changes += 1;
            }
        }
        changes
    }

    fn commit(&mut self) {
        if self.dry_run {
            println!("dry run: nothing written");
            return;
        }
        for d in &mut self.disks {
            let was = d.dirty;
            if let Err(e) = d.commit() {
                die(format!("{e}. The other disks are as they were; each disk's two copies are written in turn, so its tables stay valid"));
            }
            if was {
                println!("written and read back: {}", d.name);
            }
        }
    }

    fn content_magic(&self, p: &Pair, s: char, len: usize) -> Vec<u8> {
        let d = &self.disks[p.disk];
        let i = slot_idx(p, s);
        File::open(&d.path).ok()
            .and_then(|mut f| read_at(&mut f, d.first_lba(i) * d.bs, len).ok())
            .unwrap_or_default()
    }
}

// ---------------------------------------------------------------- UFS boot LUN (bBootLunEn)

#[cfg(not(target_os = "android"))]
#[repr(C)]
#[derive(Default)]
struct UpiuReq {
    dword_0: u32,
    dword_1: u32,
    dword_2: u32,
    opcode: u8,
    idn: u8,
    index: u8,
    selector: u8,
    reserved_osf: u16,
    length: u16,
    value: u32,
    reserved: [u32; 2],
}

#[cfg(not(target_os = "android"))]
#[repr(C)]
#[derive(Default)]
struct BsgRequest {
    msgcode: u32,
    upiu: UpiuReq,
}

#[cfg(not(target_os = "android"))]
#[repr(C)]
#[derive(Default)]
struct BsgReply {
    result: c_int,
    reply_payload_rcv_len: u32,
    upiu: UpiuReq,
}

#[cfg(not(target_os = "android"))]
#[repr(C)]
#[derive(Default)]
struct SgIoV4 {
    guard: i32,
    protocol: u32,
    subprotocol: u32,
    request_len: u32,
    request: u64,
    request_tag: u64,
    request_attr: u32,
    request_priority: u32,
    request_extra: u32,
    max_response_len: u32,
    response: u64,
    dout_iovec_count: u32,
    dout_xfer_len: u32,
    din_iovec_count: u32,
    din_xfer_len: u32,
    dout_xferp: u64,
    din_xferp: u64,
    timeout: u32,
    flags: u32,
    usr_ptr: u64,
    spare_in: u32,
    driver_status: u32,
    transport_status: u32,
    device_status: u32,
    retry_delay: u32,
    info: u32,
    duration: u32,
    response_len: u32,
    din_resid: i32,
    dout_resid: i32,
    generated_tag: u64,
    spare_out: u32,
    padding: u32,
}

#[cfg(not(target_os = "android"))]
const _: () = assert!(std::mem::size_of::<BsgRequest>() == 36);
#[cfg(not(target_os = "android"))]
const _: () = assert!(std::mem::size_of::<BsgReply>() == 40);
#[cfg(not(target_os = "android"))]
const _: () = assert!(std::mem::size_of::<SgIoV4>() == 160);

// The UFS query device. /dev/bsg/ufs-bsg0 is missing on this phone although the kernel has it, so a private
// node is made from sysfs's device number when needed.
#[cfg(not(target_os = "android"))]
fn open_ufs_bsg() -> Result<File, String> {
    let dev = Path::new("/dev/bsg/ufs-bsg0");
    if dev.exists() {
        return OpenOptions::new().read(true).write(true).open(dev).map_err(|e| format!("{}: {e}", dev.display()));
    }
    let num = fs::read_to_string("/sys/class/bsg/ufs-bsg0/dev").map_err(|e| format!("no UFS query device: {e}"))?;
    let (ma, mi) = num.trim().split_once(':').ok_or("odd device number")?;
    let (ma, mi): (u64, u64) = (ma.parse().map_err(|_| "odd major")?, mi.parse().map_err(|_| "odd minor")?);
    let devnum = ((ma & 0xffff_f000) << 32) | ((ma & 0xfff) << 8) | ((mi & 0xffff_ff00) << 12) | (mi & 0xff);
    let dir = Path::new("/run/myeos-slot");
    fs::create_dir_all(dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    let node = dir.join("ufs-bsg0");
    let _ = fs::remove_file(&node);
    let c = CString::new(node.to_string_lossy().as_bytes()).unwrap();
    if unsafe { mknod(c.as_ptr(), 0o020000 | 0o600, devnum) } != 0 {
        return Err(format!("mknod {}: {}", node.display(), io::Error::last_os_error()));
    }
    let f = OpenOptions::new().read(true).write(true).open(&node).map_err(|e| format!("{}: {e}", node.display()));
    let _ = fs::remove_file(&node);
    f
}

// Query request: read (func 0x01, opcode 3) or write (func 0x81, opcode 4) attribute 0, bBootLunEn
#[cfg(not(target_os = "android"))]
fn boot_lun_query(write: Option<u32>) -> Result<u32, String> {
    let f = open_ufs_bsg()?;
    let (func, opcode) = if write.is_some() { (0x81u32, 4u8) } else { (0x01u32, 3u8) };
    let mut req = BsgRequest { msgcode: 0x16, ..Default::default() };
    req.upiu.dword_0 = (0x16u32 << 24).to_be();
    req.upiu.dword_1 = (func << 16).to_be();
    req.upiu.opcode = opcode;
    req.upiu.value = write.unwrap_or(0).to_be();
    let mut rsp = BsgReply::default();
    let mut sg = SgIoV4 {
        guard: b'Q' as i32,
        protocol: 0,    // BSG_PROTOCOL_SCSI
        subprotocol: 2, // BSG_SUB_PROTOCOL_SCSI_TRANSPORT
        request_len: std::mem::size_of::<BsgRequest>() as u32,
        request: &req as *const _ as u64,
        max_response_len: std::mem::size_of::<BsgReply>() as u32,
        response: &mut rsp as *mut _ as u64,
        ..Default::default()
    };
    let r = unsafe { ioctl(f.as_raw_fd(), SG_IO, &mut sg as *mut SgIoV4) };
    if r != 0 {
        return Err(format!("UFS query ioctl: {}", io::Error::last_os_error()));
    }
    if sg.info != 0 || rsp.result != 0 {
        return Err(format!("UFS query failed: info {}, result {}, device {}, transport {}, driver {}",
            sg.info, rsp.result, sg.device_status, sg.transport_status, sg.driver_status));
    }
    Ok(u32::from_be(rsp.upiu.value))
}

#[cfg(not(target_os = "android"))]
fn sysfs_boot_lun() -> Option<u32> {
    for p in fs::read_dir("/sys/bus/platform/devices").ok()?.filter_map(|e| e.ok()) {
        let f = p.path().join("attributes/boot_lun_enabled");
        if let Ok(s) = fs::read_to_string(&f) {
            return u32::from_str_radix(s.trim().trim_start_matches("0x"), 16).ok();
        }
    }
    None
}

// Android: the downstream kernel has no UFS BSG node. Qualcomm's boot control HAL sets the LUN on this phone
// with its UFS query ioctl (UFS_IOCTL_QUERY on a SCSI device of the UFS host; the attribute is the device's,
// whichever LUN is used); a whole disk passes it on to the host (sd_ioctl, then scsi_ioctl). Read: opcode 3,
// the value comes back after the header; write: opcode 4, the value after the header (1 or 2 only).
#[cfg(target_os = "android")]
fn boot_lun_query(write: Option<u32>) -> Result<u32, String> {
    let dev = PathBuf::from(format!("{DEV_DIR}/sda"));
    let f = OpenOptions::new().read(true).write(true).open(&dev).map_err(|e| format!("{}: {e}", dev.display()))?;
    let mut q = android::UfsIoctlQuery {
        opcode: if write.is_some() { 4 } else { 3 },
        idn: 0, // bBootLunEn
        pad: 0,
        buf_size: 32,
        buffer: [0; 32],
    };
    if let Some(v) = write {
        q.buffer[0..4].copy_from_slice(&v.to_le_bytes());
    }
    if unsafe { ioctl(f.as_raw_fd(), android::UFS_IOCTL_QUERY, &mut q as *mut android::UfsIoctlQuery) } != 0 {
        return Err(format!("UFS query ioctl: {}", io::Error::last_os_error()));
    }
    match write {
        Some(v) => Ok(v),
        None if q.buf_size == 4 => Ok(u32::from_le_bytes(q.buffer[0..4].try_into().unwrap())),
        None => Err(format!("UFS query returned {} bytes", q.buf_size)),
    }
}

// status and the state show the LUN; on Android it is read with the query (sysfs is not read there)
#[cfg(target_os = "android")]
fn sysfs_boot_lun() -> Option<u32> {
    boot_lun_query(None).ok()
}

// ---------------------------------------------------------------- commands

fn status(c: &Ctx) {
    println!("running slot: {}{}", c.current, if c.images { " (given)" } else { "" });
    println!("active slot (boot entries): {}", c.active_slot().map(String::from).unwrap_or("unclear".into()));
    for s in ['a', 'b'] {
        println!("boot_{s}: {}", describe(c.boot_ab(s)));
    }
    if !c.images {
        match sysfs_boot_lun() {
            Some(l) => println!("UFS boot LUN: {l} ({})", match l { 1 => "xbl_a", 2 => "xbl_b", _ => "?" }),
            None => println!("UFS boot LUN: not readable from sysfs"),
        }
    }
    let mut on_a = Vec::new();
    let mut on_b = Vec::new();
    let mut unclear = Vec::new();
    for p in &c.pairs {
        match c.real_side(p) {
            Some('a') => on_a.push(p.base.as_str()),
            Some(_) => on_b.push(p.base.as_str()),
            None => unclear.push(p.base.as_str()),
        }
    }
    println!("{} A/B pairs on {} disks", c.pairs.len(), c.disks.len());
    println!("  loaded from slot A: {}", on_a.join(" "));
    println!("  loaded from slot B: {}", on_b.join(" "));
    if !unclear.is_empty() {
        println!("  no inactive type on either copy (not swapped): {}", unclear.join(" "));
    }
    for s in ['a', 'b'] {
        let unb: Vec<&str> = c.pairs.iter()
            .filter(|p| c.disks[p.disk].ab(slot_idx(p, s)) & UNBOOTABLE != 0)
            .map(|p| p.base.as_str()).collect();
        if !unb.is_empty() {
            println!("  slot {s} entries marked unbootable: {}", unb.join(" "));
        }
    }
}

// /run/myeos/slot.state, for the switch tile (which cannot read the disks): one key=value a line
//   running, active, slot_a, slot_b (bootable|unbootable, successful, active), lun, other,
//   can_switch (yes|no), reason (why not); a failed switch adds error
fn write_state(c: &Ctx) {
    // MyeOS Android's tile does not read a state file (it is told the result through a property)
    if cfg!(target_os = "android") && !c.images {
        return;
    }
    let flags = |s: char| {
        let v = c.boot_ab(s);
        let mut f = vec![if v & UNBOOTABLE != 0 { "unbootable" } else { "bootable" }];
        if v & SUCCESS != 0 { f.push("successful") }
        if v & ACTIVE != 0 { f.push("active") }
        f.join(" ")
    };
    let o = other(c.current);
    let check = switch_check(c, o);
    let lun = if c.images { "unknown".to_string() } else { sysfs_boot_lun().map(|l| l.to_string()).unwrap_or("unknown".into()) };
    let text = format!(
        "running={}\nactive={}\nslot_a={}\nslot_b={}\nlun={lun}\nother={o}\ncan_switch={}\nreason={}\n",
        c.current,
        c.active_slot().map(String::from).unwrap_or("unclear".into()),
        flags('a'), flags('b'),
        if check.is_ok() { "yes" } else { "no" },
        check.err().unwrap_or_default(),
    );
    let dir = c.state_path.parent().unwrap_or(Path::new("/"));
    let tmp = dir.join(".slot.state.new");
    let res = fs::create_dir_all(dir)
        .and_then(|_| fs::write(&tmp, &text))
        .and_then(|_| fs::rename(&tmp, &c.state_path));
    if let Err(e) = res {
        eprintln!("myeos-slot: could not write {}: {e}", c.state_path.display());
    }
}

// What the switch tile starts (through myeos-switch-slot@.service): the other slot, then a restart
fn switch(c: &mut Ctx, t: char) {
    // (Android reports a failure through vendor.myeos.slot.result instead)
    if !cfg!(target_os = "android") || c.images {
        let _ = ERROR_TO_STATE.set(c.state_path.clone());
    }
    write_state(c);
    if t == c.current {
        die(format!("slot {t} is the one running"));
    }
    if let Err(e) = switch_check(c, t) {
        die(e);
    }
    set_active(c, t);
    write_state(c);
    if c.images || c.dry_run {
        println!("would restart now");
        return;
    }
    // MyeOS Android: the tile restarts the phone once it reads "ok" (a vendor service cannot ask for a
    // restart, and the system side then shuts down cleanly)
    #[cfg(target_os = "android")]
    {
        println!("slot {t} is active; the tile restarts the phone");
        android::set_prop(android::RESULT, &format!("ok {}", android::REPORT.get().map(String::as_str).unwrap_or("")));
        return;
    }
    #[cfg(not(target_os = "android"))]
    {
        println!("restarting");
        match std::process::Command::new("systemctl").arg("reboot").status() {
            Ok(s) if s.success() => {}
            Ok(s) => die(format!("systemctl reboot: {s}; slot {t} is active and starts at the next restart")),
            Err(e) => die(format!("systemctl reboot: {e}; slot {t} is active and starts at the next restart")),
        }
    }
}

fn mark_unbootable(c: &mut Ctx, s: char, on: bool) {
    if on && !c.force {
        if s == c.current {
            die(format!("slot {s} is the running slot; refusing to mark it unbootable"));
        }
        if c.active_slot() == Some(s) {
            die(format!("slot {s} is the active slot; make the other slot active first"));
        }
        if c.boot_ab(other(s)) & UNBOOTABLE != 0 {
            die("the other slot is unbootable too; that would leave nothing to start");
        }
    }
    // Only the boot entry: it is the one the bootloader judges a slot by, and other entries keep whatever
    // bits they had (some had bit 7 set already), so unbootable and bootable undo each other exactly
    println!("{} slot {s}:", if on { "marking unbootable" } else { "marking bootable" });
    let n = c.update_slot(s, |base, v| match (base, on) {
        ("boot", true) => v | UNBOOTABLE,
        ("boot", false) => v & !UNBOOTABLE,
        _ => v,
    });
    if n == 0 {
        println!("  nothing to change");
    }
    c.commit();
}

fn mark_successful(c: &mut Ctx, s: char) {
    if c.boot_ab(s) & SUCCESS != 0 && c.boot_ab(s) & UNBOOTABLE == 0 {
        println!("slot {s} is already marked successful");
        return;
    }
    println!("marking slot {s} successful:");
    c.update_slot(s, |base, v| if base == "boot" { (v | SUCCESS) & !UNBOOTABLE } else { v });
    c.commit();
}

// Whether slot t may be made active. A slot marked unbootable is one with nothing installed on it (slot B until
// MyeOS Android is flashed, and the installer then marks it bootable), so it is refused even when its boot
// partition holds an old boot image: slot B still has YAAP's, which would start with MyeOS's data in userdata.
fn switch_check(c: &Ctx, t: char) -> Result<(), String> {
    if c.boot_ab(t) & UNBOOTABLE != 0 {
        return Err(format!("slot {} has nothing installed (it is marked unbootable)", t.to_ascii_uppercase()));
    }
    let bp = c.pairs.iter().find(|p| p.base == "boot").unwrap();
    let magic = c.content_magic(bp, t, 8);
    if magic != b"ANDROID!" {
        return Err(format!("boot_{t} holds no boot image (it starts {:02x?})", magic));
    }
    if let Some(vp) = c.pairs.iter().find(|p| p.base == "vbmeta") {
        let m = c.content_magic(vp, t, 4);
        if m != b"AVB0" {
            return Err(format!("vbmeta_{t} holds no vbmeta (it starts {:02x?})", m));
        }
    }
    Ok(())
}

fn set_active(c: &mut Ctx, t: char) {
    let o = other(t);
    if !c.force {
        if let Err(e) = switch_check(c, t) {
            die(format!("{e}; refusing"));
        }
    }
    // the boot LUN is set last, after the partition tables: make sure it can be reached at all before changing
    // anything (from Android on 3 December 2026 SELinux allowed the tables and refused the UFS query)
    if !c.images && !c.dry_run {
        if let Err(e) = boot_lun_query(None) {
            die(format!("{e}: nothing changed"));
        }
    }
    println!("making slot {t} active:");
    // attributes, as the bootloader's own set_active does: the boot entries in full, elsewhere the active bit
    c.update_slot(t, |base, v| if base == "boot" { BOOT_NEW } else { v | ACTIVE });
    c.update_slot(o, |base, v| {
        if base == "boot" {
            let pr = (v & PRIO_MASK).min(2);
            (v & !ACTIVE & !PRIO_MASK) | pr
        } else {
            v & !ACTIVE
        }
    });
    // type GUIDs: the real one goes to the new slot, except for the pairs kept on slot B
    for pi in 0..c.pairs.len() {
        let side = c.real_side(&c.pairs[pi]);
        let p = &c.pairs[pi];
        let keep_b = c.stay_on_b.iter().any(|k| *k == p.base);
        let want = if keep_b { 'b' } else { t };
        match side {
            Some(s) if s != want => {
                let (di, ti, oi) = (p.disk, slot_idx(p, want), slot_idx(p, other(want)));
                let real = c.disks[di].guid(oi);
                println!("  {} type: slot {} copy gets the real type", p.base, want);
                c.disks[di].set_guid(ti, real);
                c.disks[di].set_guid(oi, INACTIVE_GUID);
            }
            None => println!("  {}: neither copy has the inactive type; left as it is", p.base),
            _ => {}
        }
    }
    c.commit();
    // which xbl starts first
    let lun = if t == 'a' { 1 } else { 2 };
    if c.images || c.dry_run {
        println!("UFS boot LUN would be set to {lun}");
        return;
    }
    match boot_lun_query(Some(lun)).and_then(|_| boot_lun_query(None)) {
        Ok(v) if v == lun => println!("UFS boot LUN set to {lun}, read back {v}"),
        Ok(v) => die(format!("UFS boot LUN read back {v}, wanted {lun}: the partition tables are already switched")),
        Err(e) => die(format!("{e}: the partition tables are already switched, the boot LUN is not")),
    }
}

// ---------------------------------------------------------------- the userdata split (once)
//
// userdata (the last partition of sda) holds the MyeOS disk: a GPT of its own with boot (p1) and root (p2),
// which the initramfs finds by UUID in any partition. The split ends that disk at --at: the userdata entry
// becomes "myeos" (same start, same unique GUID, Linux data type) ending at --at - 1, and a new "userdata"
// for MyeOS Android runs from --at to the old end. Run from the initramfs rescue shell, with nothing using
// the partition and after the root filesystem has been shrunk (e2fsck -f, resize2fs): it refuses unless
// the filesystem already fits the new root partition. Order: the MyeOS disk's own GPT first (backup at the
// new end, then the primary), then sda's (backup, then primary), each read back. Without --write it only
// checks and shows the plan.

const LINUX_DATA_GUID: [u8; 16] = [
    0xaf, 0x3d, 0xc6, 0x0f, 0x83, 0x84, 0x72, 0x47, 0x8e, 0x79, 0x3d, 0x69, 0xd8, 0x47, 0x7d, 0xe4,
];

fn guid_str(g: &[u8]) -> String {
    format!(
        "{:08x}-{:04x}-{:04x}-{:02x}{:02x}-{}",
        u32_at(g, 0), u16::from_le_bytes([g[4], g[5]]), u16::from_le_bytes([g[6], g[7]]), g[8], g[9],
        g[10..16].iter().map(|b| format!("{b:02x}")).collect::<String>()
    )
}

fn random_guid() -> [u8; 16] {
    let mut g = [0u8; 16];
    File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut g)).unwrap_or_else(|e| die(format!("/dev/urandom: {e}")));
    g[7] = (g[7] & 0x0f) | 0x40; // version 4 (the third field is stored little-endian)
    g[8] = (g[8] & 0x3f) | 0x80;
    g
}

fn set_name(e: &mut [u8], name: &str) {
    e[56..128].fill(0);
    for (k, u) in name.encode_utf16().take(36).enumerate() {
        e[56 + 2 * k..58 + 2 * k].copy_from_slice(&u.to_le_bytes());
    }
}

fn dev_size(p: &Path) -> u64 {
    File::open(p).and_then(|mut f| f.seek(SeekFrom::End(0))).unwrap_or_else(|e| die(format!("{}: {e}", p.display())))
}

fn is_block(p: &Path) -> bool {
    fs::metadata(p).map(|m| m.file_type().is_block_device()).unwrap_or(false)
}

// For a partition device: (parent disk name, start and size in 512-byte units, holders)
fn sysfs_part(p: &Path) -> Option<(String, u64, u64, usize)> {
    let name = fs::canonicalize(p).ok()?.file_name()?.to_string_lossy().to_string();
    let dir = fs::canonicalize(format!("/sys/class/block/{name}")).ok()?;
    let parent = dir.parent()?.file_name()?.to_string_lossy().to_string();
    let rd = |f: &str| fs::read_to_string(dir.join(f)).ok()?.trim().parse::<u64>().ok();
    let holders = fs::read_dir(dir.join("holders")).map(|d| d.count()).unwrap_or(0);
    Some((parent, rd("start")?, rd("size")?, holders))
}

fn split_userdata(disk: &Path, ud: &Path, at: u64, root_uuid: &str, bs: u64, write: bool) {
    // sda and its userdata entry
    let disk_blocks = dev_size(disk) / bs;
    let mut d = Disk::load(&disk.to_string_lossy(), disk, bs, disk_blocks).unwrap_or_else(|e| die(e));
    let used: Vec<usize> = (0..d.n).filter(|&i| d.is_used(i)).collect();
    if used.iter().any(|&i| d.name_of(i) == "myeos") {
        die("there is already a partition named myeos: userdata has been split");
    }
    let uds: Vec<usize> = used.iter().copied().filter(|&i| d.name_of(i) == "userdata").collect();
    let [i] = uds[..] else { die(format!("{} partitions named userdata", uds.len())) };
    let (first, last) = (d.first_lba(i), d.last_lba(i));
    if last != d.last_usable() {
        die(format!("userdata ends at {last}, not at the disk's last usable block {}", d.last_usable()));
    }
    if let Some(&o) = used.iter().find(|&&k| k != i && d.last_lba(k) >= first && d.first_lba(k) <= last) {
        die(format!("{} overlaps userdata", d.name_of(o)));
    }
    if at % 256 != 0 || at <= first || at >= last {
        die(format!("--at {at}: must be inside userdata ({first}..{last}) and on a 1 MiB boundary"));
    }
    let Some(j) = (0..d.n).find(|&k| !d.is_used(k)) else { die("no free entry in the partition table") };
    let ud_blocks = last - first + 1;

    // the userdata device: the same blocks as the entry, and nothing using it
    if dev_size(ud) != ud_blocks * bs {
        die(format!("{}: {} bytes, the userdata entry has {}", ud.display(), dev_size(ud), ud_blocks * bs));
    }
    if is_block(ud) {
        let disk_name = fs::canonicalize(disk).ok().and_then(|p| p.file_name().map(|n| n.to_string_lossy().to_string()));
        match sysfs_part(ud) {
            Some((parent, start, size, holders)) => {
                if Some(parent.clone()) != disk_name || start * 512 != first * bs || size * 512 != ud_blocks * bs {
                    die(format!("{} is not the userdata entry of {}", ud.display(), disk.display()));
                }
                if holders != 0 {
                    die(format!("{} is in use (a loop device or mapper holds it): detach it first", ud.display()));
                }
            }
            None => die(format!("{}: no sysfs entry", ud.display())),
        }
    }

    // the MyeOS disk inside it: two partitions, root (the later one) running to the end
    let mut m = Disk::load("MyeOS disk", ud, bs, ud_blocks).unwrap_or_else(|e| die(e));
    let mut mparts: Vec<usize> = (0..m.n).filter(|&k| m.is_used(k)).collect();
    mparts.sort_by_key(|&k| m.first_lba(k));
    let [p1, p2] = mparts[..] else { die(format!("the MyeOS disk has {} partitions, not 2", mparts.len())) };
    if m.last_lba(p2) != m.last_usable() || m.last_lba(p1) >= m.first_lba(p2) {
        die("the MyeOS disk's root partition does not run to its end");
    }
    let new_blocks = at - first;
    let eb = ((m.n * m.esz) as u64).div_ceil(bs);
    let new_last = new_blocks - 1 - eb - 1;
    if new_last <= m.first_lba(p2) {
        die("--at leaves no room for the root partition");
    }
    let root_bytes = (new_last - m.first_lba(p2) + 1) * bs;

    // the root filesystem must already fit
    let sb = File::open(ud).and_then(|mut f| read_at(&mut f, m.first_lba(p2) * bs + 1024, 1024))
        .unwrap_or_else(|e| die(format!("read the root superblock: {e}")));
    if u16::from_le_bytes([sb[0x38], sb[0x39]]) != 0xEF53 {
        die("no ext4 filesystem at the start of the root partition");
    }
    let fs_bs = 1024u64 << u32_at(&sb, 0x18);
    let incompat = u32_at(&sb, 0x60);
    let mut fs_blocks = u32_at(&sb, 0x04) as u64;
    if incompat & 0x80 != 0 {
        fs_blocks |= (u32_at(&sb, 0x150) as u64) << 32;
    }
    let uuid = sb[0x68..0x78].iter().map(|b| format!("{b:02x}")).collect::<String>();
    let uuid = format!("{}-{}-{}-{}-{}", &uuid[0..8], &uuid[8..12], &uuid[12..16], &uuid[16..20], &uuid[20..32]);
    let state = u16::from_le_bytes([sb[0x3A], sb[0x3B]]);
    if uuid != root_uuid.to_ascii_lowercase() {
        die(format!("the root filesystem is {uuid}, not {root_uuid}"));
    }
    if incompat & 0x4 != 0 || state & 1 == 0 || state & 2 != 0 {
        die("the root filesystem is not clean (journal to replay or errors): run e2fsck -f first");
    }
    let fs_bytes = fs_blocks * fs_bs;

    let gb = |b: u64| format!("{:.1} GB", b as f64 / 1e9);
    println!("{}: userdata is entry {} ({first}..{last}, {})", disk.display(), i + 1, gb(ud_blocks * bs));
    println!("  becomes  myeos     entry {:>2}: {first}..{} ({}), Linux data type, same unique GUID",
        i + 1, at - 1, gb(new_blocks * bs));
    println!("  new      userdata  entry {:>2}: {at}..{last} ({}), userdata type, new unique GUID",
        j + 1, gb((last - at + 1) * bs));
    println!("MyeOS disk: ends at block {} instead of {}; root (partition {}) {}..{} ({}, was {})",
        new_blocks - 1, ud_blocks - 1, p2 + 1, m.first_lba(p2), new_last, gb(root_bytes),
        gb((m.last_lba(p2) - m.first_lba(p2) + 1) * bs));
    println!("root filesystem {uuid}: {} ({} blocks of {fs_bs}), clean", gb(fs_bytes), fs_blocks);
    if fs_bytes > root_bytes {
        die(format!("the root filesystem ({} bytes) is larger than the new root partition ({root_bytes} bytes): \
            shrink it first (resize2fs to at most {} blocks of {fs_bs})", fs_bytes, root_bytes / fs_bs));
    }
    if !write {
        println!("checks passed; nothing written (add --write)");
        return;
    }

    // 1. the MyeOS disk's GPT, and its protective MBR's size
    let mut e = m.entry(p2).to_vec();
    e[40..48].copy_from_slice(&new_last.to_le_bytes());
    m.set_entry(p2, &e);
    m.set_disk_size(new_blocks);
    m.commit().unwrap_or_else(|x| die(format!("MyeOS disk GPT: {x}")));
    Disk::load("MyeOS disk (new size)", ud, bs, new_blocks).unwrap_or_else(|x| die(x));
    println!("MyeOS disk GPT written and read back");
    let mut f = OpenOptions::new().read(true).write(true).open(ud).unwrap_or_else(|x| die(format!("{}: {x}", ud.display())));
    let mut mbr = read_at(&mut f, 0, 512).unwrap_or_else(|x| die(format!("read the protective MBR: {x}")));
    if mbr[510..512] == [0x55, 0xAA] && mbr[446 + 4] == 0xEE && u32_at(&mbr, 446 + 12) as u64 == (ud_blocks - 1).min(0xFFFF_FFFF) {
        mbr[446 + 12..446 + 16].copy_from_slice(&((new_blocks - 1).min(0xFFFF_FFFF) as u32).to_le_bytes());
        write_at(&mut f, 0, &mbr).and_then(|_| f.sync_all()).unwrap_or_else(|x| die(format!("write the protective MBR: {x}")));
        println!("MyeOS disk protective MBR: size {}", new_blocks - 1);
    } else {
        println!("MyeOS disk protective MBR: not the expected one, left as it is");
    }
    drop(f);

    // 2. sda: shrink and rename the entry, add Android's
    let old = d.entry(i).to_vec();
    let mut e = old.clone();
    e[0..16].copy_from_slice(&LINUX_DATA_GUID);
    e[40..48].copy_from_slice(&(at - 1).to_le_bytes());
    set_name(&mut e, "myeos");
    d.set_entry(i, &e);
    let mut n = old.clone();
    n[16..32].copy_from_slice(&random_guid());
    n[32..40].copy_from_slice(&at.to_le_bytes());
    set_name(&mut n, "userdata");
    d.set_entry(j, &n);
    d.commit().unwrap_or_else(|x| die(format!("{} GPT: {x}", disk.display())));
    println!("{} GPT written and read back: myeos {} (entry {}), userdata {} (entry {}), type {}",
        disk.display(), guid_str(&e[16..32]), i + 1, guid_str(&n[16..32]), j + 1, guid_str(&n[0..16]));
    println!("done: restart now (reboot -f), so the kernel reads the new tables");
}

fn main() {
    let mut args: Vec<String> = std::env::args().skip(1).collect();
    let mut opt = |name: &str| -> Option<String> {
        let i = args.iter().position(|a| a == name)?;
        args.remove(i);
        if i < args.len() { Some(args.remove(i)) } else { die(format!("{name} needs a value")) }
    };
    let images = opt("--images").map(PathBuf::from);
    let bs: u64 = opt("--block-size").map(|s| s.parse().unwrap_or_else(|_| die("bad --block-size"))).unwrap_or(4096);
    let current_opt = opt("--current");
    let config = opt("--config").map(PathBuf::from).unwrap_or_else(|| PathBuf::from(CONFIG));
    let (split_disk, split_ud, split_at, split_uuid) = (opt("--disk"), opt("--userdata"), opt("--at"), opt("--root-uuid"));
    let mut flag = |name: &str| -> bool {
        match args.iter().position(|a| a == name) {
            Some(i) => { args.remove(i); true }
            None => false,
        }
    };
    let dry_run = flag("--dry-run");
    let force = flag("--force");
    let write = flag("--write");
    let cmd = args.first().cloned().unwrap_or_else(|| "status".into());
    let slot_arg = args.get(1).map(|s| match s.as_str() {
        "a" | "_a" | "0" => 'a',
        "b" | "_b" | "1" => 'b',
        _ => die(format!("unknown slot {s}")),
    });

    if cmd == "split-userdata" {
        let need = |v: Option<String>, n: &str| v.unwrap_or_else(|| die(format!("split-userdata needs {n}")));
        let disk = PathBuf::from(need(split_disk, "--disk"));
        let ud = PathBuf::from(need(split_ud, "--userdata"));
        let at: u64 = need(split_at, "--at").parse().unwrap_or_else(|_| die("bad --at"));
        let uuid = need(split_uuid, "--root-uuid");
        split_userdata(&disk, &ud, at, &uuid, bs, write);
        return;
    }

    if cmd == "lun" {
        match boot_lun_query(None) {
            Ok(v) => println!("UFS boot LUN (query): {v}; sysfs: {:?}", sysfs_boot_lun()),
            Err(e) => die(e),
        }
        return;
    }

    // MyeOS Android: started by init for the switch tile, which waits for vendor.myeos.slot.result with its
    // nonce; from here on a failure is reported there too
    #[cfg(target_os = "android")]
    if cmd == "switch" && images.is_none() {
        let req = android::get_prop(android::REQUEST);
        let nonce: String = req.split_whitespace().nth(1).unwrap_or("").chars()
            .filter(|c| c.is_ascii_alphanumeric()).take(24).collect();
        let _ = android::REPORT.set(nonce);
        if slot_arg.map(String::from) != req.split_whitespace().next().map(String::from) {
            die(format!("the request is {req:?}, not for slot {}", slot_arg.unwrap_or('?')));
        }
    }

    // one writer at a time (on Android the lock is taken on the first disk: no file is written there)
    let lock_path = if images.is_some() { images.as_ref().unwrap().join(".lock") } else { PathBuf::from("/run/myeos-slot.lock") };
    let lock = if cfg!(target_os = "android") && images.is_none() {
        File::open(format!("{DEV_DIR}/sda")).unwrap_or_else(|e| die(format!("{DEV_DIR}/sda: {e}")))
    } else {
        File::create(&lock_path).unwrap_or_else(|e| die(format!("{}: {e}", lock_path.display())))
    };
    unsafe { flock(lock.as_raw_fd(), LOCK_EX) };

    let disks = load_disks(images.as_deref(), bs);
    let pairs = find_pairs(&disks);
    let current = match current_opt {
        Some(s) => s.chars().last().unwrap_or('a'),
        None if images.is_some() => 'a',
        None => running_slot().unwrap_or_else(|| die("no slot on the kernel command line")),
    };
    let state_path = match &images {
        Some(d) => d.join("slot.state"),
        None => PathBuf::from("/run/myeos/slot.state"),
    };
    let mut c = Ctx {
        disks, pairs, images: images.is_some(), current, dry_run, force, stay_on_b: read_config(&config), state_path,
    };

    let wrote = match (cmd.as_str(), slot_arg) {
        ("status", _) => { status(&c); false }
        ("state", _) => true,
        ("unbootable", Some(s)) => { mark_unbootable(&mut c, s, true); true }
        ("bootable", Some(s)) => { mark_unbootable(&mut c, s, false); true }
        ("successful", s) => { let s = s.unwrap_or(c.current); mark_successful(&mut c, s); true }
        ("set-active", Some(s)) => { set_active(&mut c, s); true }
        ("switch", Some(s)) => { switch(&mut c, s); false }
        ("boot", _) => { let s = c.current; mark_successful(&mut c, s); true }
        _ => die("usage: myeos-slot status | state | unbootable a|b | bootable a|b | successful [a|b] | set-active a|b | switch a|b | boot | lun"),
    };
    if wrote && !c.dry_run {
        write_state(&c);
    }
}
