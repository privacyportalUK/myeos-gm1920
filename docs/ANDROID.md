# Android apps on MyeOS

Status: groundwork only. The kernel support and the container software are
in place; no Android system image has been downloaded and no app has run.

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

## Not done

1. **Download an Android image** (`waydroid init`). About 1 GB from the
   Waydroid/LineageOS servers. Two variants: plain, or with Google apps.
   Waiting for the owner's choice.
2. First start: GPU (freedreno inside the container), audio, sensors.
3. Launcher integration: Android apps in the text launcher by name, like
   native ones.
4. A Settings switch for the container, and a second for Google Play.
5. Vanadium: it is an Android browser, so it installs into the container
   once that runs. Whether it runs correctly outside GrapheneOS is untested.
6. Notifications, sharing, the camera and location passing through.
