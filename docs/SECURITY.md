# Auto-reboot and duress credential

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

## Not done yet

1. Install with LUKS2 and repeat every test above for real, including one
   real wipe.
2. The initramfs (unl0kr) duress hook.
3. An RTC wake-up for auto-reboot once suspend works.
4. Settings switches; both features are command-line only today.
5. Rewriting the two services in Rust as one small daemon. They are shell
   today because that could be tested tonight.
