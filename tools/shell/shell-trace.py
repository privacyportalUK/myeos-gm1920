#!/usr/bin/env python3
"""MyeOS: an overlay of GNOME Shell's JavaScript that logs "myeos-t <monotonic s> <what>" in the journal at
the shell's start-up steps, so its start can be timed without a profiler (GJS here has none). Reads the
shell's own files from SRC (extract-js.py), writes changed copies of four of them to DST. Also logs, until
3 s after startup-complete: the main loop standing still for more than 50 ms (a heartbeat), idle and
timeout callbacks over 30 ms, signal handlers over 20 ms and D-Bus replies over 20 ms (with where they
were connected), and synchronous D-Bus calls and GIO file calls that take long. Written for
gnome-shell-mobile 48 (5 December 2026); each edit asserts its anchor, so a different shell stops it.

    python3 shell-trace.py SRC DST
    then Environment=G_RESOURCE_OVERLAYS=/org/gnome/shell=DST/org/gnome/shell for the session's shell:
    see README.md."""
import os
import re
import sys

SRC, DST = sys.argv[1], sys.argv[2]
UI = "org/gnome/shell/ui"


def edit(name, fn):
    s = open(os.path.join(SRC, UI, name)).read()
    t = fn(s)
    assert t != s, name
    os.makedirs(os.path.join(DST, UI), exist_ok=True)
    open(os.path.join(DST, UI, name), "w").write(t)


def once(s, old, new):
    assert s.count(old) == 1, old
    return s.replace(old, new)


T = "globalThis.__myeosT?.(%r);"


def init_js(s):
    s = once(s, "import Gio from 'gi://Gio';\n", "import Gio from 'gi://Gio';\nimport GObject from 'gi://GObject';\n")
    return once(s, "import './environment.js';",
                "import './environment.js';\n"
                "globalThis.__myeosT = l => console.log(`myeos-t ${(GLib.get_monotonic_time() / 1e6).toFixed(3)} ${l}`);\n"
                + T % "init.js evaluated" + "\n"
                "{\n"
                "    let last = GLib.get_monotonic_time();\n"
                "    GLib.timeout_add(GLib.PRIORITY_HIGH, 10, () => {\n"
                "        const now = GLib.get_monotonic_time();\n"
                "        if (now - last > 50000)\n"
                "            console.log(`myeos-t ${(now / 1e6).toFixed(3)} main loop blocked ${((now - last) / 1000).toFixed(0)} ms`);\n"
                "        last = now;\n"
                "        return globalThis.__myeosDone ? GLib.SOURCE_REMOVE : GLib.SOURCE_CONTINUE;\n"
                "    });\n"
                "    // time every idle and timeout callback; log the slow ones with where they were added\n"
                "    const wrap = (orig, cbIndex) => function (...args) {\n"
                "        const cb = args[cbIndex];\n"
                "        if (typeof cb !== 'function' || globalThis.__myeosDone)\n"
                "            return orig.apply(this, args);\n"
                "        const where = (new Error().stack || '').split('\\n').slice(1, 4).map(l => l.replace(/^.*\\/(?=[^/]+$)/, '')).join(' < ');\n"
                "        args[cbIndex] = (...a) => {\n"
                "            const t0 = GLib.get_monotonic_time();\n"
                "            const r = cb(...a);\n"
                "            const ms = (GLib.get_monotonic_time() - t0) / 1000;\n"
                "            if (ms > 30)\n"
                "                console.log(`myeos-t ${(GLib.get_monotonic_time() / 1e6).toFixed(3)} slow callback ${ms.toFixed(0)} ms from ${where}`);\n"
                "            return r;\n"
                "        };\n"
                "        return orig.apply(this, args);\n"
                "    };\n"
                "    GLib.idle_add = wrap(GLib.idle_add, 1);\n"
                "    GLib.timeout_add = wrap(GLib.timeout_add, 2);\n"
                "    GLib.timeout_add_seconds = wrap(GLib.timeout_add_seconds, 2);\n"
                "    const timed = (name, where, cb) => function (...a) {\n"
                "        if (globalThis.__myeosDone)\n"
                "            return cb.apply(this, a);\n"
                "        const t0 = GLib.get_monotonic_time();\n"
                "        const r = cb.apply(this, a);\n"
                "        const ms = (GLib.get_monotonic_time() - t0) / 1000;\n"
                "        if (ms > 20)\n"
                "            console.log(`myeos-t ${(GLib.get_monotonic_time() / 1e6).toFixed(3)} slow ${name} ${ms.toFixed(0)} ms from ${where}`);\n"
                "        return r;\n"
                "    };\n"
                "    const site = () => (new Error().stack || '').split('\\n').slice(2, 5).map(l => l.replace(/^.*\\/(?=[^/]+$)/, '')).join(' < ');\n"
                "    for (const m of ['connect', 'connect_after']) {\n"
                "        const orig = GObject.Object.prototype[m];\n"
                "        GObject.Object.prototype[m] = function (sig, cb, ...rest) {\n"
                "            if (typeof cb !== 'function' || globalThis.__myeosDone)\n"
                "                return orig.call(this, sig, cb, ...rest);\n"
                "            return orig.call(this, sig, timed(`signal ${this.constructor?.name}::${sig}`, site(), cb), ...rest);\n"
                "        };\n"
                "    }\n"
                "    for (const [obj, m, label] of [[Gio.DBusProxy.prototype, 'init', 'sync proxy init'], [Gio.DBusProxy.prototype, 'call_sync', 'sync proxy call'], [Gio.DBusConnection.prototype, 'call_sync', 'sync bus call'], [Gio.DBusProxy, 'new_for_bus_sync', 'sync new proxy'], [Gio.DBusProxy, 'new_sync', 'sync new proxy']]) {\n"
                "        const orig = obj[m];\n"
                "        obj[m] = function (...args) {\n"
                "            if (globalThis.__myeosDone)\n"
                "                return orig.apply(this, args);\n"
                "            const t0 = GLib.get_monotonic_time();\n"
                "            try {\n"
                "                return orig.apply(this, args);\n"
                "            } finally {\n"
                "                const ms = (GLib.get_monotonic_time() - t0) / 1000;\n"
                "                if (ms > 10)\n"
                "                    console.log(`myeos-t ${(GLib.get_monotonic_time() / 1e6).toFixed(3)} ${label} ${ms.toFixed(0)} ms ${this?.g_interface_name ?? (typeof args[3] === 'string' ? args[2] + '.' + args[3] : args[0] ?? '')} from ${site()}`);\n"
                "            }\n"
                "        };\n"
                "    }\n"
                "    for (const [obj, m] of [[Gio.File.prototype, 'query_info'], [Gio.File.prototype, 'enumerate_children'], [Gio.File.prototype, 'query_exists'], [Gio.File.prototype, 'load_contents'], [Gio.File.prototype, 'query_file_type'], [Gio.Mount.prototype, 'get_root'], [Gio.VolumeMonitor.prototype, 'get_mounts'], [Gio.VolumeMonitor.prototype, 'get_volumes'], [Gio.VolumeMonitor, 'get']]) {\n"
                "        const orig = obj[m];\n"
                "        if (!orig) continue;\n"
                "        obj[m] = function (...args) {\n"
                "            if (globalThis.__myeosDone)\n"
                "                return orig.apply(this, args);\n"
                "            const t0 = GLib.get_monotonic_time();\n"
                "            try {\n"
                "                return orig.apply(this, args);\n"
                "            } finally {\n"
                "                const ms = (GLib.get_monotonic_time() - t0) / 1000;\n"
                "                if (ms > 5 || String(args[0]).includes('metadata') || args[0] === '*')\n"
                "                    console.log(`myeos-t ${(GLib.get_monotonic_time() / 1e6).toFixed(3)} gio ${m} ${ms.toFixed(0)} ms ${this?.get_path?.() ?? ''} ${typeof args[0] === 'string' ? args[0] : ''} from ${site()}`);\n"
                "            }\n"
                "        };\n"
                "    }\n"
                "    for (const [proto, m, i] of [[Gio.DBusProxy.prototype, 'init_async', 2], [Gio.DBusProxy.prototype, 'call', 5], [Gio.DBusConnection.prototype, 'call', 9]]) {\n"
                "        const orig = proto[m];\n"
                "        proto[m] = function (...args) {\n"
                "            if (typeof args[i] === 'function' && !globalThis.__myeosDone)\n"
                "                args[i] = timed(`D-Bus ${m} reply${m === 'call' ? ' ' + (args[i === 5 ? 0 : 3]) : ''}`, site(), args[i]);\n"
                "            return orig.apply(this, args);\n"
                "        };\n"
                "    }\n"
                "}")


def main_js(s):
    # after the last top-level import
    lines = s.split("\n")
    last = max(i for i, l in enumerate(lines) if l.startswith("import "))
    lines.insert(last + 1, T % "main.js evaluated (all its imports)")
    s = "\n".join(lines)
    s = once(s, "export async function start() {\n", "export async function start() {\n    " + T % "start()" + "\n")
    s = once(s, "    await _initializeUI();\n", "    await _initializeUI();\n    " + T % "_initializeUI done" + "\n")
    s = once(s, "    _sessionUpdated();\n\n\n}", "    _sessionUpdated();\n    " + T % "start() done" + "\n\n\n}")
    # every top-level statement of _initializeUI that builds or initialises something
    a = s.index("async function _initializeUI() {")
    b = s.index("\n}\n", a)
    body = s[a:b].split("\n")
    pat = re.compile(r"^    (?:[\w.]+ = new |new |[\w.]+\.(?:init|get_default)\(|reloadThemeResource|_loadIcons|_loadOskLayouts|_loadDefaultStylesheet|_loadWorkspacesAdjustment|ExtensionDownloader\.init|extensionManager\.init)")
    out = []
    for l in body:
        if pat.match(l):
            out.append("    " + T % l.strip()[:60])
        out.append(l)
    out.append("    " + T % "_initializeUI end")
    return s[:a] + "\n".join(out) + s[b:]


def layout_js(s):
    s = once(s, "            this._systemBackground.disconnect(signalId);\n",
             "            this._systemBackground.disconnect(signalId);\n            " + T % "system background loaded" + "\n")
    s = once(s, "                if (this.primaryMonitor) {\n                    this._systemBackground.show();",
             "                if (this.primaryMonitor) {\n                    " + T % "idle: stage shown" + "\n                    this._systemBackground.show();")
    s = once(s, "            await this._updateBackgrounds();\n        }\n",
             "            " + T % "backgrounds: start" + "\n            await this._updateBackgrounds();\n            " + T % "backgrounds: done" + "\n        }\n")
    s = once(s, "        else\n            this.emit('startup-prepared');",
             "        else {\n            " + T % "startup-prepared" + "\n            this.emit('startup-prepared');\n            " + T % "startup-prepared handlers done" + "\n        }")
    s = once(s, "        this.emit('startup-complete');", T % "startup-complete" + "\n        setTimeout(() => (globalThis.__myeosDone = true), 3000);\n        this.emit('startup-complete');")
    return s


def ext_js(s):
    s = once(s, "    async _callExtensionEnable(uuid) {\n", "    async _callExtensionEnable(uuid) {\n        " + "globalThis.__myeosT?.(`enable call ${uuid}`);" + "\n")
    s = once(s, "            await extension.stateObj.enable();\n",
             "            globalThis.__myeosT?.(`enable() ${uuid}`);\n            await extension.stateObj.enable();\n            globalThis.__myeosT?.(`enabled ${uuid}`);\n")
    s = once(s, "            extensionModule = await import(extensionJs.get_uri());\n",
             "            globalThis.__myeosT?.(`import ${uuid}`);\n            extensionModule = await import(extensionJs.get_uri());\n            globalThis.__myeosT?.(`imported ${uuid}`);\n")
    s = once(s, "        await this._onVersionValidationChanged();\n\n        this._enabledExtensions",
             "        await this._onVersionValidationChanged();\n        " + T % "version validation done" + "\n\n        this._enabledExtensions")
    s = once(s, "        await this._handleMajorUpdate();\n",
             "        " + T % "extensions found" + "\n        await this._handleMajorUpdate();\n        " + T % "major update check done" + "\n")
    s = once(s, "    async _enableAllExtensions() {\n", "    async _enableAllExtensions() {\n        " + T % "enable all: start" + "\n")
    s = once(s, "    async _loadExtensions() {\n", "    async _loadExtensions() {\n        " + T % "load extensions: start" + "\n")
    return s


edit("init.js", init_js)
edit("main.js", main_js)
edit("layout.js", layout_js)
edit("extensionSystem.js", ext_js)
print("overlay written to", DST)
