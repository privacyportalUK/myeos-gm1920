# Upgrading MyeOS Linux's packages

MyeOS Linux follows Alpine edge and postmarketOS edge. These tools upgrade its
packages in steps: a plan, a trial on a copy, the upgrade itself with the
system copied aside first, a check, and a way back through the rescue shell.
The procedure, what each step guards against and what the first run showed
are in `docs/UPGRADE.md`.

```sh
tools/upgrade/upgrade.sh plan --refresh   # what would change, what stops it
tools/upgrade/upgrade.sh trial            # the whole upgrade on a copy
tools/upgrade/upgrade.sh apply            # copy aside, then the real one
#   restart the phone
tools/upgrade/upgrade.sh check
tools/upgrade/upgrade.sh status           # where it stands; what was installed since, which a rollback undoes too
tools/upgrade/upgrade.sh rollback         # only if it went wrong
tools/upgrade/upgrade.sh rehearse         # tries the way back in the rescue shell, on pretend systems
tools/upgrade/upgrade.sh rehearse IMAGE   # the same with a new boot_a image, started from memory
```

| File | Runs on | What it does |
|---|---|---|
| `upgrade.sh plan\|trial\|apply\|check\|rollback\|rehearse\|status\|clean` | Computer | Drives the steps over SSH. Copies the four files below to `/var/lib/myeos-upgrade/tools` on the phone at every call, with the names of the packages MyeOS builds itself (every folder under `pmaports/` that has an `APKBUILD`), which an upgrade must leave alone. `rollback` and `rehearse` go through `../slot/rescue.sh` |
| `on-phone.sh` | Phone, as root | The steps themselves. `trial` and `apply` run as a systemd unit, so a dropped connection does not end them. Keeps everything in `/var/lib/myeos-upgrade` |
| `report.py at-risk\|trial\|etc-changes` | Phone | Reads what an upgrade changes from two folders: hand-changed files a package would overwrite, what a trial replaced, and the list of changes in `/etc` that `rollback.sh` puts back. `--selftest` runs it on made-up folders |
| `rollback.sh ROOT [BEFORE]` | Phone, in the rescue shell | Puts `/usr`, `/boot` and what the upgrade changed in `/etc` back from the copy `apply` made. Needs only the initramfs's busybox. Deletes nothing: what it replaces is kept beside the copy |
| `test-rollback.sh` | Anywhere | 51 cases for `rollback.sh` on pretend systems in a temporary folder. `tools/check.py` runs it, and on the phone in busybox's shell (`--phone`); `upgrade.sh rehearse` runs it in the rescue shell |

Not here: building MyeOS's own packages and installing them
(`../packages/`), and boot_a's image (`../5g/boot-a-image.sh`), which an
upgrade does not write.
