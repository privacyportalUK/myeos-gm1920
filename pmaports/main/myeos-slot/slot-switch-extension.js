// MyeOS Android: a quick settings tile that restarts the phone into the other system on the phone, MyeOS
// Android on slot B. Tapping it opens a short menu; "Restart into MyeOS Android" asks first, then starts
// myeos-switch-slot@b.service (polkit lets the user in front of the phone do that without a password).
// That runs `myeos-slot switch b`: slot B becomes active and the phone restarts.
//
// What the tile shows comes from /run/myeos/slot.state, which myeos-slot writes at every start and change:
// while slot B has nothing installed (it is marked unbootable) the item is off and the tile says so. If the
// switch is refused or fails, myeos-slot adds the reason there and the tile shows it in a notification.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';

import * as Dialog from 'resource:///org/gnome/shell/ui/dialog.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as ModalDialog from 'resource:///org/gnome/shell/ui/modalDialog.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import {QuickMenuToggle, SystemIndicator} from 'resource:///org/gnome/shell/ui/quickSettings.js';

const STATE = '/run/myeos/slot.state';
const ICON = 'phone-symbolic';

const SYSTEMD = 'org.freedesktop.systemd1';
const SYSTEMD_PATH = '/org/freedesktop/systemd1';
const MANAGER = 'org.freedesktop.systemd1.Manager';

/**
 * @returns {object|null} the key=value lines of the state file, or null without one
 */
function readState() {
    try {
        const [, bytes] = GLib.file_get_contents(STATE);
        const state = {};
        for (const line of new TextDecoder().decode(bytes).split('\n')) {
            const i = line.indexOf('=');
            if (i > 0)
                state[line.slice(0, i)] = line.slice(i + 1);
        }
        return state;
    } catch (e) {
        return null;
    }
}

const ConfirmDialog = GObject.registerClass(
class ConfirmDialog extends ModalDialog.ModalDialog {
    _init(onRestart) {
        super._init();
        this.contentLayout.add_child(new Dialog.MessageDialogContent({
            title: 'Restart into MyeOS Android?',
            description: 'Open apps close and the phone restarts into Android. ' +
                'Anything unsaved is lost.',
        }));
        this.addButton({
            label: 'Cancel',
            action: () => this.close(),
            key: Clutter.KEY_Escape,
        });
        this.addButton({
            label: 'Restart',
            action: () => {
                this.close();
                onRestart();
            },
            default: true,
        });
    }
});

const SlotSwitchToggle = GObject.registerClass(
class SlotSwitchToggle extends QuickMenuToggle {
    _init() {
        super._init({
            // "MyeOS Android" does not fit a tile; the menu header says it in full
            title: 'Android',
            iconName: ICON,
            // Tapping the tile opens its menu; it is not an on/off switch
            toggleMode: false,
        });

        this.menu.setHeader(ICON, 'MyeOS Android', 'The other system on this phone');
        this._restartItem = new PopupMenu.PopupMenuItem('Restart into MyeOS Android');
        this._restartItem.connect('activate', () => this._confirm());
        this.menu.addMenuItem(this._restartItem);
        // Why the item is off, when it is
        this._reasonItem = new PopupMenu.PopupMenuItem('', {reactive: false});
        this._reasonItem.label.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        this._reasonItem.label.clutter_text.line_wrap = true;
        this._reasonItem.label.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        this.menu.addMenuItem(this._reasonItem);

        this._restarting = false;
        this.connect('clicked', () => this.menu.open());

        // The state changes at a start and with every slot change: read it when quick settings opens, and
        // when the file changes
        this._monitor = Gio.File.new_for_path(STATE).monitor_file(Gio.FileMonitorFlags.NONE, null);
        this._monitor.connectObject('changed', () => this._sync(), this);
        Main.panel.statusArea.quickSettings.menu.connectObject('open-state-changed', (m, open) => {
            if (open)
                this._sync();
        }, this);
        this._sync();
    }

    _sync() {
        const state = readState();
        this._state = state;
        const can = state?.can_switch === 'yes' && state?.running === 'a';
        this._restartItem.setSensitive(can && !this._restarting);
        if (this._restarting) {
            this.subtitle = 'Restarting…';
            this._reasonItem.visible = false;
        } else if (!state) {
            this.subtitle = 'Unavailable';
            this._reasonItem.label.text = 'The slot state is missing (myeos-slot-boot.service did not run).';
            this._reasonItem.visible = true;
        } else if (!can) {
            // A slot marked unbootable is one with nothing installed (myeos-slot's rule)
            const notInstalled = state.slot_b?.startsWith('unbootable');
            this.subtitle = notInstalled ? 'Not installed' : 'Unavailable';
            this._reasonItem.label.text = notInstalled
                ? 'MyeOS Android is not installed on this phone yet.'
                : `Not available: ${state.reason || 'myeos-slot gave no reason'}.`;
            this._reasonItem.visible = true;
        } else {
            this.subtitle = 'Restart into it';
            this._reasonItem.visible = false;
        }
    }

    _confirm() {
        Main.panel.closeQuickSettings?.();
        Main.panel.statusArea.quickSettings.menu.close();
        new ConfirmDialog(() => this._restart()).open();
    }

    _restart() {
        const unit = `myeos-switch-slot@${this._state?.other ?? 'b'}.service`;
        this._restarting = true;
        this._sync();

        const bus = Gio.DBus.system;
        // The job's end: "done" is followed by the restart; anything else is a refusal or a failure
        this._jobSignal = bus.signal_subscribe(SYSTEMD, MANAGER, 'JobRemoved', SYSTEMD_PATH, null,
            Gio.DBusSignalFlags.NONE, (c, sender, path, iface, signal, params) => {
                const [, , u, result] = params.deepUnpack();
                if (u !== unit)
                    return;
                this._unsubscribe();
                if (result !== 'done')
                    this._failed(readState()?.error ?? `the switch ended with "${result}"`);
            });
        bus.call(SYSTEMD, SYSTEMD_PATH, MANAGER, 'Subscribe', null, null,
            Gio.DBusCallFlags.NONE, -1, null, null);
        bus.call(SYSTEMD, SYSTEMD_PATH, MANAGER, 'StartUnit',
            new GLib.Variant('(ss)', [unit, 'replace']), new GLib.VariantType('(o)'),
            Gio.DBusCallFlags.NONE, -1, null, (c, res) => {
                try {
                    c.call_finish(res);
                } catch (e) {
                    this._unsubscribe();
                    this._failed(Gio.DBusError.strip_remote_error(e) || e.message);
                }
            });
    }

    _unsubscribe() {
        if (this._jobSignal) {
            Gio.DBus.system.signal_unsubscribe(this._jobSignal);
            this._jobSignal = 0;
        }
    }

    _failed(reason) {
        this._restarting = false;
        this._sync();
        Main.notify('Could not restart into MyeOS Android', reason);
    }

    destroy() {
        this._unsubscribe();
        this._monitor?.cancel();
        this._monitor = null;
        super.destroy();
    }
});

const SlotSwitchIndicator = GObject.registerClass(
class SlotSwitchIndicator extends SystemIndicator {
    _init() {
        super._init();
        this.quickSettingsItems.push(new SlotSwitchToggle());
    }
});

export default class SlotSwitchExtension extends Extension {
    enable() {
        this._indicator = new SlotSwitchIndicator();
        Main.panel.statusArea.quickSettings.addExternalIndicator(this._indicator);
    }

    disable() {
        this._indicator.quickSettingsItems.forEach(item => item.destroy());
        this._indicator.destroy();
        this._indicator = null;
    }
}
