# Mobile signal in the top bar

The top bar shows the mobile network the phone is on and its signal, live:
**5G**, **4G**, **3G** or **2G**, with up to five bars. When something is
wrong it says so instead:

| Shown | When |
|---|---|
| **5G** and bars | the network has the phone on a 5G leg: a 5G signal is being measured |
| **4G**, **3G**, **2G** and bars | registered on that kind of network |
| **No signal** (empty bars with a cross) | no network: searching, no coverage, or the modem not up yet |
| **SOS** | emergency calls only |
| **No SIM**, **SIM locked** | no SIM, a SIM fault, or a SIM waiting for its PIN |
| **Off** | the modem is off (airplane mode) |

It takes the place of GNOME's own cellular icon, which shows 5G whenever
the cell merely offers it. Wi-Fi keeps its icon. The top bar on the lock
screen shows it too.

## 5G first, then 4G, then 3G

This phone's 5G modem (the SDX50M) only does 5G on top of a 4G connection
(non-standalone). So the modem stays allowed on 2G, 3G, 4G and 5G with 4G
preferred: that is 5G first. The network adds the 5G leg to the 4G
connection wherever it can, and the modem falls back to 3G, then 2G, by
itself. "5G preferred" means standalone 5G, and the modem refuses it.
`myeos-carrier-config` (myeos-modem) puts these modes back at every start
if anything changed them (`MODES` and `PREFERRED` in
`/etc/myeos/carrier.conf`). 2G stays as the last fallback: UK 3G networks
are switched off, and calls go over 2G where VoLTE is not up.

Between uses the phone sits on 4G; 5G is added while data flows, so the top
bar goes from 4G to 5G and back as that happens.

## Mobile data while the modem settles

In 5 of 14 starts on 4 December 2026, mobile data stayed off for minutes
(once until 336 s after the kernel's start). NetworkManager's first connect
was refused by the network: "Multiple PDN connection to same APN not
allowed". It then spent its four tries in under a second and left the
profile alone for 5 minutes, its fixed wait; a connect by hand worked at once.

It happened only when the modem appeared to NetworkManager early, at 22 to
37 s instead of about 43 s. The modem picks a carrier file by the SIM at
about 13 s and again at about 43 s, and `myeos-carrier-config` switches it
back to ROW each time; ModemManager shows the modem only after its own
start-up waits, which come in 10 s steps. In the early starts, about 0.9 s
after the modem attached to the network, another connection on the internet
APN came up first. ModemManager logs it only at debug level, which means it
was asked for over D-Bus and not by NetworkManager's connect. A recording of
every call to ModemManager during a start showed one other program asking
for connections: `81voltd`, which opens the data connection the modem's IMS
stack (VoLTE) asks for; in that start its call was on the `ims` APN, after
NetworkManager's. So most likely, before the modem has settled, the IMS
stack asks for the internet APN. A start with the race was not caught while
recording: with debug logging on, four starts in a row were clean.

`myeos-carrier-config` now brings data back once the modem has settled, on
each 30 s round of its 10-minute watch except one where it has just switched
the file. It connects the profile NetworkManager itself last tried, and only
when that try failed, the modem's device is disconnected with autoconnect on,
and mobile data is switched on, so data turned off stays off. At most five
times. `test-data-back.sh` (in myeos-modem) checks those conditions with
stand-ins for `nmcli` and `journalctl`. Restarted four times afterwards:
three clean starts, data up at 48.2 s each and nothing done; one start with
the race, data up at 74.3 s, against 5 to 10 minutes before.

## How the bars are worked out

From the level of the network type shown, as ModemManager reports it
(refreshed every 2 seconds; the extension asks for that):

| | Measure | 1 bar from | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| 5G | SS-RSRP | −120 dBm | −110 | −100 | −90 | −80 |
| 4G | RSRP | −125 dBm | −115 | −105 | −95 | −85 |
| 3G | RSCP | −115 dBm | −105 | −95 | −85 | −75 |
| 2G | RSSI | −105 dBm | −97 | −89 | −81 | −73 |

Without a level it uses ModemManager's overall signal quality, a fifth of it
per bar. To avoid flicker:
- a level has to pass a threshold by 2 dB to change the bars;
- 5G is held for 4 seconds after its signal goes, over a short gap.

Everything else changes as soon as ModemManager says so: it listens to the
modem's properties on the system bus, with a check every 5 seconds behind
that. A modem that goes away and comes back (a SIM change, a modem restart)
is picked up again.

## Where it is

`pmaports/main/myeos-modem/cellular-extension.js`, the shell extension
`cellular@myeos`, switched on by myeos-power's gschema override.
`tools/launcher/cellular.steps` takes pictures of it on an off-screen copy
of the shell, live and in each state:

    sh tools/launcher/launcher.sh shot tools/launcher/cellular.steps OUT

GNOME Shell finds new extensions when the session starts, so after
installing it shows from the next login.

Checked on 2 December 2026:
- on the off-screen shell against the phone's live modem: 4G, three bars
  at −101 dBm, GNOME's cellular icon gone, and pictures of 5G, 4G, 3G, No
  signal, No SIM and the lock screen;
- in the phone's real top bar after a login: 4G and three bars where
  GNOME's icon had said 5G.

The first login found GNOME's network indicator still without its
NetworkManager client and the extension failed. It now waits for the
client; that start-up order was tried on the off-screen shell. Switching
the extension off gives GNOME's cellular icon back.
