#!/usr/bin/env python3
"""Copies GNOME Shell's JavaScript out of the resources built into libshell, for reading or for
shell-trace.py. Run on the phone:  python3 extract-js.py DIR   (writes DIR/org/gnome/shell/...)."""
import ctypes
import os
import sys

from gi.repository import Gio

out = sys.argv[1] if len(sys.argv) > 1 else "shell-js"
ctypes.CDLL("/usr/lib/gnome-shell/libshell-16.so")  # registers its resources
count = 0


def walk(path):
    global count
    for child in Gio.resources_enumerate_children(path, 0):
        if child.endswith("/"):
            walk(path + child)
            continue
        data = Gio.resources_lookup_data(path + child, 0).get_data()
        os.makedirs(out + path, exist_ok=True)
        with open(out + path + child, "wb") as f:
            f.write(data)
        count += 1


walk("/org/gnome/shell/")
print(count, "files in", out)
