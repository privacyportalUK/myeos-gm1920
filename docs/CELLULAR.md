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
