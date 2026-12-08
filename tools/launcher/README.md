# The launcher and the shell's tiles, off-screen

Tools to work on the text launcher (gnome-shell-mobile patch 0012) and
MyeOS's shell extensions from the computer, with the phone on USB.
`launcher.sh shot` starts a second copy of the shell on the phone with no
screen, on a D-Bus session of its own, so nothing here needs the phone
unlocked, except the timing probe. The launcher's design and the rules it
follows are in `docs/LAUNCHER.md`.

## Capturing and trying

| File | Runs on | What it does |
|---|---|---|
| `launcher.sh shot [STEPS] [OUT]` | Computer | Captures the launcher off-screen on the phone and copies the screenshots over. The launcher's source is taken out of the patch, so what is captured is what the next package build will contain |
| `launcher.sh sheet OUT.png Y0 WIDTH NAME...` | Computer | Puts screenshots from the last `shot` side by side |
| `launcher.sh try`, `launcher.sh untry` | Computer | Uses the patch's launcher in the phone's real session from the next login, without rebuilding the package; `untry` goes back to the installed one |
| `shot.py` | Phone | What `shot` runs: gnome-shell headless on a virtual monitor the size of the phone's screen, then the steps |
| `sheet.py` | Phone | What `sheet` runs |
| `50-myeos-launcher.conf` | Phone | The drop-in `try` installs for the session's shell: load the trial launcher in place of the built-in one |
| `launcher-try-guard` | Phone | Switches the trial launcher off if the shell stops within half a minute of its start, so a bad launcher cannot lock anyone out. Not when the whole system is stopping |

The phone's installed shell has no launcher of its own yet, so `try` is what
puts the launcher on the home screen until a shell package with patch 0012
is installed. After test restarts, check that the drop-in is still there and
has not been renamed `.off`.

## Steps files

A `.steps` file is a list of things to do in the off-screen shell: run a
line of JavaScript, print what one gives, wait, take a screenshot.

| File | What it captures |
|---|---|
| `states.steps` | The list's top, middle and bottom, the launcher opening, a pressed row, focus, pinning and unpinning, the empty list, a light wallpaper |
| `touch.steps` | Real touches: a drag scrolls and opens nothing, a hold pins, a tap opens |
| `flick.steps` | A flick up the list with animations on and off |
| `long-names.steps` | An app name too long for the screen (with `FAKE_APPS=1`) |
| `cellular.steps` | The mobile signal in the top bar (`myeos-modem`): live, then each state put on by hand |
| `5g-leg.steps` | The mobile signal in the top bar read once a second for 36 s, live, with two screenshots: run a download over mobile data beside it to see it go from 4G to 5G and back |
| `sim-prompt.steps` | Nothing: it checks that a SIM waiting for its PIN is asked for again after each unlock (`myeos-modem`), with the asking replaced by a counter and the modem's state put on by hand. Needs the extension under test in the off-screen shell's own data folder (`SHELL_ENV=XDG_DATA_HOME=...`, see the file) |
| `signal-refresh.steps` | Nothing: it checks that the signal refresh is asked of ModemManager whenever an enabled modem reports none (`myeos-modem`), on a made-up modem whose `Setup` calls are counted. Needs the extension under test in the off-screen shell's own data folder, as `sim-prompt.steps` |
| `charging.steps` | The charging view on the lock screen (`myeos-power`) |
| `screen-timeout.steps` | The Auto-lock tile in quick settings (`myeos-power`) |
| `slot-switch.steps` | The MyeOS Android tile in quick settings (`myeos-slot`); Restart is never pressed |

## Timing

| File | Runs on | What it does |
|---|---|---|
| `perf-probe.sh in\|launch\|overview\|out` | Computer; phone unlocked, screen on | Measures app launches and how smoothly the shell draws in the phone's real session |
| `perf-probe.js` | Phone | The probe it loads into the running shell for a while. For measuring only; in no package |
| `app-launch-time.py [RUNS] CMD...` | Phone, as its user | Times apps from start to their first frame, from the Wayland protocol log |
