# MyeOS Camera

`pmaports/main/myeos-camera/myeos-camera.py`, installed as `/usr/bin/myeos-camera`.
A single-file GTK 4 program. The cameras come from PipeWire (libcamera's
software pipeline underneath), which has no autofocus, so the app runs its own.

The stock Camera app (Snapshot) offers neither focus, zoom nor a choice of
lens on this phone, which is why this exists.

## What works (checked on the phone, 29 November 2026)

| | State | How it was checked |
|---|---|---|
| Viewfinder | Upright, 1600x1200 at 30 frames a second, main and telephoto cameras | App state and pictures of the window |
| Autofocus (main camera) | Coarse then fine sweep of the lens motor, then holds. On a room about 2 m away the sharpness score ran 5.5 at one end, 16.4 at the peak (lens position 264 of 1023), 4.7 at the other | Scores logged by the app; a window latch readable in the photo |
| Tap to focus | Yellow square at the tap, focus measured there, green when done | Simulated touches; confirmed by the owner |
| Pinch zoom | Up to 8x, inside the 4:3 frame | Simulated touches; confirmed by the owner |
| Lens buttons | 1x (IMX586) and 3x (S5K3M5), switching both ways | Simulated touches; confirmed by the owner |
| Photos | Saved to `Pictures/Camera`: the frame as shown, 1200x1600, or 1600x1200 with the phone on its side | Files opened and looked at |

## How it does it

- **Size.** The stream is asked for at 1600x1200. Both cameras delivered each
  size tried, up to 2048x1536, at 30 frames a second
  (`tools/camera/camsizes.py`). With no size asked for, the stack picks
  640x480.
- **Photos** are taken from the stream (the sink's last frame), not from the
  screen: grabbing the picture off the screen never saved one.
- **Which way up.** The stream carries an orientation tag (`rotate-270` for
  sensors mounted at 90 degrees) and the video sink turns the picture by it.
  Photos and tap-to-focus follow the same tag. On top of that, a photo is
  turned by the orientation sensor, so it is upright with the phone held on
  its side even when the screen is locked to portrait.
- **A busy camera.** PipeWire lets a second program join a running camera only
  in the first one's format; asking for another blocks for 30 to 90 seconds
  and then fails. The stock Camera app keeps the camera while it is merely
  open in the background, and takes it back the moment another app lets go.
  The app therefore looks first (`wpctl status`), says "The camera is in use
  by another app", and starts when the camera is free. Stopping a stream is
  done off the main loop, because it can take that long too.
- **Battery.** The camera is switched off when the window is not on screen,
  and the screen is kept awake while it is.

## Known limits

- **Low light is dark.** In a dim room the IMX586 sat at its maximum exposure
  (6232 lines) and analogue gain (960) and the picture averaged 19 of 255.
  That needs a longer exposure or digital gain: driver work, not app work.
- **No focus on the telephoto**: its focus chip is not wired up.
- **Photos are about 2 megapixels.** The stream tops out at 2048x1536.
- Ultra-wide and front cameras, the pop-up motor and video: not started.

## Driving it without touching the screen

The app has actions, so it can be tested over ssh from the owner's session:

    gapplication action org.myeos.Camera lens "'s5k3m5'"
    gapplication action org.myeos.Camera zoom 2.0
    gapplication action org.myeos.Camera focus
    gapplication action org.myeos.Camera shutter
    gapplication action org.myeos.Camera debug-state "'/tmp/camera.json'"
    gapplication action org.myeos.Camera debug-picture "'/tmp/camera.png'"

`debug-state` writes what the app sees (camera, frame size and rate, lens
position, the last focus sweeps, and how many taps, pinches and button presses
it has received). `debug-picture` saves what the window is drawing.

`tools/camera/touch.py` (run as root on the phone) sends taps and pinches
through a virtual touchscreen, the same path a finger takes. Screen pixels are
window pixels times 3.75, with the window starting 47 window pixels below the
top of the screen. An app started over ssh opens in the background; it has to
be brought to the front before it receives touches.

Environment: `MYEOS_CAMERA_DEBUG=1` logs to stderr, `MYEOS_CAMERA_SIZE=WxH`
asks for another size, `MYEOS_CAMERA_KEEP_RUNNING=1` keeps the camera on while
the window is off screen (for tests with the phone locked).

## Two camera apps

With both installed, the stock one is called Camera and this one MyeOS Camera.
On the development phone the stock one is hidden from the app list by a
per-user file, `~/.local/share/applications/org.gnome.Snapshot.desktop`
(a copy of the stock entry with `NoDisplay=true`). No package does that yet.

## Not built as a package

The APKBUILD has not been built; the program was copied to the phone by hand.
An earlier version of this app exists in commits that were never pushed from
the build machine. This version replaces it.
