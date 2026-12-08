# Camera checks without the app

Small checks that run on the phone as its user, through PipeWire and
libcamera: the path the camera app uses. What the cameras do and how the
app was tested is in `docs/CAMERA-APP.md`.

| File | What it does |
|---|---|
| `camprobe.py` | What each camera offers: its properties, its sizes, and the focus motor's control range |
| `camsizes.py KEY WxH [WxH...]` | The frame rate one camera reaches at each size given; `KEY` is a piece of the camera's description |
| `camtest.py OUTDIR [FRAMES]` | Grabs frames from every camera with no window and saves one JPEG a camera |
| `touch.py tap X Y`, `touch.py pinch X Y FROM TO` | As root: sends touches through a virtual touchscreen, the path a finger takes, to test tap to focus and pinch zoom without a hand. Coordinates are screen pixels (1440 x 3120) |
