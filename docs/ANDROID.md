# Android apps on MyeOS

Status: Android 13 (LineageOS 20, the plain Waydroid image with no Google
software) runs in a container on the phone, and its apps open from the text
launcher. It is not yet the GrapheneOS-based image the project is aiming for,
and Google Play is not installed.

## How this differs from GrapheneOS

GrapheneOS runs Google Play as ordinary, unprivileged apps inside Android's
own app sandbox, with a compatibility layer in the OS. That design needs an
Android OS to live in. MyeOS is a Linux system, so Android apps run in a
container instead: a complete Android userspace (LineageOS) in an LXC
container managed by Waydroid, drawing its windows through the same Wayland
compositor as native apps.

What that means for isolation:

- The boundary is the container (namespaces, cgroups, a separate Android
  userspace), not Android's per-app sandbox extended by GrapheneOS's
  hardening. It shares the kernel with the host.
- Inside the container, Google Play services are privileged in the usual
  Android way: they can see the other Android apps. The container limits
  what Android as a whole can see of the phone.
- This is weaker than GrapheneOS. Any switch in Settings will say so.

## Done

| Piece | State |
|---|---|
| Binder | This kernel (7.4) only has the Rust binder driver. `CONFIG_RUST` and `ANDROID_BINDER_IPC_RUST` are enabled (rustc 1.97, bindgen 0.71); `rust_binder` registers and binderfs gives `binder`, `hwbinder`, `vndbinder` and `binder-control` |
| Container networking | nftables NAT and masquerade built as modules |
| Waydroid | 1.6.3 installed from the distribution repository; `waydroid-container.service` enabled |
| Android image | `lineage-20.0-20260927-VANILLA` system and `20261022-MAINLINE` vendor, about 2.3 GB unpacked |
| First start | Boots in about 18 s; rendering through Mesa on the phone's GPU (`egl=mesa`, `gralloc=minigbm_gbm_mesa`); no GPU faults |
| Network | Works once the firewall rule is enabled: install `waydroid-nftrules` and link `/usr/share/nftables.avail/51_waydroid.nft` into `/etc/nftables.d/`. Without it the container gets no address |
| On-demand start | Android does not need to stay running: launching an Android app while it is stopped starts it and shows the app in about 16 s |
| Launcher | gnome-shell-mobile patch 0012 lists the container's apps in an "Android" section (Waydroid marks them hidden); the launcher waits up to 25 s for the first window |

Checked by screenshot: the Android home screen, Android Settings as a window
beside native apps, and the Android calculator opened from the launcher.

## Known gaps in what runs today

- **SELinux is disabled inside the container** (`getenforce` says so). On a
  real Android device SELinux is a large part of the per-app sandbox; here
  apps are separated by Android's per-app user IDs only.
- The session must be started as a service of the login session
  (`systemd-run --user ... waydroid session start`, or by launching an app);
  started from a remote shell it stops when that shell exits.
- Native and Android apps with the same name (Calculator, Calendar, Camera,
  Contacts, Files, Settings) are told apart only by the section they are in.
- Not tried: audio, sensors, camera, location, notifications, the keyboard,
  rotation, installing an APK, and how much battery it costs.

## Not done

1. **A GrapheneOS-based guest image.** The plain image cannot run Google
   Play as ordinary apps: that needs GrapheneOS's compatibility layer, which
   lives in its Android framework. The plan is to build Waydroid's device
   support on top of the GrapheneOS source, so that its app store, optional
   sandboxed Play services and Play Store, and Vanadium come with it. This
   is a full Android build and has not been started.
2. Package the firewall rule and a session unit so a fresh install needs no
   manual steps.
3. A Settings switch for the container.
4. Audio, sensors, camera, location, notifications and sharing.
5. Vanadium on the current image: installable as an APK, untested.
