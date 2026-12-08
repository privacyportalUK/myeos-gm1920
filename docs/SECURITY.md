# Auto-reboot, duress credential, starting locked and SSH

Two features modelled on GrapheneOS, adapted to what a Linux phone without a
secure element can and cannot do. Package: `pmaports/main/myeos-security`.

## Before and after first unlock

A phone that has been unlocked once since it was switched on ("AFU") holds
its disk key and the session's secrets in memory, and stays that way while it
has power, locked or not. A phone that has not been unlocked since boot
("BFU") holds neither. Extraction tools work against AFU phones by attacking
the running system; against a BFU phone they are left with guessing the
passphrase.

On MyeOS that distinction only exists with **full disk encryption** (LUKS2,
unlocked in the initramfs). The phone this was developed on is not encrypted
yet, so today:

| | Without disk encryption (now) | With LUKS2 |
|---|---|---|
| Auto-reboot | Ends the session: unlocked keyrings and running apps are gone. The disk is still readable | Returns the phone to BFU: the disk key is out of memory |
| Duress credential | Cannot be armed; there is no key to destroy | Destroys every keyslot; the data is unrecoverable |

Encrypting means reinstalling the phone, which wipes it. That is the next
step, and it is a decision for the owner.

## What GrapheneOS does

From grapheneos.org/features, the release notes and posts by the project's
own accounts:

- **Auto-reboot.** Default 18 hours, 10 minutes to 72 hours, or off. The
  timer starts when the device locks and any successful unlock cancels it.
  It does not run before the first unlock. Since release 2024011300 the
  timer lives in init rather than system_server, so that a crash of the
  timer's host reboots the device instead of silently disabling it.
- **Duress PIN/password.** Entering it anywhere the device credential is
  asked for wipes the hardware keystore keys (including those the disk
  keys derive from) and eSIMs, then shuts down. No confirmation; it cannot
  be interrupted. If it equals the real credential, the real one wins.
- **Why keys and not overwriting.** Flash storage does not reliably remove
  overwritten data; destroying a small key does.
- **Stated limits.** It is not hidden or deniable; an attacker who already
  controls the OS can avoid it; using it can have legal consequences.

Apple's iOS 18.1 "inactivity reboot" (72 hours) is the same idea.

## What MyeOS does

### Auto-reboot (`myeos-auto-reboot.service`)

- Watches the graphical session's lock state through logind once a minute.
- The clock starts when the session locks; an unlock clears it. With nobody
  logged in it does nothing.
- Since 5 December 2026 it only runs once the phone has been unlocked since
  it started, as GrapheneOS's does: with automatic login (below) the session
  starts locked, and a phone nobody has unlocked is already as it would be
  after a reboot. An unlock counts when the service sees it or when
  `autolock@myeos` has noted it (`/run/user/*/myeos-unlocked-once`), so an
  unlock and lock between two polls is not missed.
- After `TIMEOUT_HOURS` (default 18, `/etc/myeos/auto-reboot.conf`, 0 = off)
  it reboots. An answered call can put it off, for at most 30 minutes;
  ringing does not, so nobody can hold the reboot off by calling the phone.
- Tested in dry-run mode with a 15 s limit: no reboot while unlocked, none
  after a lock shorter than the limit, one after a lock longer than it.

Differences from GrapheneOS, and their cost:

- It is a systemd service, not part of init. If it is killed, systemd
  restarts it, but an attacker with root can stop it. So can they on any
  design without hardware backing.
- It polls, so the reboot can be up to a minute late.
- Suspend is disabled on this phone today. Once it is enabled, the timer
  must wake the phone (an RTC alarm); that is not written yet.

### Duress credential (`myeos-duress`)

- `myeos-duress enable` stores a salted SHA-512-crypt hash of the duress
  credential in `/etc/myeos/duress/hash` (root only).
- The login stack (`/etc/pam.d/base-auth`) checks the real credential
  first. Only when that fails is the same input offered to the duress
  check. So the real credential always wins, and the check can never grant
  access: it is followed by `pam_deny`.
- The check acts only for the lock screen, the login screen and the local
  console. It ignores ssh, `su`, `sudo`, polkit and anything remote. This
  is narrower than GrapheneOS ("anywhere the credential is requested") on
  purpose: here those other prompts can be driven by a remote login attempt
  or by any local program, and either could wipe the phone by guessing a
  short duress PIN.
- On a match, `duress-wipe` runs `cryptsetup erase` on every LUKS device,
  overwrites and discards the first 32 MiB of each (both header copies and
  the keyslots), then powers off through SysRq. Signals are ignored.
- It refuses to arm unless the root filesystem is on LUKS.
- `--dry-run` arms a version that only writes a line to
  `/var/log/myeos-duress.log`; `self-test` runs the real wipe against a
  throw-away LUKS2 file.

Tested on the phone:

| Test | Result |
|---|---|
| `myeos-duress self-test` | The container opened before, did not after; no header left |
| Arming without encryption | Refused |
| Real credential, through `su` and on the lock screen | Accepted |
| Wrong credential | Refused, nothing logged |
| Dry-run duress credential on the lock screen | Refused; logged within a second |
| Dry-run duress credential through `su` | Refused; not logged (out of scope by design) |

**Never tested: the real wipe on the phone.** It needs an encrypted install,
and running it destroys that install.

Limits, stated plainly:

- **No secure element.** Anyone who copied the flash before the wipe still
  has the LUKS header and can guess the passphrase offline. A numeric PIN
  is far too weak for that; with disk encryption the *disk* passphrase must
  be long, whatever the screen PIN is.
- **Flash remnants.** The overwritten header may survive in the UFS
  wear-levelling pool. Discard asks the device to drop it; mainline offers
  no guaranteed secure-erase for this chip that has been verified here.
- **Header backups defeat it.** `cryptsetup luksHeaderBackup` copies kept
  anywhere reachable undo the wipe. Do not keep one.
- **Not at the boot prompt yet.** The disk-unlock prompt in the initramfs
  (unl0kr) does not go through PAM. Hooking it (the pattern Kali's
  `cryptsetup-nuke-password` uses) is designed but not written, because how
  unl0kr hands the passphrase on has not been confirmed.
- **The hash sits where the system can read it.** With an encrypted root
  that is inside the encrypted volume. A copy for the boot prompt would sit
  in the unencrypted boot partition, where a short duress PIN can be found
  by trying all of them offline; an attacker who knows it simply avoids it.
- **Not deniable.** A wiped phone looks wiped.
- **Legal risk.** Destroying data during a lawful seizure can itself be an
  offence in many places. This is not legal advice.

## Automatic login, started locked (`myeos-autologin`)

Since 5 December 2026 the phone starts straight into the owner's session,
locked, as Android does, instead of at GDM's login screen. After the PIN the
desktop is there at once, with everything already running.

- `myeos-autologin on [user]` sets GDM's automatic login
  (`/etc/gdm/custom.conf`, `AutomaticLoginEnable`, `AutomaticLogin`); `off`
  returns to the login screen from the next start; `status` shows it. The
  package does not turn it on by itself.
- Before the session's GNOME Shell starts, `myeos-start-locked.service` (a
  user unit) checks that the session came from automatic login (PAM service
  `gdm-autologin`) and, only then, sets `$XDG_RUNTIME_DIR/myeos-start-locked`
  and GNOME Shell's own "was locked" flag. A session started from the login
  screen is never locked a second time.
- The `autolock@myeos` extension (first in the enabled list) locks when the
  shell's layout is prepared (`startup-prepared`), before the start-up
  animation that reveals the desktop. GNOME Shell shows nothing before that
  point: it only shows the screen once its main loop is idle, and it blocks
  all input with a cover until the animation ends. GNOME's own flag would
  lock only at the end of the animation, so it is the second line, and
  `myeos-lock-check.service` the third: after the shell has started it locks
  through `org.gnome.ScreenSaver` if the extension's flag is still there.
- The lock screen authenticates through GDM's `gdm-password` stack, so the
  duress check (above) applies as before. GNOME's keyring stays locked until
  the first unlock, which unlocks it ("gkr-pam: unlocked login keyring").

Checked on 5 December 2026: in every start the session (`gdm-autologin`)
was locked at `startup-prepared` (logind `LockedHint=yes`,
`org.gnome.ScreenSaver` active) and the third line had nothing to do; the
owner's PIN unlocked the screen and the keyring; the first unlock was noted
for auto-reboot; no unit failed.

What it costs:

- The owner's session, and the apps it starts, run before anyone has
  authenticated, protected by the lock screen alone. Without disk encryption
  that changes little, since the disk is readable anyway. With LUKS2 the
  disk passphrase asked for in the initramfs stays the barrier before first
  unlock, and the keyring stays locked until the PIN.
- The lock screen shows 13.0 to 13.2 s after the kernel's start (13.5 to
  14.3 s before PulseAudio was started with the session, see
  `docs/MYEOS-ANDROID.md`), against 11.3 s for GDM's login screen, because
  the session's GNOME Shell does more work before it shows anything; after
  the PIN the desktop is there at once instead of 2.3 to 3.6 s later.
  Holding the session's other services back until the shell had started, and
  starting networking, the phone stack and Bluetooth only after the lock
  screen, were both tried and changed nothing measurable, so neither is in.

To undo: `sudo myeos-autologin off`, then restart.

## SSH: by key only, over the USB cable only (`myeos-ssh`)

Until 7 December 2026 the phone's SSH server ran with OpenSSH's and
postmarketOS's defaults: password logins accepted, and port 22 open on every
network. On a phone the account's password is the unlock PIN, a few digits,
and `sudo` asks for none on the development phone, so anyone on the same
Wi-Fi who guessed the PIN, with none of the lock screen's limits, was root.

Two things changed, both in `myeos-security`:

- **Logins by key only, on every network.**
  `/etc/ssh/sshd_config.d/40-myeos-keys-only.conf` turns off password and
  keyboard-interactive logins and all root logins. An account with no line
  in `~/.ssh/authorized_keys` cannot log in over SSH at all.
- **The server is reached over the USB cable only**, unless the owner allows
  other networks. `myeos-ssh wifi off` (the default at a first install)
  drops port 22 from every interface but `usb*` and the loopback;
  `myeos-ssh wifi on` lets Wi-Fi and any other network in again, still by
  key only; `myeos-ssh status` shows what is in force, what is saved for the
  next start, and how many keys each account has.

How the limit is made:

- The rule is a firewall table of its own (`inet myeos_ssh`, in
  `/usr/share/nftables.avail/49_myeos-ssh-usb-only.nft`), looked at before
  postmarketOS's filter table. A drop there is final whatever the filter
  table accepts later (its `50_sshd.nft` accepts port 22 from anywhere), so
  it does not depend on the order of postmarketOS's files or on its packages
  putting that file back.
- The saved choice is a link to that file in `/etc/nftables.d`. The firewall
  includes it whenever it loads, and the SSH server's unit runs
  `myeos-ssh apply` before the server starts, so the server never listens
  without it, also where `nftables.service` is off or late.
- The switch loads and removes only its own table; the rest of the firewall
  is not reloaded for it.

Checked on the phone on 7 December 2026:

- the server offers `publickey` only (it offered
  `publickey,password,keyboard-interactive` before);
- with Wi-Fi off, a login from the Mac over Wi-Fi times out while one over
  USB works; with it on, the Wi-Fi login works, by key;
- the limit is still there after a reload of the whole firewall, after the
  table was removed by hand and the SSH server restarted, and after a
  restart of the phone (in force 11 s after the kernel's start, the first
  moment it could be asked).

`test-myeos-ssh.sh` runs the switch against a pretend root with stand-ins
for the firewall and the server (42 cases).

Not covered: `sudo` still asks for no password on the development phone, so
whoever holds one of the keys, or runs as the user, is root. The
initramfs's rescue shell (telnet over USB, only in recovery mode) is
separate and unchanged.

To undo: `sudo myeos-ssh wifi on` for the network limit; remove
`40-myeos-keys-only.conf` and reload `sshd` for password logins.

## MyeOS Android

The second system on slot B is a development build with USB debugging and
root over adb switched on, by the owner's decision of 8 December 2026. What
that opens and what it does not, and what a release build would change, is
in `docs/MYEOS-ANDROID.md`, "A development build: what is open and what is
not".

## Not done yet

1. Install with LUKS2 and repeat every test above for real, including one
   real wipe.
2. The initramfs (unl0kr) duress hook.
3. An RTC wake-up for auto-reboot once suspend works.
4. Settings switches; both features are command-line only today.
5. Rewriting the two services in Rust as one small daemon. They are shell
   today because that could be tested tonight.
