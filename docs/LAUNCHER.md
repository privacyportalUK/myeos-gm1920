# The launcher

MyeOS lists apps by name, without icons: the pinned apps in a short list of
large names, then every installed app in alphabetical order, then the Android
apps. Tapping a name opens the app; holding a name pins or unpins it. It is
`js/ui/textLauncher.js`, added to the shell by gnome-shell-mobile patch 0012
and chosen with the `app-launcher-style` setting.

This page is about how it looks and behaves, the rules it was redesigned to on
29 November, and how to look at it without touching the phone.

![The launcher before and after, at the top and at the end of the list](launcher/before-after.png)

Before and after, in the shell mode the phone was logged in with that day
(see "Found on the way"). Left pair: the top of the list. Right pair: its end.

![Opening an app, a name just pinned, keyboard focus, nothing pinned](launcher/states.png)

From left: an app being opened, a name just after it was held, the name a
keyboard is on, and the list with nothing pinned.

## What it was redesigned to

The rules are from [ui-skills](https://github.com/ibelick/ui-skills), three of
its skills (`baseline-ui`, `fixing-accessibility`, `fixing-motion-performance`)
and its playbook. They are written for web pages; each was carried over to the
shell's toolkit, and the ones about forms, images and dialogs have nothing to
apply to here.

| Rule | Before | Now |
| --- | --- | --- |
| Touch targets of at least 44 by 44px | A name could only be hit on its own letters: "Files" was about 35px wide and 40px tall | Each name is a row as wide as the list, 48px tall (52px for a pinned one); larger text makes rows taller, never shorter |
| Enough contrast for text, muted text included | Names took the shell theme's colour, which is dark in the light theme: unreadable on the dark overview. Headings were white at 45 % | Names are white whatever the theme. Headings, hints and status text are white at 72 % |
| Never show a state by colour alone; loading needs status text | An app being opened was only dimmed, for up to 25 s for an Android app | The row says "Opening…" next to the dimmed name, and screen readers get "Calculator, Opening…" and the busy state |
| Show feedback where the action happens | Holding a name far down the list pinned it at the top, out of sight, and moved the list under the finger | The held row says "Pinned" or "Unpinned" for about 2 s, and stays where it was while the pinned names above it change |
| Give an empty state one clear action | With nothing pinned there was no sign that anything could be | "Hold a name to pin it here." where the pinned names go; otherwise "Hold a name to pin or unpin it." at the end of the list |
| Scale feedback on press, about 0.96, within 200 ms, ease-out, transform and opacity only | The name dimmed at once | The row shrinks to 0.96 and dims in 100 ms and comes back in 160 ms |
| Fade the edges of scrollable lists | Cut off hard at the top and bottom | The list fades over 48px at an edge it continues past |
| Truncate long titles | Untested | A name too long for the row ends in an ellipsis inside the margin, and makes room for the status text |
| Visible keyboard focus | None | The row a keyboard is on has a lighter rounded background and is scrolled into view |
| Respect reduced motion | With animations off, a flick made the list jump about 420px at once | With animations off the list stops where it is let go, and the press feedback is instant |
| Group with spacing, not dividers; sentence case; no gradients or glow; one accent at most | Already so | Unchanged: no lines, no colour other than white |
| Headings are headings | Plain labels | "All apps" and "Android" have the heading role for screen readers |

Not done, and why:

- Fading a long name instead of ending it with an ellipsis. The toolkit can
  only do that with an off-screen pass for each row.
- Anything for a light wallpaper. The whole overview (clock, status icons,
  search box) is white on the wallpaper; with a light one none of it can be
  read, launcher included. That is for the overview to solve, for example by
  darkening the wallpaper, not for the list.

## Looking at it without the phone's screen

`tools/launcher/launcher.sh shot` starts a second copy of the shell on the
phone with no screen, at the phone's resolution and scale (1440x3120 at 3.75,
text size 0.9), with the launcher's source taken out of the patch, and saves
screenshots through the shell's own screenshot service. It runs on a D-Bus
session of its own with settings in memory, so it needs no unlock and changes
nothing in the real session.

    tools/launcher/launcher.sh shot                                 # top, middle, end
    tools/launcher/launcher.sh shot tools/launcher/states.steps     # opening, pressed, focus, pinned, empty
    tools/launcher/launcher.sh shot tools/launcher/touch.steps      # real touches: drag, hold, tap
    tools/launcher/launcher.sh shot tools/launcher/flick.steps      # a flick, animations on and off
    FAKE_APPS=1 tools/launcher/launcher.sh shot tools/launcher/long-names.steps
    SHELL_MODE=classic tools/launcher/launcher.sh shot              # the light theme
    tools/launcher/launcher.sh sheet both.png 0 420 top bottom      # side by side

A `.steps` file is a list of things to do in that shell: run a line of
JavaScript, print what one gives, wait, take a screenshot. `touch.steps`
sends touches through a virtual touchscreen and prints what happened, which is
how these were checked on 29 November, in both shell modes:

- dragging 200px with the finger on a name scrolls the list by 200px and opens nothing;
- holding a name at the far right of its row, where there is no text, pins it;
  the row stays at the same height on screen, says "Pinned", and nothing opens;
- tapping at the far right of a row shows "Opening…", and the app's window
  comes up and the overview goes away;
- a flick coasts on for about 450px after the finger lifts, and with
  animations off stops where it was let go (normal mode only).

What this cannot show is how it feels under a finger: the timing of the press
feedback and the coasting after a flick were checked by their numbers only.

## Trying it on the phone before the package is rebuilt

The shell is built on the Windows build machine. Until it is rebuilt,
`tools/launcher/launcher.sh try` makes the phone's real session load the
patch's launcher from a file, from the next login on; `untry` undoes it. If
the shell stops within half a minute of starting, the trial switches itself
off, so a broken launcher cannot keep anyone out. Remove it once a shell
package with the new launcher is installed: the file would hide later changes.

On 29 November the phone was set to try it and its session was logged out
and in again; the shell's log shows it loading the file, with no errors. The
owner has not yet said how it looks and feels on the screen.

## Found on the way

- **The phone was logged in to "GNOME Classic".** The login screen offers two
  sessions, because `postmarketos-ui-gnome-mobile` pulls in
  `gnome-shell-extensions`, which brings the Classic one, and the saved choice
  for the user was `gnome-classic` (set on 29 November, most likely by a tap
  on the login screen's session menu). Classic forces the shell's light theme,
  which is what made the old launcher's names unreadable; it also moves the
  clock to the right (in the off-screen captures the battery icon is then
  pushed off the screen) and turns on desktop extensions. Fixed on 2
  December, after the owner reported the white top bar and the icons running
  off it: the saved session is `gnome` again, and GNOME Classic is hidden
  from the login screen by a copy of its session file with `Hidden=true` in
  `/usr/local/share/wayland-sessions`, which GDM reads first (myeos-branding
  writes it on install). Checked with libgdm in the login screen's own search
  path: it offers only `gnome` now. The phone has run the normal session
  since then.
- **A light wallpaper makes the overview unreadable**, as above.
