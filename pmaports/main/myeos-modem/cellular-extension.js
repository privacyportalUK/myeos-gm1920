// Mobile signal in the top bar: the network type the phone is on (5G, 4G,
// 3G, 2G) and up to five bars for its signal, live, or what is wrong
// instead (No signal, No SIM, SIM locked, SOS, Off). It takes the place of
// GNOME's own cellular icon, which says 5G whenever the cell merely offers
// it; Wi-Fi keeps its icon.
//
// Everything comes from ModemManager on the system bus, as it changes:
// the modem's state and access technologies, its 3GPP registration, and
// the signal levels of its Signal interface (which this asks to refresh
// every 2 seconds). 5G is shown only while a 5G signal is measured, that
// is while the network has the phone on a 5G leg; the phone's 5G modem
// only does 5G on top of 4G (non-standalone), so between uses it is on 4G.
//
// Bars come from the signal of the type shown: 5G SS-RSRP, LTE RSRP, 3G
// RSCP, 2G RSSI, or ModemManager's overall quality when those are missing.
// A level must pass a threshold by 2 dB to change the bars, and 5G is held
// for 4 seconds after its signal goes, so the display does not flicker.
//
// It also sees to it that a SIM with a PIN is asked for: see _sessionChanged.
// And that the prompt for it brings up the number pad: see _simPrompt.

import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {SystemIndicator} from 'resource:///org/gnome/shell/ui/quickSettings.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const MM_NAME = 'org.freedesktop.ModemManager1';
const MM_PATH = '/org/freedesktop/ModemManager1';
const IFACE_MODEM = 'org.freedesktop.ModemManager1.Modem';
const IFACE_3GPP = 'org.freedesktop.ModemManager1.Modem.Modem3gpp';
const IFACE_SIGNAL = 'org.freedesktop.ModemManager1.Modem.Signal';

// MMModemAccessTechnology bits
const AT_2G = (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4);            // GSM, compact, GPRS, EDGE
const AT_3G = (1 << 5) | (1 << 6) | (1 << 7) | (1 << 8) | (1 << 9); // UMTS, HSDPA, HSUPA, HSPA, HSPA+
const AT_4G = (1 << 14) | (1 << 16) | (1 << 17);                     // LTE, LTE Cat-M, NB-IoT
const AT_5G = 1 << 15;

// MMModemState
const STATE_FAILED = -1;
const STATE_LOCKED = 2;
const STATE_DISABLED = 3;
const STATE_DISABLING = 4;
const STATE_ENABLED = 6;
const STATE_REGISTERED = 8;
// MMModemStateFailedReason
const FAILED_SIM_MISSING = 2;
const FAILED_SIM_ERROR = 3;

// MMModemLock: what the modem waits for while its state is "locked"
const LOCK_SIM_PIN = 2;
const LOCK_SIM_PUK = 4;
// GNOME's service that asks for a SIM's PIN (gsd-wwan), by the unit that starts it
const SIM_PROMPT_UNIT = 'org.gnome.SettingsDaemon.Wwan.target';
// and the title it gives its prompt, for a PIN, a PUK and a new PIN alike
const SIM_PROMPT_TITLE = 'Unlock SIM card';
const SIM_PROMPT_DOMAIN = 'gnome-settings-daemon';
const ASK_AFTER_UNLOCK_MS = 600;
// MMModem3gppRegistrationState
const REG_HOME = 1;
const REG_ROAMING = 5;
const REG_EMERGENCY = 8;
const REGISTERED = new Set([REG_HOME, REG_ROAMING, 6, 7, 9, 10]); // and SMS-only, CSFB not preferred

// Levels (dBm) for 1 to 5 bars
const THRESHOLDS = {
    '5G': [-120, -110, -100, -90, -80],   // SS-RSRP
    '4G': [-125, -115, -105, -95, -85],   // RSRP
    '3G': [-115, -105, -95, -85, -75],    // RSCP
    '2G': [-105, -97, -89, -81, -73],     // RSSI
};
const HYSTERESIS_DB = 2;
const NR_HOLD_MS = 4000;
const SIGNAL_RATE_S = 2;
const SIGNAL_RETRY_MS = 15000;
const SAFETY_POLL_S = 5;

/** a level from ModemManager's Signal dictionaries, or null */
function level(dict, key) {
    const v = dict?.[key];
    if (typeof v !== 'number' || !Number.isFinite(v) || v <= -200 || v === -32768)
        return null;
    return v;
}

/** bars for a level, keeping the previous count unless clearly past a threshold */
function barsFor(value, thresholds, previous) {
    let bars = 0;
    for (const t of thresholds) {
        if (value >= t)
            bars++;
    }
    if (previous !== null && bars !== previous) {
        const edge = bars > previous ? thresholds[bars - 1] : thresholds[bars];
        if (Math.abs(value - edge) < HYSTERESIS_DB)
            return previous;
    }
    return bars;
}

const SignalBars = GObject.registerClass(
class SignalBars extends St.DrawingArea {
    _init() {
        super._init({
            style: 'width: 19px; height: 14px;',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._bars = 0;
        this._cross = false;
    }

    setBars(bars, cross) {
        if (bars === this._bars && cross === this._cross)
            return;
        this._bars = bars;
        this._cross = cross;
        this.queue_repaint();
    }

    vfunc_repaint() {
        const cr = this.get_context();
        const [w, h] = this.get_surface_size();
        const c = this.get_theme_node().get_foreground_color();
        const gap = Math.max(1, Math.round(w * 0.08));
        const bw = (w - 4 * gap) / 5;
        for (let i = 0; i < 5; i++) {
            const bh = h * (0.32 + 0.17 * i);
            const x = i * (bw + gap);
            const y = h - bh;
            const r = Math.min(bw / 2, h * 0.08);
            cr.newSubPath();
            cr.arc(x + bw - r, y + r, r, -Math.PI / 2, 0);
            cr.arc(x + bw - r, h - r, r, 0, Math.PI / 2);
            cr.arc(x + r, h - r, r, Math.PI / 2, Math.PI);
            cr.arc(x + r, y + r, r, Math.PI, 1.5 * Math.PI);
            cr.closePath();
            const on = i < this._bars;
            cr.setSourceRGBA(c.red / 255, c.green / 255, c.blue / 255,
                (on ? 1 : 0.3) * c.alpha / 255);
            cr.fill();
        }
        if (this._cross) {
            // a small cross in the top left corner, over the empty bars
            const s = h * 0.42;
            cr.setLineWidth(Math.max(1.5, h * 0.11));
            cr.setLineCap(Cairo.LineCap.ROUND);
            cr.setSourceRGBA(c.red / 255, c.green / 255, c.blue / 255, c.alpha / 255);
            cr.moveTo(gap, gap);
            cr.lineTo(gap + s, gap + s);
            cr.moveTo(gap + s, gap);
            cr.lineTo(gap, gap + s);
            cr.stroke();
        }
        cr.$dispose();
    }
});

const CellularIndicator = GObject.registerClass(
class CellularIndicator extends SystemIndicator {
    _init() {
        super._init();
        this._box = new St.BoxLayout({
            style_class: 'myeos-cellular',
            style: 'spacing: 3px; padding: 0 2px;',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._label = new St.Label({
            style: 'font-weight: 700; font-size: 0.86em;',
            y_align: Clutter.ActorAlign.CENTER,
        });
        // "No signal" in full: St labels cut themselves short by default
        this._label.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        this._bars = new SignalBars();
        this._box.add_child(this._label);
        this._box.add_child(this._bars);
        this.add_child(this._box);
        this.visible = true;           // SystemIndicator starts hidden

        this._shown = null;          // what is on screen: {label, bars, cross}
        this._lastBars = null;       // for the hysteresis
        this._lastTech = null;
        this._nrSeenAt = 0;
        this._nrLevel = null;
        this._override = null;       // for pictures: a state put on by hand
        this._modemPath = null;
        this._setupAskedAt = new Map();   // modem path -> when its signal refresh was last asked for

        this._sessionLocked = Main.sessionMode.isLocked;
        Main.sessionMode.connectObject('updated', () => this._sessionChanged(), this);

        this._show({label: '', bars: 0, cross: true});
        this._connect();
        this._poll = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, SAFETY_POLL_S, () => {
            this._update();
            return GLib.SOURCE_CONTINUE;
        });
    }

    _connect() {
        Gio.DBusObjectManagerClient.new_for_bus(Gio.BusType.SYSTEM,
            Gio.DBusObjectManagerClientFlags.NONE, MM_NAME, MM_PATH,
            null, null, (o, res) => {
                try {
                    this._manager = Gio.DBusObjectManagerClient.new_for_bus_finish(res);
                } catch (e) {
                    logError(e, 'cellular@myeos: no ModemManager');
                    this._update();
                    return;
                }
                if (this._destroyed)
                    return;
                for (const sig of ['object-added', 'object-removed', 'interface-added',
                    'interface-removed', 'interface-proxy-properties-changed', 'notify::name-owner'])
                    this._manager.connectObject(sig, () => this._queueUpdate(), this);
                this._update();
            });
    }

    _queueUpdate() {
        if (this._idle)
            return;
        this._idle = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._idle = 0;
            this._update();
            return GLib.SOURCE_REMOVE;
        });
    }

    _modem() {
        if (!this._manager || !this._manager.name_owner)
            return null;
        const objects = this._manager.get_objects().filter(o => o.get_interface(IFACE_MODEM));
        if (objects.length === 0)
            return null;
        // the modem in use: prefer one that is registered
        objects.sort((a, b) => this._prop(b, IFACE_MODEM, 'State', 0) - this._prop(a, IFACE_MODEM, 'State', 0));
        return objects[0];
    }

    _prop(object, iface, name, fallback = null) {
        const proxy = object?.get_interface(iface);
        const v = proxy?.get_cached_property(name);
        return v ? v.deepUnpack() : fallback;
    }

    _signal(object, tech) {
        const v = object?.get_interface(IFACE_SIGNAL)?.get_cached_property(tech);
        return v ? v.recursiveUnpack() : null;
    }

    // Ask ModemManager to refresh the signal levels. It takes that only from
    // a modem that is enabled, and the rate is gone again when the modem is
    // set up afresh, as after a SIM's PIN. Asked once per modem, as this
    // first did, a modem that was locked or still starting when it turned up
    // never got its refresh: the bars then came from ModemManager's overall
    // quality and 5G could not show at all (found on 8 December 2026 with a
    // SIM that has a PIN). So this goes by the rate the modem reports, every
    // time, and asks whenever it is not set, at most every 15 seconds.
    _ensureSignalRate(object) {
        const sig = object.get_interface(IFACE_SIGNAL);
        if (!sig || this._prop(object, IFACE_MODEM, 'State', 0) < STATE_ENABLED)
            return;
        const rate = this._prop(object, IFACE_SIGNAL, 'Rate', 0);
        if (rate > 0 && rate <= SIGNAL_RATE_S)
            return;
        const path = object.get_object_path();
        const now = GLib.get_monotonic_time() / 1000;
        if (now - (this._setupAskedAt.get(path) ?? -Infinity) < SIGNAL_RETRY_MS)
            return;
        this._setupAskedAt.set(path, now);
        sig.call('Setup', new GLib.Variant('(u)', [SIGNAL_RATE_S]), Gio.DBusCallFlags.NONE,
            5000, null, (p, res) => {
                try {
                    p.call_finish(res);
                } catch (e) {
                    log(`cellular@myeos: signal refresh not set: ${e.message}`);
                }
            });
    }

    /** true while the modem waits for the SIM's PIN or PUK */
    _simWantsCode() {
        const modem = this._modem();
        if (!modem || this._prop(modem, IFACE_MODEM, 'State', 0) !== STATE_LOCKED)
            return false;
        const lock = this._prop(modem, IFACE_MODEM, 'UnlockRequired', 0);
        return lock === LOCK_SIM_PIN || lock === LOCK_SIM_PUK;
    }

    // GNOME asks for a SIM's PIN once: gsd-wwan opens a prompt when a locked
    // modem turns up. While the session is locked the shell cancels every
    // such prompt at once, gsd-wwan takes that for the owner's "no", and it
    // does not ask again for that modem. MyeOS starts locked, so a SIM with a
    // PIN was never asked for at all, and "SIM locked" stayed in the top bar
    // (7 December 2026). So when the session is unlocked and the SIM still
    // waits for its code, gsd-wwan is started afresh: it finds the locked
    // modem and asks, and this time the shell shows the prompt. The same
    // brings the prompt back at the next unlock after it was dismissed, or
    // closed by the screen locking over it. The code itself never passes
    // through here: gsd-wwan's prompt takes it and hands it to ModemManager.
    _sessionChanged() {
        const locked = Main.sessionMode.isLocked;
        const unlocked = this._sessionLocked && !locked;
        this._sessionLocked = locked;
        if (!unlocked || this._askTimer || !this._simWantsCode())
            return;
        // once the unlock animation is over, so that the prompt does not open under it
        this._askTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ASK_AFTER_UNLOCK_MS, () => {
            this._askTimer = 0;
            if (!Main.sessionMode.isLocked && this._simWantsCode())
                this._askForSimCode();
            return GLib.SOURCE_REMOVE;
        });
    }

    /** restart gsd-wwan through its unit (the service itself refuses a manual restart) */
    _askForSimCode() {
        Gio.DBus.session.call('org.freedesktop.systemd1', '/org/freedesktop/systemd1',
            'org.freedesktop.systemd1.Manager', 'RestartUnit',
            new GLib.Variant('(ss)', [SIM_PROMPT_UNIT, 'replace']), null,
            Gio.DBusCallFlags.NONE, 10000, null, (bus, res) => {
                try {
                    bus.call_finish(res);
                    log('cellular@myeos: the SIM is locked: asked for its prompt');
                } catch (e) {
                    log(`cellular@myeos: the SIM's prompt was not asked for: ${e.message}`);
                }
            });
    }

    _compute() {
        const modem = this._modem();
        if (!modem)
            return {label: _noSignal(), bars: 0, cross: true, why: 'no modem'};
        if (modem.get_object_path() !== this._modemPath) {
            this._modemPath = modem.get_object_path();
            this._lastBars = null;
            this._lastTech = null;
        }
        this._ensureSignalRate(modem);

        const state = this._prop(modem, IFACE_MODEM, 'State', 0);
        const reason = this._prop(modem, IFACE_MODEM, 'StateFailedReason', 0);
        if (state === STATE_FAILED && (reason === FAILED_SIM_MISSING || reason === FAILED_SIM_ERROR))
            return {label: 'No SIM', bars: 0, cross: false, hideBars: true};
        if (state === STATE_LOCKED)
            return {label: 'SIM locked', bars: 0, cross: false, hideBars: true};
        if (state === STATE_DISABLED || state === STATE_DISABLING)
            return {label: 'Off', bars: 0, cross: false, hideBars: true};

        const reg = this._prop(modem, IFACE_3GPP, 'RegistrationState', 0);
        const access = this._prop(modem, IFACE_MODEM, 'AccessTechnologies', 0);
        const [quality] = this._prop(modem, IFACE_MODEM, 'SignalQuality', [0, false]);
        if (reg === REG_EMERGENCY)
            return {label: 'SOS', bars: 0, cross: false};
        if (!REGISTERED.has(reg) && state < STATE_REGISTERED)
            return {label: _noSignal(), bars: 0, cross: true};

        // 5G only while a 5G signal is measured (held briefly over gaps)
        const nr = level(this._signal(modem, 'Nr5g'), 'rsrp');
        const now = GLib.get_monotonic_time() / 1000;
        if (nr !== null) {
            this._nrSeenAt = now;
            this._nrLevel = nr;
        }
        let tech, value;
        if (nr !== null || (this._lastTech === '5G' && now - this._nrSeenAt < NR_HOLD_MS && (access & AT_4G))) {
            tech = '5G';
            value = nr ?? this._nrLevel;
        } else if (access & AT_4G) {
            tech = '4G';
            value = level(this._signal(modem, 'Lte'), 'rsrp');
        } else if (access & AT_3G) {
            tech = '3G';
            value = level(this._signal(modem, 'Umts'), 'rscp');
        } else if (access & AT_2G) {
            tech = '2G';
            value = level(this._signal(modem, 'Gsm'), 'rssi');
        } else if (access & AT_5G) {
            tech = '5G';
            value = nr;
        } else {
            return {label: _noSignal(), bars: 0, cross: true};
        }

        if (tech !== this._lastTech)
            this._lastBars = null;
        let bars;
        if (value !== null)
            bars = barsFor(value, THRESHOLDS[tech], this._lastBars);
        else
            bars = Math.min(5, Math.ceil(quality / 20));
        this._lastTech = tech;
        this._lastBars = bars;
        return {label: tech, bars, cross: false, level: value, roaming: reg === REG_ROAMING};
    }

    _update() {
        if (this._destroyed)
            return;
        let s;
        try {
            s = this._override ?? this._compute();
        } catch (e) {
            logError(e, 'cellular@myeos');
            s = {label: _noSignal(), bars: 0, cross: true};
        }
        this._show(s);
    }

    _show(s) {
        const key = `${s.label}|${s.bars}|${s.cross}|${!!s.hideBars}`;
        if (key === this._shownKey)
            return;
        this._shownKey = key;
        this._shown = s;
        this._label.text = s.label;
        this._label.visible = s.label !== '';
        this._bars.visible = !s.hideBars;
        this._bars.setBars(s.bars, s.cross);
        this.accessible_name = s.hideBars ? s.label
            : `${s.label || 'Mobile'}, ${s.bars} of 5 bars`;
    }

    /** for pictures: show a state as given, or null to go back to live */
    setOverride(s) {
        this._override = s;
        this._shownKey = null;
        this._update();
    }

    destroy() {
        this._destroyed = true;
        if (this._poll)
            GLib.source_remove(this._poll);
        if (this._idle)
            GLib.source_remove(this._idle);
        if (this._askTimer)
            GLib.source_remove(this._askTimer);
        Main.sessionMode.disconnectObject(this);
        this._manager?.disconnectObject(this);
        this._manager = null;
        super.destroy();
    }
});

function _noSignal() {
    return 'No signal';
}

export default class CellularExtension extends Extension {
    // A SIM's PIN is digits, so its prompt gets the number pad. gsd-wwan asks
    // through the shell's keyring prompt, whose entry is a password entry, and
    // for one of those the on-screen keyboard shows letters (the owner, 8
    // December 2026: "no pin pad for the sim pin?!"). The prompt is found as
    // it is added to the shell's dialogs, known by its title, and its entries
    // (the PIN, and the second one for a new PIN after a PUK) are marked as
    // holding digits; the keyboard then shows its digits layout. Other
    // keyring prompts keep the letters.
    _simPrompt(dialog) {
        const prompt = dialog?.prompt;
        if (!prompt || !dialog._passwordEntry)
            return;
        const titles = [SIM_PROMPT_TITLE, GLib.dgettext(SIM_PROMPT_DOMAIN, SIM_PROMPT_TITLE)];
        const mark = () => {
            if (!titles.includes(prompt.title))
                return;
            for (const entry of [dialog._passwordEntry, dialog._confirmEntry])
                entry?.clutter_text.set_input_purpose(Clutter.InputContentPurpose.DIGITS);
        };
        // the title comes after the dialog; the prompt goes with its dialog
        prompt.connect('notify::title', mark);
        mark();
    }

    enable() {
        this._indicator = new CellularIndicator();
        this._place();

        // the number pad for the SIM's prompt; whatever goes wrong here, the signal stays in the top bar
        try {
            this._dialogs = Main.layoutManager.modalDialogGroup;
            this._dialogAdded = this._dialogs.connect('child-added', (_group, dialog) => {
                // added while it is still being built: look once it is
                GLib.idle_add(GLib.PRIORITY_DEFAULT, () => {
                    try {
                        this._simPrompt(dialog);
                    } catch (e) {
                        console.warn(`cellular@myeos: the SIM prompt was not given the number pad: ${e.message}`);
                    }
                    return GLib.SOURCE_REMOVE;
                });
            });
        } catch (e) {
            console.warn(`cellular@myeos: no watch for the SIM prompt: ${e.message}`);
            this._dialogAdded = 0;
        }
    }

    /** next to GNOME's network indicator, whose cellular icons it hides */
    _place() {
        const qs = Main.panel.statusArea.quickSettings;
        const net = qs?._network;
        if (!qs?._indicators || !net) {
            // the quick settings are set up asynchronously at start-up
            this._placeTries = (this._placeTries ?? 0) + 1;
            if (this._placeTries < 60) {
                this._placeTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 500, () => {
                    this._placeTimer = 0;
                    if (this._indicator)
                        this._place();
                    return GLib.SOURCE_REMOVE;
                });
            } else if (qs?._indicators) {
                qs._indicators.add_child(this._indicator);
            }
            return;
        }
        qs._indicators.insert_child_above(this._indicator, net);

        this._net = net;
        const proto = Object.getPrototypeOf(net);
        net._updateIcon = function () {
            // early in the session NetworkManager's client is not there yet;
            // the indicator calls this again once it is
            if (!this._client)
                return;
            proto._updateIcon.call(this);
            if (this._primaryIndicatorBinding?.source === this._modemToggle)
                this._primaryIndicator.visible = false;
            if (this._secondaryIndicator)
                this._secondaryIndicator.visible = false;
        };
        net._updateIcon();
    }

    disable() {
        if (this._dialogAdded)
            this._dialogs?.disconnect(this._dialogAdded);
        this._dialogAdded = 0;
        this._dialogs = null;
        if (this._placeTimer)
            GLib.source_remove(this._placeTimer);
        this._placeTimer = 0;
        this._placeTries = 0;
        if (this._net) {
            delete this._net._updateIcon;
            if (this._net._client)
                this._net._updateIcon();
            this._net = null;
        }
        this._indicator?.destroy();
        this._indicator = null;
    }
}
