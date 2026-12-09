// The screen during a call.
//
// The shell turns the screen off and locks after a while without a touch
// (ten seconds on the lock screen), and it knew nothing of calls: a call on
// the loudspeaker went dark and locked while it was still up, and at the ear
// the screen stayed on under the cheek. The owner, 8 December 2026: "phone
// doesn't stay always on when in speakerphone mode", "screen should dim when
// placed near an ear", the screen "can dim if not tapped". So, while a call
// rings, is being made or is up:
//
//   - the screen does not turn off or lock for want of a touch, and the
//     phone does not sleep. It may dim, as always; a tap brings it back.
//   - at the ear the screen is off: while a call is being made or is up, the
//     phone's tilt is watched, and the screen goes off while the phone is
//     held upright as at an ear and comes back when it is leant back to be
//     looked at or laid down. Off, the screen takes no touch.
//   - on the loudspeaker the tilt is not watched: the screen stays on
//     however the phone is held.
//   - the power button still does what the owner asks: it turns the screen
//     off (and the tilt then leaves it off), and at the ear it turns it on
//     (and the tilt leaves it on until the phone has been taken away).
//
// Which of these holds is worked out in logic.js, from plain values, and
// checked by test-call-screen.js. This file gathers the values and acts:
//
//   calls     ModemManager, on the system bus: each modem's calls and their
//             states (ringing in, dialling, ringing out, up, held, waiting)
//   speaker   MyeOS's call-audio on the session bus (SpeakerState), which
//             the Calls app's speaker button switches
//   the ear   ear-watch, MyeOS's, started only while it is wanted: it reads
//             the sensor hub's gravity and says "near" or "far". The
//             proximity sensor and the touchscreen cannot tell an ear on
//             this phone in MyeOS Linux (docs/CALLS.md, "The screen at the
//             ear"), and iio-sensor-proxy's ProximityNear is always false.
//   screen    the shell's own power manager (Main.powerManager): its timers
//             ask it for an action, and the ones that come from a timer are
//             held back while a call is up and asked for again after; the
//             screen is turned off and on with the functions it uses itself
//             when a notification lights the lock screen.
//
// The power manager's functions used here are not a public interface. Every
// use is checked for first; without them this does nothing and says so.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

import {decide} from './logic.js';

const MM_NAME = 'org.freedesktop.ModemManager1';
const MM_PATH = '/org/freedesktop/ModemManager1';
const IFACE_VOICE = 'org.freedesktop.ModemManager1.Modem.Voice';
const IFACE_CALL = 'org.freedesktop.ModemManager1.Call';
const AUDIO_NAME = 'org.mobian_project.CallAudio';
const AUDIO_PATH = '/org/mobian_project/CallAudio';
const EAR_WATCH = '/usr/libexec/myeos/ear-watch';

// what the shell's timers ask for that waits while a call is up ('dim' does not)
const HELD_ACTIONS = ['idle-blank', 'suspend', 'hibernate', 'shutdown', 'logout'];
// the screen comes back this long after the phone has left the ear: none, as
// ear-watch holds each answer for a while before it says it
const FAR_MS = 0;
// a watch that ended while it was wanted is started again after this
const EAR_RETRY_S = 5;
// as the shell: off again this long after a notification lit the lock screen
const LOCKED_ON_MS = 10 * 1000;

// log(), which the other MyeOS extensions use: nothing this said with the
// console's functions was found in the journal
function say(text) {
    log(`call-screen@myeos: ${text}`);
}

export default class CallScreenExtension extends Extension {
    enable() {
        this._cancel = new Gio.Cancellable();
        this._calls = new Map();     // call path: {modem, state, proxy, ids}
        this._voices = new Map();    // modem path: {voice, id}
        this._speaker = false;
        this._near = false;
        this._woken = false;
        this._blanked = false;
        this._inCall = false;
        this._watching = false;
        this._claimed = false;
        this._offByUs = false;
        this._held = false;

        if (!this._patch())
            return;
        say('watching for calls');
        this._watchModems();
        this._watchSpeaker();
    }

    // --- the shell's power manager -------------------------------------

    _patch() {
        const pm = Main.powerManager;
        if (!pm || typeof pm._doSystemAction !== 'function' || typeof pm._turnOffScreen !== 'function' ||
            typeof pm._turnOnScreen !== 'function' || typeof pm.powerButtonEvent !== 'function' ||
            !pm._displayConfigProxy) {
            say('this shell\'s power manager is not the one this was written for; doing nothing');
            return false;
        }
        this._pm = pm;
        const self = this;

        this._origAction = pm._doSystemAction;
        pm._doSystemAction = function (action, reason, ...rest) {
            if (self._inCall) {
                if (HELD_ACTIONS.includes(action) && `${reason}`.includes('idle watch')) {
                    self._held = true;
                    say(`a call is up: no '${action}' for want of a touch`);
                    return Promise.resolve();
                }
                if (action === 'blank') {
                    // the owner's power button: the sensor leaves the screen off
                    self._blanked = true;
                    self._offByUs = false;
                    self._later(() => self._sync());
                }
            }
            return self._origAction.call(this, action, reason, ...rest);
        };

        this._origPower = pm.powerButtonEvent;
        pm.powerButtonEvent = function (event) {
            if (self._offByUs) {
                // off at the ear, and the owner wants the screen: on, and the
                // sensor leaves it on until the phone has been taken away
                if (event.type() === Clutter.EventType.KEY_PRESS) {
                    self._woken = true;
                    self._sync();
                }
                return Promise.resolve();
            }
            return self._origPower.call(this, event);
        };

        this._dpmsId = pm._displayConfigProxy.connect('g-properties-changed', () => {
            // the owner switched the screen on again after switching it off
            if (this._blanked && !this._turningOn && pm._displayConfigProxy.PowerSaveMode === 0) {
                this._blanked = false;
                this._sync();
            }
        });
        return true;
    }

    _unpatch() {
        const pm = this._pm;
        if (!pm)
            return;
        // the two were put on the object itself, over its class's own
        if (this._origAction)
            delete pm._doSystemAction;
        if (this._origPower)
            delete pm.powerButtonEvent;
        if (this._dpmsId)
            pm._displayConfigProxy.disconnect(this._dpmsId);
        this._origAction = this._origPower = null;
        this._dpmsId = 0;
    }

    _later(fn) {
        GLib.idle_add(GLib.PRIORITY_DEFAULT, () => {
            if (this._pm)
                fn();
            return GLib.SOURCE_REMOVE;
        });
    }

    // --- what is so, and what follows ------------------------------------

    _sync() {
        if (!this._pm)
            return;
        const d = decide({
            states: [...this._calls.values()].map(c => c.state),
            speaker: this._speaker,
            near: this._near,
            woken: this._woken,
            blanked: this._blanked,
        });
        if (d.inCall !== this._inCall) {
            this._inCall = d.inCall;
            if (d.inCall)
                this._callBegan();
            else
                this._callEnded();
        }
        if (d.watch !== this._watching) {
            this._watching = d.watch;
            this._claim(d.watch);
        }
        if (d.off && !this._offByUs)
            this._screenOff();
        else if (!d.off && this._offByUs)
            this._screenOn();
    }

    _callBegan() {
        say('a call: the screen stays on until it is over (it may dim), and goes off at the ear');
        this._keep();
        this._keepId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 2, () => {
            this._keep();
            return GLib.SOURCE_CONTINUE;
        });
    }

    // On the lock screen the shell lights the screen for a notification and
    // turns it off 10 s later with a timer of its own, which no action goes
    // through. A call shows that way, so the timer is taken away while the
    // call is up; _callEnded sets it again.
    _keep() {
        const pm = this._pm;
        if (pm?._screenOnForNotificationTimeout) {
            GLib.source_remove(pm._screenOnForNotificationTimeout);
            delete pm._screenOnForNotificationTimeout;
        }
    }

    _callEnded() {
        say('the call is over');
        if (this._keepId)
            GLib.source_remove(this._keepId);
        this._keepId = 0;
        this._woken = false;
        this._blanked = false;
        // after _sync has let the sensor go and lit the screen
        this._endId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 500, () => {
            this._endId = 0;
            const pm = this._pm;
            if (!pm || this._inCall)
                return GLib.SOURCE_REMOVE;
            const locked = pm._isInAction === 'blank' || pm._isInAction === 'idle-blank';
            if (locked && pm._displayConfigProxy.PowerSaveMode === 0 && !pm._screenOnForNotificationTimeout) {
                // locked, and lit for the call: off again as after a notification
                pm._screenOnForNotificationTimeout = GLib.timeout_add(GLib.PRIORITY_DEFAULT, LOCKED_ON_MS, () => {
                    delete pm._screenOnForNotificationTimeout;
                    pm._turnOffScreen(500).catch(e => say(`${e.message}`));
                    return GLib.SOURCE_REMOVE;
                });
            }
            if (this._held) {
                // what a timer asked for during the call: the timers are set
                // afresh, and one whose time has passed fires at once
                this._held = false;
                pm._updateScreensaverIdleWatch?.();
                pm._updatePowersaveIdleWatch?.();
            }
            return GLib.SOURCE_REMOVE;
        });
    }

    _screenOff() {
        const pm = this._pm;
        // off already: the owner's doing or the lock's, and theirs to undo
        if (pm._displayConfigProxy.PowerSaveMode !== 0)
            return;
        this._offByUs = true;
        say('at the ear: screen off');
        pm._turnOffScreen(150).catch(e => say(`${e.message}`));
    }

    _screenOn() {
        const pm = this._pm;
        this._offByUs = false;
        say('screen on again');
        this._turningOn = true;
        pm._turnOnScreen()
            .catch(e => say(`${e.message}`))
            .finally(() => (this._turningOn = false));
    }

    // --- calls: ModemManager ---------------------------------------------

    _watchModems() {
        Gio.DBusObjectManagerClient.new_for_bus(Gio.BusType.SYSTEM, Gio.DBusObjectManagerClientFlags.NONE,
            MM_NAME, MM_PATH, null, this._cancel, (_source, res) => {
                try {
                    this._manager = Gio.DBusObjectManagerClient.new_for_bus_finish(res);
                } catch (e) {
                    if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                        say(`no ModemManager: ${e.message}`);
                    return;
                }
                this._managerIds = [
                    this._manager.connect('object-added', (_m, obj) => this._modemAdded(obj)),
                    this._manager.connect('interface-added', (_m, obj) => this._modemAdded(obj)),
                    this._manager.connect('object-removed', (_m, obj) => this._modemRemoved(obj.get_object_path())),
                    // a modem whose SIM waits for its PIN has no calls yet; they come with a
                    // change of its state, and at the first start with a locked SIM nothing
                    // told this of them (8 December 2026: a call went unseen)
                    this._manager.connect('interface-proxy-properties-changed', (_m, obj) => this._modemAdded(obj)),
                    this._manager.connect('notify::name-owner', () => {
                        if (!this._manager.name_owner) {
                            for (const path of [...this._voices.keys()])
                                this._modemRemoved(path);
                        }
                    }),
                ];
                for (const obj of this._manager.get_objects())
                    this._modemAdded(obj);
                // and looked for now and then, for as long as none is known
                this._modemId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 15, () => {
                    if (this._manager && this._voices.size === 0) {
                        for (const obj of this._manager.get_objects())
                            this._modemAdded(obj);
                    }
                    return GLib.SOURCE_CONTINUE;
                });
            });
    }

    _modemAdded(obj) {
        const modem = obj.get_object_path();
        if (this._voices.has(modem))
            return;
        const voice = obj.get_interface(IFACE_VOICE);
        if (!voice)
            return;
        const id = voice.connect('g-signal', (_proxy, _sender, signal, params) => {
            const [call] = params.deepUnpack();
            if (signal === 'CallAdded')
                this._callAdded(modem, call);
            else if (signal === 'CallDeleted')
                this._callRemoved(call);
        });
        this._voices.set(modem, {voice, id});
        say('a modem that can do calls');
        // the calls it has already
        voice.call('ListCalls', null, Gio.DBusCallFlags.NONE, -1, this._cancel, (proxy, res) => {
            try {
                const [calls] = proxy.call_finish(res).deepUnpack();
                for (const call of calls)
                    this._callAdded(modem, call);
            } catch (e) {
                if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    say(`the modem's calls could not be listed: ${e.message}`);
            }
        });
    }

    _modemRemoved(modem) {
        const entry = this._voices.get(modem);
        if (!entry)
            return;
        entry.voice.disconnect(entry.id);
        this._voices.delete(modem);
        for (const [path, call] of [...this._calls])
            if (call.modem === modem)
                this._callRemoved(path);
    }

    _callAdded(modem, path) {
        if (this._calls.has(path))
            return;
        const entry = {modem, state: 0, proxy: null, ids: []};
        this._calls.set(path, entry);
        Gio.DBusProxy.new_for_bus(Gio.BusType.SYSTEM, Gio.DBusProxyFlags.NONE, null,
            MM_NAME, path, IFACE_CALL, this._cancel, (_source, res) => {
                let proxy;
                try {
                    proxy = Gio.DBusProxy.new_for_bus_finish(res);
                } catch (e) {
                    this._calls.delete(path);
                    return;
                }
                // deleted while the proxy was made
                if (this._calls.get(path) !== entry)
                    return;
                entry.proxy = proxy;
                const read = () => {
                    const state = proxy.get_cached_property('State');
                    entry.state = state ? state.unpack() : 0;
                    say(`a call in state ${entry.state}`);
                    this._sync();
                };
                entry.ids.push(proxy.connect('g-properties-changed', read));
                entry.ids.push(proxy.connect('g-signal', (_p, _sender, signal, params) => {
                    if (signal !== 'StateChanged')
                        return;
                    entry.state = params.deepUnpack()[1];
                    say(`the call is now in state ${entry.state}`);
                    this._sync();
                }));
                read();
            });
    }

    _callRemoved(path) {
        const entry = this._calls.get(path);
        if (!entry)
            return;
        for (const id of entry.ids)
            entry.proxy?.disconnect(id);
        this._calls.delete(path);
        this._sync();
    }

    // --- the loudspeaker: MyeOS's call-audio -----------------------------

    _watchSpeaker() {
        // not started for this: it comes when the Calls app first asks for it
        Gio.DBusProxy.new_for_bus(Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_AUTO_START, null,
            AUDIO_NAME, AUDIO_PATH, AUDIO_NAME, this._cancel, (_source, res) => {
                try {
                    this._audio = Gio.DBusProxy.new_for_bus_finish(res);
                } catch (e) {
                    return;
                }
                const read = () => {
                    const state = this._audio.get_cached_property('SpeakerState');
                    const speaker = !!(state && state.unpack());
                    if (speaker !== this._speaker)
                        say(speaker ? 'on the loudspeaker' : 'off the loudspeaker');
                    this._speaker = speaker;
                    this._sync();
                };
                this._audioIds = [
                    this._audio.connect('g-properties-changed', read),
                    this._audio.connect('notify::g-name-owner', read),
                ];
                read();
            });
    }

    // --- at the ear: ear-watch, from the phone's tilt ---------------------

    _nearNow(near) {
        if (!this._watching || !this._claimed)
            return;
        if (this._farId) {
            GLib.source_remove(this._farId);
            this._farId = 0;
        }
        if (near) {
            if (!this._near) {
                this._near = true;
                say('at the ear');
                this._sync();
            }
            return;
        }
        if (!this._near)
            return;
        this._farId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, FAR_MS, () => {
            this._farId = 0;
            this._near = false;
            this._woken = false;
            say('away from the ear');
            this._sync();
            return GLib.SOURCE_REMOVE;
        });
    }

    _claim(want) {
        if (!want) {
            for (const id of [this._farId, this._retryId]) {
                if (id)
                    GLib.source_remove(id);
            }
            this._farId = this._retryId = 0;
            this._near = false;
            this._woken = false;
            if (this._ear) {
                const ear = this._ear;
                this._ear = null;
                this._claimed = false;
                say('the tilt is no longer watched');
                ear.force_exit();
            }
            return;
        }
        if (this._ear)
            return;
        let ear;
        try {
            ear = Gio.Subprocess.new([EAR_WATCH], Gio.SubprocessFlags.STDOUT_PIPE);
        } catch (e) {
            say(`the tilt cannot be watched: ${e.message}`);
            return;
        }
        this._ear = ear;
        this._claimed = true;
        say('the tilt is watched, for the ear');
        const lines = new Gio.DataInputStream({base_stream: ear.get_stdout_pipe(), close_base_stream: true});
        const next = () => {
            lines.read_line_async(GLib.PRIORITY_DEFAULT, null, (stream, res) => {
                let line = null;
                try {
                    [line] = stream.read_line_finish_utf8(res);
                } catch (e) {
                    // read as its end
                }
                // let go meanwhile, or another one started
                if (this._ear !== ear)
                    return;
                if (line === null) {
                    this._earEnded();
                    return;
                }
                if (line === 'near' || line === 'far')
                    this._nearNow(line === 'near');
                next();
            });
        };
        next();
    }

    // ear-watch ended while it was wanted: the screen is not left off, and it
    // is started again in a while
    _earEnded() {
        this._ear = null;
        this._claimed = false;
        say(`the tilt watch ended; again in ${EAR_RETRY_S} s`);
        if (this._farId) {
            GLib.source_remove(this._farId);
            this._farId = 0;
        }
        if (this._near) {
            this._near = false;
            this._woken = false;
            this._sync();
        }
        this._retryId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, EAR_RETRY_S, () => {
            this._retryId = 0;
            if (this._watching)
                this._claim(true);
            return GLib.SOURCE_REMOVE;
        });
    }

    disable() {
        this._cancel?.cancel();
        for (const id of [this._keepId, this._endId, this._modemId]) {
            if (id)
                GLib.source_remove(id);
        }
        this._keepId = this._endId = this._modemId = 0;

        const lit = this._offByUs;
        this._claim(false);
        this._watching = false;

        if (this._audio) {
            for (const id of this._audioIds ?? [])
                this._audio.disconnect(id);
        }
        this._audio = null;

        for (const path of [...this._calls.keys()]) {
            const entry = this._calls.get(path);
            for (const id of entry.ids)
                entry.proxy?.disconnect(id);
        }
        this._calls.clear();
        for (const {voice, id} of this._voices.values())
            voice.disconnect(id);
        this._voices.clear();
        if (this._manager) {
            for (const id of this._managerIds ?? [])
                this._manager.disconnect(id);
        }
        this._manager = null;

        // a screen this turned off is not left off
        if (lit && this._pm) {
            this._offByUs = false;
            this._pm._turnOnScreen().catch(() => {});
        }
        this._unpatch();
        this._pm = null;
        this._inCall = false;
        this._cancel = null;
    }
}
