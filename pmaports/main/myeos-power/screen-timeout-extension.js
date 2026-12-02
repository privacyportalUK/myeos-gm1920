// Auto-lock: a quick settings tile to choose how long the screen stays on
// before it turns off and locks, from 30 seconds to never (always on).
//
// It sets org.gnome.desktop.session idle-delay, the same setting as "Blank
// Screen Delay" in Settings, so either place shows the other's choice. A
// choice made here is also written to ~/.config/myeos/screen-timeout, which
// tells Low Power Mode to leave the timeout alone instead of shortening it.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import {QuickMenuToggle, SystemIndicator} from 'resource:///org/gnome/shell/ui/quickSettings.js';

const ICON = 'preferences-desktop-screensaver-symbolic';

// Seconds, and what to call them in the list. 0 is never: the screen stays
// on until the power button is pressed.
const CHOICES = [
    [30, '30 seconds'],
    [60, '1 minute'],
    [120, '2 minutes'],
    [300, '5 minutes'],
    [600, '10 minutes'],
    [1800, '30 minutes'],
    [0, 'Never (screen stays on)'],
];

/**
 * @param {number} seconds
 * @returns {string} the timeout as the tile shows it
 */
function describe(seconds) {
    if (seconds === 0)
        return 'Never';
    if (seconds % 60 === 0)
        return seconds === 60 ? '1 minute' : `${seconds / 60} minutes`;
    return `${seconds} seconds`;
}

const ScreenTimeoutToggle = GObject.registerClass(
class ScreenTimeoutToggle extends QuickMenuToggle {
    _init() {
        super._init({
            title: 'Auto-lock',
            iconName: ICON,
            // Tapping the tile opens the list; it is not an on/off switch
            toggleMode: false,
        });

        this._settings = new Gio.Settings({schema_id: 'org.gnome.desktop.session'});

        this.menu.setHeader(ICON, 'Auto-lock', 'The screen turns off and locks after');
        this._items = new Map();
        for (const [seconds, label] of CHOICES) {
            const item = new PopupMenu.PopupMenuItem(label);
            item.connect('activate', () => this._choose(seconds));
            this._items.set(seconds, item);
            this.menu.addMenuItem(item);
        }

        this.connect('clicked', () => this.menu.open());
        this._settings.connectObject('changed::idle-delay', () => this._sync(), this);
        this._sync();
    }

    _choose(seconds) {
        this._settings.set_uint('idle-delay', seconds);

        // The owner's choice: Low Power Mode is not to shorten it
        try {
            const dir = GLib.build_filenamev([GLib.get_user_config_dir(), 'myeos']);
            GLib.mkdir_with_parents(dir, 0o755);
            GLib.file_set_contents(GLib.build_filenamev([dir, 'screen-timeout']), `${seconds}\n`);
        } catch (e) {
            logError(e, 'screen-timeout: could not record the choice');
        }
    }

    _sync() {
        const seconds = this._settings.get_uint('idle-delay');

        this.subtitle = describe(seconds);
        // Lit while the screen is held on, as it costs battery
        this.checked = seconds === 0;
        for (const [s, item] of this._items) {
            item.setOrnament(s === seconds
                ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
        }
    }
});

const ScreenTimeoutIndicator = GObject.registerClass(
class ScreenTimeoutIndicator extends SystemIndicator {
    _init() {
        super._init();
        this.quickSettingsItems.push(new ScreenTimeoutToggle());
    }
});

export default class ScreenTimeoutExtension extends Extension {
    enable() {
        this._indicator = new ScreenTimeoutIndicator();
        Main.panel.statusArea.quickSettings.addExternalIndicator(this._indicator);
    }

    disable() {
        this._indicator.quickSettingsItems.forEach(item => item.destroy());
        this._indicator.destroy();
        this._indicator = null;
    }
}
