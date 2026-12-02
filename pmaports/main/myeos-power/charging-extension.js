// Charging on the lock screen: while the phone charges, a ring with the
// battery level to a tenth of a percent, a bolt, and "Warp charging" while
// the Warp microcontroller is charging it. Plugging a charger in while the
// phone is locked lights the screen for a moment, so it can be seen.
//
// The level comes from the Warp module (myeos_warp), which reads the gauge's
// remaining and full capacity; without the module it is UPower's whole
// percent. Rounded, the tenths are always the percent the top bar shows.

import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Graphene from 'gi://Graphene';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {loadInterfaceXML} from 'resource:///org/gnome/shell/misc/fileUtils.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const DisplayDeviceProxy = Gio.DBusProxy.makeProxyWrapper(
    loadInterfaceXML('org.freedesktop.UPower.Device'));

const WARP = '/sys/module/myeos_warp/parameters';

// UPower device states
const CHARGING = 1;
const FULLY_CHARGED = 4;
const PENDING_CHARGE = 5;

const RING_SIZE = 156;
const BOLT_W = 16;
const BOLT_H = 24;
const UPDATE_S = 2;
const FLOW_MS = 1800;

const MUTED = 'color: rgba(255, 255, 255, 0.72);';

/** @returns {Promise<string|null>} a file's text, read off the main thread */
function readText(path) {
    return new Promise(resolve => {
        Gio.File.new_for_path(path).load_contents_async(null, (file, res) => {
            try {
                const [, bytes] = file.load_contents_finish(res);
                resolve(new TextDecoder().decode(bytes).trim());
            } catch {
                resolve(null);
            }
        });
    });
}

function setColor(cr, color, alpha = 1) {
    cr.setSourceRGBA(color.red / 255, color.green / 255, color.blue / 255,
        alpha * color.alpha / 255);
}

const ChargingView = GObject.registerClass(
class ChargingView extends St.BoxLayout {
    _init(proxy) {
        super._init({
            orientation: Clutter.Orientation.VERTICAL,
            x_align: Clutter.ActorAlign.CENTER,
            style: 'padding: 20px 0 8px 0; spacing: 12px;',
            visible: false,
        });

        this._proxy = proxy;
        this._fraction = 0;
        this._warp = false;
        this._busy = false;

        const ring = new St.Widget({
            layout_manager: new Clutter.BinLayout(),
            width: RING_SIZE,
            height: RING_SIZE,
            x_align: Clutter.ActorAlign.CENTER,
        });

        // The track and the level; the accent colour comes from the theme
        this._ring = new St.DrawingArea({
            style: 'color: -st-accent-color;',
            x_expand: true,
            y_expand: true,
        });
        this._ring.connect('repaint', area => this._drawRing(area));
        ring.add_child(this._ring);

        // A short bright stretch that runs round the ring while Warp charging
        this._flow = new St.DrawingArea({
            x_expand: true,
            y_expand: true,
            visible: false,
            pivot_point: new Graphene.Point({x: 0.5, y: 0.5}),
        });
        this._flow.connect('repaint', area => this._drawFlow(area));
        ring.add_child(this._flow);

        const middle = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
            style: 'spacing: 4px;',
        });
        this._bolt = new St.DrawingArea({
            width: BOLT_W,
            height: BOLT_H,
            x_align: Clutter.ActorAlign.CENTER,
            style: 'color: #ffffff;',
        });
        this._bolt.connect('repaint', area => this._drawBolt(area));
        middle.add_child(this._bolt);

        this._level = new St.Label({
            x_align: Clutter.ActorAlign.CENTER,
            style: 'font-size: 2.4em; font-weight: 600; color: #ffffff; ' +
                'font-feature-settings: "tnum";',
        });
        middle.add_child(this._level);
        ring.add_child(middle);
        this.add_child(ring);

        this._status = new St.Label({
            x_align: Clutter.ActorAlign.CENTER,
            style: `font-size: 1.05em; font-weight: 600; ${MUTED}`,
        });
        this.add_child(this._status);

        this._proxy.connectObject('g-properties-changed', () => this._update(), this);
        this.connect('notify::mapped', () => this._onMapped());
        this.connect('destroy', () => this._stop());
        this._update();
    }

    _onMapped() {
        if (this.mapped && !this._timerId) {
            this._timerId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, UPDATE_S, () => {
                this._update();
                return GLib.SOURCE_CONTINUE;
            });
            this._update();
        } else if (!this.mapped) {
            this._stop();
        }
        this._syncFlow();
    }

    _stop() {
        if (this._timerId) {
            GLib.source_remove(this._timerId);
            this._timerId = 0;
        }
        this._flow.remove_all_transitions();
    }

    async _update() {
        const state = this._proxy.State;
        const charging = [CHARGING, FULLY_CHARGED, PENDING_CHARGE].includes(state);

        this.visible = charging;
        if (!charging || this._busy)
            return;

        this._busy = true;
        const [tenths, warpState] = await Promise.all([
            readText(`${WARP}/soc_tenths`), readText(`${WARP}/state`)]);
        this._busy = false;
        if (!this.get_stage())
            return;

        // Never disagree with the whole percent the rest of the shell shows:
        // the gauge rounds, so 30.5 to 31.4 is "31 %"
        const whole = Math.round(this._proxy.Percentage);
        let level = tenths ? parseInt(tenths) / 10 : whole;
        if (!(Math.round(level) === whole))
            level = whole;
        if (state === FULLY_CHARGED)
            level = 100;
        // The gauge's figure wobbles by a tenth or two with the load: while
        // charging, the level shown only goes up
        if (this._shown !== undefined && level < this._shown && Math.round(this._shown) === whole)
            level = this._shown;
        this._shown = level;

        this._warp = state !== FULLY_CHARGED && (warpState ?? '').startsWith('Warp charging');
        this._fraction = level / 100;

        const text = level >= 100 ? '100' : level.toFixed(1);
        this._level.clutter_text.set_markup(
            `${text}<span size="55%" weight="500">%</span>`);
        this._status.text = state === FULLY_CHARGED ? 'Charged'
            : this._warp ? 'Warp charging' : 'Charging';
        this._status.style = this._warp
            ? 'font-size: 1.05em; font-weight: 600; color: -st-accent-color;'
            : `font-size: 1.05em; font-weight: 600; ${MUTED}`;
        this._bolt.style = this._warp ? 'color: -st-accent-color;' : 'color: #ffffff;';

        this._ring.queue_repaint();
        this._bolt.queue_repaint();
        this._syncFlow();
    }

    _syncFlow() {
        const flowing = this._warp && this.mapped && St.Settings.get().enable_animations;

        if (flowing && !this._flow.visible) {
            this._flow.show();
            this._flow.rotation_angle_z = 0;
            this._flow.ease({
                rotation_angle_z: 360,
                duration: FLOW_MS,
                mode: Clutter.AnimationMode.LINEAR,
                repeatCount: -1,
            });
        } else if (!flowing && this._flow.visible) {
            this._flow.remove_all_transitions();
            this._flow.hide();
        }
    }

    _geometry(area) {
        const [w, h] = area.get_surface_size();
        const width = Math.max(2, Math.round(w * 0.055));
        return {cx: w / 2, cy: h / 2, r: (Math.min(w, h) - width) / 2, width};
    }

    _drawRing(area) {
        const cr = area.get_context();
        const {cx, cy, r, width} = this._geometry(area);
        const accent = area.get_theme_node().get_foreground_color();

        cr.setLineWidth(width);
        cr.setLineCap(Cairo.LineCap.ROUND);
        cr.setSourceRGBA(1, 1, 1, 0.14);
        cr.arc(cx, cy, r, 0, 2 * Math.PI);
        cr.stroke();

        if (this._fraction > 0) {
            setColor(cr, accent);
            cr.arc(cx, cy, r, -Math.PI / 2, -Math.PI / 2 + 2 * Math.PI * Math.min(1, this._fraction));
            cr.stroke();
        }
        cr.$dispose();
    }

    _drawFlow(area) {
        const cr = area.get_context();
        const {cx, cy, r, width} = this._geometry(area);
        const steps = 16;
        const span = Math.PI / 3;
        const step = span / steps;

        // A tail that fades in towards a rounded head
        cr.setLineWidth(width);
        cr.setLineCap(Cairo.LineCap.BUTT);
        for (let i = 0; i < steps; i++) {
            const a0 = -Math.PI / 2 + step * i;
            cr.setSourceRGBA(1, 1, 1, 0.7 * ((i + 1) / steps) ** 2);
            cr.arc(cx, cy, r, a0, a0 + step * 1.05);
            cr.stroke();
        }
        cr.setLineCap(Cairo.LineCap.ROUND);
        cr.setSourceRGBA(1, 1, 1, 0.7);
        cr.arc(cx, cy, r, -Math.PI / 2 + span - 0.001, -Math.PI / 2 + span);
        cr.stroke();
        cr.$dispose();
    }

    _drawBolt(area) {
        const cr = area.get_context();
        const [w, h] = area.get_surface_size();
        const color = area.get_theme_node().get_foreground_color();
        // A plain lightning bolt, drawn on a 16 by 24 grid
        const points = [[10, 0], [1, 14], [7, 14], [5, 24], [15, 9], [9, 9], [11, 0]];

        cr.scale(w / 16, h / 24);
        cr.moveTo(...points[0]);
        for (const p of points.slice(1))
            cr.lineTo(...p);
        cr.closePath();
        setColor(cr, color);
        cr.fill();
        cr.$dispose();
    }
});

export default class ChargingExtension extends Extension {
    enable() {
        this._state = null;
        this._proxy = new DisplayDeviceProxy(Gio.DBus.system,
            'org.freedesktop.UPower', '/org/freedesktop/UPower/devices/DisplayDevice',
            (proxy, error) => {
                if (error) {
                    console.error(`charging: no UPower: ${error.message}`);
                    return;
                }
                this._state = proxy.State;
                proxy.connectObject('g-properties-changed', () => this._onPower(), this);
                this._attach();
            });
        Main.screenShield.connectObject(
            'locked-changed', () => this._attach(),
            'active-changed', () => this._attach(), this);
    }

    disable() {
        Main.screenShield.disconnectObject(this);
        this._proxy?.disconnectObject(this);
        this._view?.destroy();
        this._view = null;
        this._proxy = null;
    }

    // The lock screen is made each time the phone locks: put the view in it
    _attach() {
        const dialog = Main.screenShield._dialog;
        const box = dialog?._clockNotificationsBox;

        if (!box || !this._proxy?.get_name_owner())
            return;
        if (this._view && this._view.get_parent() === box)
            return;

        this._view?.destroy();
        const view = new ChargingView(this._proxy);
        if (dialog._clock?.get_parent() === box)
            box.insert_child_above(view, dialog._clock);
        else
            box.insert_child_at_index(view, 0);
        view.connect('destroy', () => {
            if (this._view === view)
                this._view = null;
        });
        this._view = view;
    }

    // A charger plugged in while locked: light the screen to show it
    _onPower() {
        const state = this._proxy.State;
        const was = this._state;

        this._state = state;
        if (was === state || ![CHARGING, PENDING_CHARGE].includes(state) ||
            [CHARGING, PENDING_CHARGE, FULLY_CHARGED].includes(was))
            return;
        if (Main.screenShield.locked && Main.screenShield._dialog) {
            this._attach();
            Main.screenShield._dialog.emit('wake-up-screen');
        }
    }
}
