// Timing probe for the real GNOME Shell session: how long app launches take
// and how smoothly the shell draws meanwhile. For measuring only; not part
// of any package.
//
// It is loaded for a while into a shell extension the running session
// already knows (cellular@myeos), because GNOME Shell takes up new
// extensions only at login; perf-probe.sh does that and puts the extension
// back afterwards. It watches $XDG_RUNTIME_DIR/myeos-perf/cmd and runs what
// is written there, one command per write:
//
//   launch DESKTOP-ID   the text launcher's way: overview up, open a new
//                       window, wait for it, activate it (which hides the
//                       overview). Logs, in ms from the request: window
//                       created, matched to the app, first frame, overview
//                       hidden; and the frames drawn from the request to
//                       0.5 s after that.
//   overview            show the overview and log its frames
//   close DESKTOP-ID    close the app's windows
//
// From its start it also logs the shell's frames every 10 s for 3 minutes
// (the minutes after a login). Results go to $XDG_RUNTIME_DIR/myeos-perf/log,
// one JSON object a line.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const DIR = `${GLib.get_user_runtime_dir()}/myeos-perf`;
const now = () => GLib.get_monotonic_time() / 1000;

let monitor = null;
let frames = null;          // frame times while recording
let paintId = 0;

function write(obj) {
    const f = Gio.File.new_for_path(`${DIR}/log`);
    const out = f.append_to(Gio.FileCreateFlags.NONE, null);
    out.write_all(new TextEncoder().encode(`${JSON.stringify(obj)}\n`), null);
    out.close(null);
}

function startFrames() {
    frames = [];
    paintId = global.stage.connect('after-paint', () => frames?.push(now()));
}

function stopFrames(t0) {
    if (paintId)
        global.stage.disconnect(paintId);
    paintId = 0;
    const f = frames ?? [];
    frames = null;
    const gaps = [];
    for (let i = 1; i < f.length; i++)
        gaps.push(f[i] - f[i - 1]);
    gaps.sort((a, b) => a - b);
    const pct = q => gaps.length ? Math.round(gaps[Math.min(gaps.length - 1, Math.floor(q * gaps.length))]) : null;
    return {
        frames: f.length,
        span_ms: f.length ? Math.round(f.at(-1) - t0) : 0,
        gap_median_ms: pct(0.5),
        gap_p95_ms: pct(0.95),
        gap_max_ms: gaps.length ? Math.round(gaps.at(-1)) : null,
        gaps_over_25ms: gaps.filter(g => g > 25).length,
    };
}

function launch(id) {
    const app = Shell.AppSystem.get_default().lookup_app(id);
    if (!app) {
        write({cmd: 'launch', id, error: 'no such app'});
        return;
    }
    const finish = (T, reason) => {
        if (T.done)
            return;
        T.done = true;
        global.display.disconnect(T.c1);
        app.disconnect(T.c2);
        Main.overview.disconnect(T.c3);
        GLib.source_remove(T.timeout);
        const stats = stopFrames(T.t0);
        write({cmd: 'launch', id, reason, created: T.created, matched: T.matched,
            first_frame: T.firstFrame, overview_hidden: T.hidden, ...stats});
    };
    const start = () => {
        const T = {t0: now()};
        const rel = () => Math.round(now() - T.t0);
        startFrames();
        T.c1 = global.display.connect('window-created', (d, w) => {
            if (T.created !== undefined)
                return;
            T.created = rel();
            const actor = w.get_compositor_private();
            actor?.connect('first-frame', () => {
                if (T.firstFrame === undefined)
                    T.firstFrame = rel();
            });
        });
        T.c2 = app.connect('windows-changed', () => {
            if (T.matched === undefined && app.get_n_windows() > 0) {
                T.matched = rel();
                // what the text launcher does once the window exists
                Main.activateWindow(app.get_windows()[0]);
            }
        });
        T.c3 = Main.overview.connect('hidden', () => {
            if (T.hidden !== undefined)
                return;
            T.hidden = rel();
            GLib.timeout_add(GLib.PRIORITY_DEFAULT, 500, () => {
                finish(T, 'done');
                return GLib.SOURCE_REMOVE;
            });
        });
        T.timeout = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 15000, () => {
            finish(T, 'timeout');
            return GLib.SOURCE_REMOVE;
        });
        app.open_new_window(-1);
    };
    if (Main.overview.visible) {
        start();
    } else {
        const id2 = Main.overview.connect('shown', () => {
            Main.overview.disconnect(id2);
            GLib.timeout_add(GLib.PRIORITY_DEFAULT, 300, () => {
                start();
                return GLib.SOURCE_REMOVE;
            });
        });
        Main.overview.show();
    }
}

function overview() {
    if (Main.overview.visible)
        Main.overview.hide();
    GLib.timeout_add(GLib.PRIORITY_DEFAULT, 800, () => {
        const t0 = now();
        startFrames();
        const id = Main.overview.connect('shown', () => {
            Main.overview.disconnect(id);
            const shown = Math.round(now() - t0);
            GLib.timeout_add(GLib.PRIORITY_DEFAULT, 300, () => {
                write({cmd: 'overview', shown, ...stopFrames(t0)});
                return GLib.SOURCE_REMOVE;
            });
        });
        Main.overview.show();
        return GLib.SOURCE_REMOVE;
    });
}

function close(id) {
    const app = Shell.AppSystem.get_default().lookup_app(id);
    app?.get_windows().forEach(w => w.delete(global.get_current_time()));
    write({cmd: 'close', id, windows: app?.get_n_windows() ?? 0});
}

function run(line) {
    const [cmd, arg] = line.trim().split(/\s+/);
    try {
        if (cmd === 'launch')
            launch(arg);
        else if (cmd === 'overview')
            overview();
        else if (cmd === 'close')
            close(arg);
    } catch (e) {
        write({cmd, arg, error: String(e)});
    }
}

// After a login: every 10 s for 3 minutes, the frames the shell drew, how
// many came late (more than 25 ms after the one before, while drawing), the
// longest stall and the load, so the minutes after unlocking can be judged
let afuTimer = 0;
let afuId = 0;
function afu() {
    const t0 = now();
    let last = null, n = 0, late = 0, worst = 0, windows = 0;
    afuId = global.stage.connect('after-paint', () => {
        const t = now();
        if (last !== null) {
            const g = t - last;
            // a gap over 100 ms is the shell resting, not a stutter
            if (g > 25 && g < 100)
                late++;
            if (g < 100)
                worst = Math.max(worst, g);
        }
        last = t;
        n++;
    });
    afuTimer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 10, () => {
        const load = new TextDecoder().decode(GLib.file_get_contents('/proc/loadavg')[1]).split(' ')[0];
        write({afu_s: Math.round((now() - t0) / 1000), frames: n, late_frames: late,
            worst_ms: Math.round(worst), load1: Number(load), locked: Main.sessionMode.isLocked});
        n = 0; late = 0; worst = 0; last = null;
        if (++windows >= 18) {
            global.stage.disconnect(afuId);
            afuId = 0;
            afuTimer = 0;
            return GLib.SOURCE_REMOVE;
        }
        return GLib.SOURCE_CONTINUE;
    });
}

export function start() {
    GLib.mkdir_with_parents(DIR, 0o700);
    afu();
    const cmdFile = Gio.File.new_for_path(`${DIR}/cmd`);
    monitor = cmdFile.monitor_file(Gio.FileMonitorFlags.NONE, null);
    monitor.connect('changed', (m, file, other, event) => {
        if (event !== Gio.FileMonitorEvent.CHANGES_DONE_HINT)
            return;
        try {
            const [, bytes] = cmdFile.load_contents(null);
            const text = new TextDecoder().decode(bytes).trim();
            if (text)
                run(text);
        } catch (e) {
            write({error: String(e)});
        }
    });
    write({probe: 'started', at: Math.round(now())});
}

export function stop() {
    if (afuTimer)
        GLib.source_remove(afuTimer);
    afuTimer = 0;
    if (afuId)
        global.stage.disconnect(afuId);
    afuId = 0;
    monitor?.cancel();
    monitor = null;
    if (paintId)
        global.stage.disconnect(paintId);
    paintId = 0;
}
