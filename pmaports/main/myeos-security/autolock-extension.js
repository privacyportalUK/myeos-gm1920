// MyeOS: start locked (autolock@myeos).
//
// With automatic login (myeos-autologin, docs/SECURITY.md) the phone starts straight into the owner's session,
// so the lock screen has to be up before the desktop is ever drawn. GNOME Shell's own way, a runtime flag
// read by ScreenShield.lockIfWasLocked(), acts only at 'startup-complete', after the start-up animation has
// shown the desktop. This extension locks at the first safe point instead: when it is enabled if the shell's
// layout is already prepared, otherwise at 'startup-prepared', before that animation (until then the shell
// blocks all input with a cover). Only when /usr/libexec/myeos/start-locked has set $XDG_RUNTIME_DIR/
// myeos-start-locked for this session, i.e. a session started by automatic login: a session started from
// the login screen is not locked again.
//
// It also leaves $XDG_RUNTIME_DIR/myeos-unlocked-once the first time the lock screen goes away, so that
// auto-reboot only counts after a first unlock, as GrapheneOS does.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const runtimeFile = name => Gio.File.new_for_path(GLib.build_filenamev([GLib.get_user_runtime_dir(), name]));

export default class AutolockExtension extends Extension {
    enable() {
        this._shieldId = Main.screenShield?.connect('locked-changed', () => this._noteUnlock()) ?? 0;
        const flag = runtimeFile('myeos-start-locked');
        if (!flag.query_exists(null))
            return;
        const layout = Main.layoutManager;
        if (layout._startingUp && !layout._coverPane) {
            // Layout not prepared yet: lock as soon as it is, before the start-up animation
            this._layoutId = layout.connect('startup-prepared', () => {
                layout.disconnect(this._layoutId);
                this._layoutId = 0;
                this._lock('startup-prepared');
            });
        } else {
            this._lock(layout._startingUp ? 'enable, during the start-up animation' : 'enable');
        }
    }

    _lock(when) {
        try {
            if (!Main.screenShield.locked)
                Main.screenShield.lock(false);
            runtimeFile('myeos-start-locked').delete(null);
            console.log(`autolock@myeos: locked at ${when}`);
        } catch (e) {
            console.error(`autolock@myeos: could not lock at ${when}: ${e.message}`);
        }
    }

    _noteUnlock() {
        if (!Main.screenShield.locked)
            this._touch('myeos-unlocked-once');
    }

    _touch(name) {
        try {
            runtimeFile(name).replace_contents(new TextEncoder().encode('1\n'), null, false,
                Gio.FileCreateFlags.NONE, null);
        } catch (e) {
            console.error(`autolock@myeos: could not write ${name}: ${e.message}`);
        }
    }

    disable() {
        if (this._layoutId) {
            Main.layoutManager.disconnect(this._layoutId);
            this._layoutId = 0;
        }
        if (this._shieldId) {
            Main.screenShield.disconnect(this._shieldId);
            this._shieldId = 0;
        }
    }
}
