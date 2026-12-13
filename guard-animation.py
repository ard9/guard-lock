#!/usr/bin/env python3
"""Full-screen prank animation shown when the guard is triggered.

A cartoon character drops onto every monitor (THEME: a rude cat or a polite
robot), taunts whoever touched the machine, laughs and waves goodbye,
with synthesized sound effects.

Shared by both platforms:
  - Linux:   started by linux/guard-lock.sh; input is blocked by linux/guard-grab.py.
  - Windows: started by windows/guard-lock.pyw, which also blocks input.
The windows need no input handling. One window takes keyboard focus so that
any key pressed in the short gap between unblocking input and the lock screen
appearing lands here. The guard closes this process after the session is locked.
"""
import array
import math
import os
import random
import shutil
import signal
import subprocess
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
import wave

DURATION = 5.0         # seconds until lock (keep equal to HOLD in both guards)
SAFETY_TIMEOUT = 12.0  # close by itself if never closed by the launcher
FPS = 30
IS_WINDOWS = sys.platform == "win32"
FONT = "Segoe UI" if IS_WINDOWS else "DejaVu Sans"

THEME = "cat"          # "cat" or "robot"

# Timeline in seconds (shared)
T_LAND = 0.25          # first touch-down of the drop bounce
T_ENTER_END = 0.7

# Robot timeline
T_WAG_END = 2.2
T_LAUGH_END = 4.2

# Cat timeline
C_ENTER_END = T_ENTER_END
C_HISS_END = 1.9
C_FINGER_END = 3.5
C_LAUGH_END = 4.4

BG_TOP = "#120d2e"
BG_BOTTOM = "#3b1c6e"
RAY = "#24185a"
FLOOR = "#1a1240"
FLOOR_EDGE = "#6f4bd8"
BODY = "#e4ebf5"
BODY_SHADE = "#aab6c8"
OUTLINE = "#14112b"
VISOR = "#0d1026"
EYE = "#4ff3ff"
ACCENT = "#ff9f43"
BLUSH = "#ff6b9a"
YELLOW = "#ffd93b"
CAT_FUR = "#f6a04d"
CAT_FUR_DARK = "#d9782d"
CAT_BELLY = "#ffe9cc"
CAT_PINK = "#ff8fab"
CAT_EYE = "#b8f05a"
CAT_MOUTH = "#7a1f2b"
CONFETTI_COLORS = ["#ff6b6b", "#ffd93b", "#6bcb77", "#4d96ff", "#c77dff", "#ff9f43", "#4ff3ff"]

SOUND_VERSION = 2
SAMPLE_RATE = 22050

# Your own animation: put a GIF with this name next to this script and it is
# shown instead of the drawn character (needs Pillow). A WAV with the sound
# name next to it replaces the synthesized sound.
HERE = os.path.dirname(os.path.abspath(__file__))
GIF_FILE = "prank.gif"
CUSTOM_SOUND_FILE = "prank.wav"
MAX_GIF_FRAMES = 300
GIF_MEMORY_BUDGET = 300 * 1024 * 1024   # bytes for all prepared GIF frames together


# ---------------------------------------------------------------- helpers

def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def ease_out_back(p):
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (p - 1) ** 3 + c1 * (p - 1) ** 2


def ease_out_bounce(p):
    n1, d1 = 7.5625, 2.75
    if p < 1 / d1:
        return n1 * p * p
    if p < 2 / d1:
        p -= 1.5 / d1
        return n1 * p * p + 0.75
    if p < 2.5 / d1:
        p -= 2.25 / d1
        return n1 * p * p + 0.9375
    p -= 2.625 / d1
    return n1 * p * p + 0.984375


def mix_color(c1, c2, k):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(x + (y - x) * k) for x, y in zip(a, b))


def font(px):
    return (FONT, -max(8, int(px)), "bold")


def rounded_rect_points(x1, y1, x2, y2, r):
    return [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
            x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]


# ---------------------------------------------------------------- monitors

def enable_dpi_awareness():
    """On Windows, use real pixels so windows match monitor bounds exactly."""
    if not IS_WINDOWS:
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def windows_monitors():
    import ctypes
    from ctypes import wintypes
    rects = []
    proc_type = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                                   ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def callback(hmon, hdc, rect, lparam):
        r = rect.contents
        rects.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return 1

    ctypes.windll.user32.EnumDisplayMonitors(None, None, proc_type(callback), 0)
    return rects


def monitor_geometries():
    """Return [(x, y, w, h), ...] for each active monitor, or None."""
    if IS_WINDOWS:
        try:
            return windows_monitors() or None
        except Exception:
            return None
    try:
        from Xlib import display
        disp = display.Display()
        reply = disp.screen().root.xrandr_get_monitors(is_active=True)
        geoms = [(m.x, m.y, m.width_in_pixels, m.height_in_pixels) for m in reply.monitors]
        disp.close()
        return geoms or None
    except Exception:
        return None


# ---------------------------------------------------------------- sound

def sound_path():
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "guard-lock", "sound-v%d-%s.wav" % (SOUND_VERSION, THEME))


class Synth:
    """Tiny additive/noise synthesizer that mixes effects into one mono buffer."""

    def __init__(self):
        self.sr = SAMPLE_RATE
        self.total = int((DURATION + 0.5) * self.sr)
        self.buf = [0.0] * self.total
        self.rng = random.Random(7)

    def mix(self, at, samples, vol):
        i0 = int(at * self.sr)
        for i, v in enumerate(samples):
            if i0 + i >= self.total:
                break
            self.buf[i0 + i] += v * vol

    def slide(self, f0, f1, dur, square=False, vib_depth=0.0, vib_rate=7.0):
        sr = self.sr
        n = int(dur * sr)
        out, ph = [], 0.0
        for i in range(n):
            x = i / n
            f = f0 + (f1 - f0) * x
            if vib_depth:
                f *= 1 + vib_depth * math.sin(2 * math.pi * vib_rate * i / sr)
            ph += 2 * math.pi * f / sr
            v = math.sin(ph)
            if square:
                v = 0.55 * (1 if v >= 0 else -1) + 0.45 * v
            env = min(1.0, i / (0.008 * sr)) * min(1.0, (n - i) / (0.04 * sr))
            out.append(v * env)
        return out

    def ha(self, f0, dur):
        """One synthesized 'ha' syllable: a breathy 'h' then an 'a' vowel."""
        sr = self.sr
        n = int(dur * sr)
        h_len = int(0.035 * sr)
        ks = list(range(1, int(3500 / f0) + 1))
        amps = [math.exp(-((k * f0 - 750) / 230) ** 2)
                + 0.55 * math.exp(-((k * f0 - 1200) / 300) ** 2)
                + 0.25 / k for k in ks]
        norm = sum(amps)
        out, ph = [], 0.0
        m = n - h_len
        for i in range(n):
            if i < h_len:
                out.append(self.rng.uniform(-1, 1) * 0.3 * (1 - i / h_len) * min(1.0, i / (0.005 * sr)))
                continue
            j = i - h_len
            x = j / m
            ph += 2 * math.pi * f0 * (1 - 0.18 * x) / sr
            v = sum(a * math.sin(k * ph) for k, a in zip(ks, amps)) / norm
            out.append(v * min(1.0, j / (0.015 * sr)) * (1 - x) ** 1.3)
        return out

    def meow(self, dur, f_start, f_peak, f_end, bright=1.0):
        """A cartoon meow: pitch rises then falls while the vowel opens ('m-ee-ow')."""
        sr = self.sr
        n = int(dur * sr)
        out, ph = [], 0.0
        for i in range(n):
            x = i / n
            if x < 0.35:
                f0 = f_start + (f_peak - f_start) * (x / 0.35)
            else:
                f0 = f_peak + (f_end - f_peak) * ((x - 0.35) / 0.65)
            f0 *= 1 + 0.02 * math.sin(2 * math.pi * 6 * i / sr)
            formant = (500 + 1100 * math.sin(math.pi * min(1.0, x * 1.4))) * bright
            ph += 2 * math.pi * f0 / sr
            v, norm = 0.0, 0.0
            for k in range(1, int(4000 / f0) + 1):
                a = math.exp(-((k * f0 - formant) / 350) ** 2) + 0.15 / k
                v += a * math.sin(k * ph)
                norm += a
            env = min(1.0, x / 0.08) ** 2 * (1 - x) ** 0.8
            out.append(v / norm * env)
        return out

    def hiss(self, dur):
        """Breathy cat hiss: high-passed noise with a sharp 'spit' at the start."""
        sr = self.sr
        n = int(dur * sr)
        out, prev = [], 0.0
        for i in range(n):
            x = i / n
            noise = self.rng.uniform(-1, 1)
            hp = noise - prev   # crude high-pass
            prev = noise
            env = min(1.0, x / 0.04) * (1 - x) ** 0.6
            spit = 1.8 if i < 0.05 * sr else 1.0
            out.append(hp * 0.5 * env * spit)
        return out

    def result(self):
        peak = max(1e-9, max(abs(v) for v in self.buf))
        return [v * 0.7 / peak for v in self.buf]


def synth_robot_sound():
    sy = Synth()
    # Falling whistle, landing thump and boing
    sy.mix(0.0, sy.slide(1500, 500, T_LAND), 0.25)
    sy.mix(T_LAND, sy.slide(90, 50, 0.15), 0.8)
    sy.mix(T_LAND, sy.slide(200, 300, 0.45, vib_depth=0.12, vib_rate=14), 0.45)
    # Robot "nuh-uh, nuh-uh" in sync with the finger wag
    for at in (0.8, 1.5):
        sy.mix(at, sy.slide(720, 700, 0.12, square=True), 0.22)
        sy.mix(at + 0.16, sy.slide(540, 500, 0.2, square=True), 0.22)
    # Laugh
    at, f0 = 2.25, 330.0
    while at < T_LAUGH_END - 0.15:
        sy.mix(at, sy.ha(f0 + sy.rng.uniform(-15, 15), 0.17), 0.9)
        at += 0.21
        f0 = max(220.0, f0 - 12)
    # "Bye-bye" chirps and power-down
    sy.mix(4.25, sy.slide(500, 950, 0.14, square=True), 0.2)
    sy.mix(4.45, sy.slide(500, 950, 0.14, square=True), 0.2)
    sy.mix(4.65, sy.slide(650, 110, 0.5, square=True), 0.2)
    return sy.result()


def synth_cat_sound():
    sy = Synth()
    # Falling whistle, soft landing thump and a surprised "mrrp!"
    sy.mix(0.0, sy.slide(1500, 500, T_LAND), 0.25)
    sy.mix(T_LAND, sy.slide(90, 50, 0.15), 0.7)
    sy.mix(T_LAND + 0.08, sy.meow(0.22, 420, 700, 650, bright=0.9), 0.8)
    # Angry hiss
    sy.mix(C_ENTER_END + 0.05, sy.hiss(1.0), 0.9)
    # Long smug "mrrrooOOOW" as the finger comes up
    sy.mix(C_HISS_END + 0.05, sy.meow(0.9, 320, 620, 380), 1.0)
    # Giggling meows
    at = C_FINGER_END + 0.02
    while at < C_LAUGH_END - 0.1:
        sy.mix(at, sy.meow(0.12, 650, 900, 700, bright=1.2), 0.6)
        sy.mix(at + 0.02, sy.ha(420 + sy.rng.uniform(-20, 20), 0.12), 0.35)
        at += 0.15
    # Short goodbye meow
    sy.mix(C_LAUGH_END + 0.1, sy.meow(0.35, 500, 760, 420), 0.8)
    return sy.result()


def synth_sound():
    return synth_cat_sound() if THEME == "cat" else synth_robot_sound()


def write_wav(path, samples):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = array.array("h", (int(clamp(s, -1.0, 1.0) * 32767) for s in samples))
    if sys.byteorder == "big":
        data.byteswap()
    tmp = path + ".tmp"
    with wave.open(tmp, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(data.tobytes())
    os.replace(tmp, path)


class WindowsPlayer:
    """Plays the WAV asynchronously with winsound; mimics the Popen API used below."""

    def __init__(self, path):
        import winsound
        self._winsound = winsound
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)

    def poll(self):
        return None

    def kill(self):
        self._winsound.PlaySound(None, 0)


def play_sound():
    custom = os.path.join(HERE, CUSTOM_SOUND_FILE)
    if os.path.exists(custom):
        return play_file(custom)
    path = sound_path()
    try:
        if not os.path.exists(path):
            write_wav(path, synth_sound())
    except OSError:
        return None
    return play_file(path)


def play_file(path):
    if IS_WINDOWS:
        try:
            return WindowsPlayer(path)
        except Exception:
            return None
    for cmd in (["paplay", path], ["pw-play", path], ["aplay", "-q", path]):
        if shutil.which(cmd[0]):
            try:
                return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                continue
    return None


# ---------------------------------------------------------------- your own GIF

def load_gif(path):
    """Return [(RGBA image, seconds), ...] for the GIF at `path`, or None."""
    if not os.path.exists(path):
        return None
    try:
        from PIL import Image, ImageSequence
    except ImportError:
        print("guard-animation: %s found but Pillow is not installed; "
              "using the built-in animation" % os.path.basename(path), file=sys.stderr)
        return None
    try:
        frames = []
        with Image.open(path) as im:
            for fr in ImageSequence.Iterator(im):
                duration = fr.info.get("duration") or 100
                frames.append((fr.convert("RGBA"), max(0.02, duration / 1000.0)))
                if len(frames) >= MAX_GIF_FRAMES:
                    break
        return frames or None
    except Exception as exc:
        print("guard-animation: cannot read %s: %s" % (path, exc), file=sys.stderr)
        return None


def prepare_gif(frames, box_w, box_h, budget, master):
    """Scale the frames to fit inside box_w x box_h (whole image visible)."""
    from PIL import Image, ImageTk
    resample = getattr(Image, "Resampling", Image).BILINEAR
    fw, fh = frames[0][0].size
    scale = min(box_w / fw, box_h / fh)
    # Long GIFs: drop frames (keeping total timing) rather than shrinking the picture
    max_frames = int(budget / 4 / (fw * fh * scale * scale))
    if len(frames) > max_frames:
        step = math.ceil(len(frames) / max(max_frames, 20))
        frames = [(frames[i][0], sum(d for _, d in frames[i:i + step]))
                  for i in range(0, len(frames), step)]
    per_frame = budget / len(frames) / 4          # about 4 bytes per pixel in Tk
    if fw * fh * scale * scale > per_frame:
        scale = math.sqrt(per_frame / (fw * fh))   # stay within the memory budget
    size = (max(1, int(fw * scale)), max(1, int(fh * scale)))
    photos, ends, total = [], [], 0.0
    for img, duration in frames:
        flat = Image.new("RGB", img.size, BG_TOP)   # transparent pixels -> background
        flat.paste(img, mask=img.getchannel("A"))
        photos.append(ImageTk.PhotoImage(flat.resize(size, resample), master=master))
        total += duration
        ends.append(total)
    return {"photos": photos, "ends": ends, "total": total}


# ---------------------------------------------------------------- scene

class Scene:
    """One full-screen window on one monitor."""

    def __init__(self, master, x, y, w, h, seed):
        self.win = tk.Toplevel(master)
        self.win.overrideredirect(True)
        self.win.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.win.configure(cursor="none", bg=BG_TOP)
        self.win.attributes("-topmost", True)
        self.c = tk.Canvas(self.win, width=w, height=h, highlightthickness=0, bg=BG_TOP)
        self.c.pack(fill="both", expand=True)
        self.w, self.h = w, h
        self.u = min(w, h) / 1050.0
        self.cx = w / 2
        self.ground = h * 0.80
        self.rng = random.Random(seed)
        self.particles = []
        self.bursts = set()
        self.has = []          # floating "HA" texts
        self.next_ha = 2.3
        self.last_t = 0.0
        self.theme = THEMES.get(THEME, THEMES["cat"])
        self.gif = None        # set by main() when a custom GIF is used
        self.gif_item = None
        self.draw_background()

    # ----- static background
    def draw_background(self):
        c, w, h = self.c, self.w, self.h
        bands = 40
        for i in range(bands):
            c.create_rectangle(0, h * i / bands, w, h * (i + 1) / bands + 1,
                               fill=mix_color(BG_TOP, BG_BOTTOM, i / (bands - 1)), outline="")
        for _ in range(int(w * h / 9000)):
            sx, sy = self.rng.random() * w, self.rng.random() * self.ground
            r = self.rng.choice((1, 1, 1.5, 2))
            c.create_oval(sx - r, sy - r, sx + r, sy + r,
                          fill=mix_color("#ffffff", BG_TOP, self.rng.random() * 0.6), outline="")

    # ----- drawing primitives with the robot transform
    def P(self, lx, ly):
        """Robot-local units -> screen pixels (rotation, squash, offset)."""
        ca, sa = math.cos(self.ang), math.sin(self.ang)
        x = lx * self.sx
        y = ly * self.sy
        return (self.rx + (x * ca - y * sa) * self.u,
                self.ry + (x * sa + y * ca) * self.u)

    def poly(self, pts, **kw):
        flat = []
        for i in range(0, len(pts), 2):
            flat.extend(self.P(pts[i], pts[i + 1]))
        self.c.create_polygon(flat, tags="dyn", **kw)

    def rrect(self, x1, y1, x2, y2, r, fill, outline=OUTLINE, width=6):
        self.poly(rounded_rect_points(x1, y1, x2, y2, r), smooth=True, fill=fill,
                  outline=outline, width=max(2, width * self.u))

    def line(self, pts, width, fill, smooth=False):
        flat = []
        for i in range(0, len(pts), 2):
            flat.extend(self.P(pts[i], pts[i + 1]))
        self.c.create_line(flat, width=max(2, width * self.u), fill=fill, capstyle="round",
                           joinstyle="round", smooth=smooth, tags="dyn")

    def circle(self, lx, ly, r, fill, outline=OUTLINE, width=5):
        x, y = self.P(lx, ly)
        rr = r * self.u
        self.c.create_oval(x - rr, y - rr, x + rr, y + rr, fill=fill,
                           outline=outline if outline else "", width=max(1, width * self.u),
                           tags="dyn")

    def oval(self, lx, ly, rx, ry, fill, outline="", width=0):
        x, y = self.P(lx, ly)
        self.c.create_oval(x - rx * self.u, y - ry * self.u, x + rx * self.u, y + ry * self.u,
                           fill=fill, outline=outline, width=width, tags="dyn")

    def arm(self, sx, sy, ex, ey, hx, hy, finger=None):
        pts = [sx, sy, ex, ey, hx, hy]
        self.line(pts, 34, OUTLINE)
        self.line(pts, 22, BODY_SHADE)
        self.circle(hx, hy, 24, BODY)
        if finger:
            fx, fy = finger
            self.line([hx, hy, fx, fy], 16, OUTLINE)
            self.line([hx, hy, fx, fy], 8, BODY)

    def text(self, x, y, s, px, color, angle=0.0, shadow=OUTLINE):
        off = max(2, px / 14)
        self.c.create_text(x + off, y + off, text=s, font=font(px), fill=shadow, angle=angle, tags="dyn")
        self.c.create_text(x, y, text=s, font=font(px), fill=color, angle=angle, tags="dyn")

    # ----- effects
    def burst(self, x, y, n, t):
        for _ in range(n):
            a = self.rng.uniform(-math.pi * 0.95, -math.pi * 0.05)
            sp = self.rng.uniform(500, 1300) * self.u
            self.particles.append({
                "x": x, "y": y, "vx": math.cos(a) * sp, "vy": math.sin(a) * sp,
                "rot": self.rng.random() * math.tau, "vr": self.rng.uniform(-12, 12),
                "s": self.rng.uniform(10, 20) * self.u,
                "color": self.rng.choice(CONFETTI_COLORS)})

    def draw_particles(self, dt):
        g = 1500 * self.u
        alive = []
        for p in self.particles:
            p["vy"] += g * dt
            p["vx"] *= 0.985
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["rot"] += p["vr"] * dt
            if p["y"] > self.h + 40:
                continue
            alive.append(p)
            s, ca, sa = p["s"], math.cos(p["rot"]), math.sin(p["rot"])
            hw, hh = s * 0.5, s * 0.3 * abs(math.sin(p["rot"] * 1.7)) + 1
            pts = []
            for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)):
                pts.extend((p["x"] + dx * ca - dy * sa, p["y"] + dx * sa + dy * ca))
            self.c.create_polygon(pts, fill=p["color"], outline="", tags="dyn")
        self.particles = alive

    def draw_rays(self, t, strength):
        if strength <= 0:
            return
        cx, cy = self.cx, self.ground - 300 * self.u
        R = math.hypot(self.w, self.h)
        color = mix_color(BG_BOTTOM, RAY, 1 - strength * 0.5) if strength < 1 else RAY
        n = 12
        rot = t * 0.6
        for i in range(n):
            a0 = rot + i * math.tau / n
            a1 = a0 + math.tau / n / 2
            self.c.create_polygon(cx, cy, cx + math.cos(a0) * R, cy + math.sin(a0) * R,
                                  cx + math.cos(a1) * R, cy + math.sin(a1) * R,
                                  fill=color, outline="", tags="dyn")

    def draw_floor(self):
        c, w, h, g = self.c, self.w, self.h, self.ground
        c.create_rectangle(0, g, w, h, fill=FLOOR, outline="", tags="dyn")
        c.create_line(0, g, w, g, fill=FLOOR_EDGE, width=max(2, 4 * self.u), tags="dyn")

    _width_cache = {}

    def text_width_ratio(self, s):
        """Rendered width of `s` divided by the font's pixel size."""
        if s not in self._width_cache:
            f = tkfont.Font(family=FONT, size=-100, weight="bold")
            self._width_cache[s] = f.measure(s) / 100.0
        return self._width_cache[s]

    def bubble(self, s, t0, t, prefer=0):
        p = clamp((t - t0) / 0.25)
        if p <= 0:
            return
        k = max(0.01, ease_out_back(p))
        head_x, head_y = self.P(0, -430)
        gap = 190 * self.u
        room_right = self.w - 12 - (head_x + gap)
        room_left = head_x - gap - 12
        side = 1 if room_right >= room_left else -1
        if prefer:
            wanted = room_right if prefer > 0 else room_left
            if wanted >= self.text_width_ratio(s) * 44 * self.u * 0.6:
                side = prefer
        room = room_right if side > 0 else room_left
        # Shrink the text if the bubble would not fit beside the head
        px = 44 * self.u
        width_per_px = self.text_width_ratio(s)
        pad = 26 * self.u
        full = width_per_px * px + pad * 2
        if full > room:
            px *= max(0.3, room / full)
            pad *= max(0.3, room / full)
        px *= k
        pad *= k
        bw, bh = width_per_px * px + pad * 2, px + pad * 1.6
        x1 = head_x + gap if side > 0 else head_x - gap - bw
        y1 = head_y - 130 * self.u - bh / 2
        x2, y2 = x1 + bw, y1 + bh
        tail_x = x1 + 30 * self.u if side > 0 else x2 - 30 * self.u
        tip_x = head_x + 150 * self.u * side
        r = min(bh / 2, 30 * self.u)
        lw = max(2, 5 * self.u)
        self.c.create_polygon(tail_x - 18 * self.u, y2 - 4, tail_x + 18 * self.u, y2 - 4,
                              tip_x, head_y - 40 * self.u, fill="white", outline=OUTLINE,
                              width=lw, tags="dyn")
        self.c.create_polygon(rounded_rect_points(x1, y1, x2, y2, r), smooth=True, fill="white",
                              outline=OUTLINE, width=lw, tags="dyn")
        self.c.create_rectangle(tail_x - 16 * self.u, y2 - 10 * self.u, tail_x + 16 * self.u,
                                y2 - 1, fill="white", outline="", tags="dyn")
        self.c.create_text((x1 + x2) / 2, (y1 + y2) / 2, text=s, font=font(px), fill=OUTLINE,
                           tags="dyn")

    # ----- the robot
    def draw_robot(self, t, phase):
        # Legs and feet
        for side in (-1, 1):
            self.line([45 * side, -100, 45 * side, -22], 36, OUTLINE)
            self.line([45 * side, -100, 45 * side, -22], 24, BODY_SHADE)
            self.rrect(15 * side if side > 0 else -85, -32, 85 if side > 0 else -15, 0, 14, BODY)

        # Arms behind the body when laughing (holding the belly is drawn later)
        wag = math.sin(t * 16)
        if phase == "enter":
            left_arm = (-110, -265, -185, -330, -215, -400, None)
            right_arm = (110, -265, 185, -330, 215, -400, None)
        elif phase == "wag":
            left_arm = (-110, -265, -165, -200, -120, -150, None)   # hand on hip
            a = 0.45 * wag
            hx, hy = 200 + math.sin(a) * 110, -330 - math.cos(a) * 110
            fx, fy = hx + math.sin(a) * 55, hy - math.cos(a) * 55
            right_arm = (110, -265, 200, -330, hx, hy, (fx, fy))
        elif phase == "laugh":
            left_arm = (-110, -265, -175, -215, -70, -170, None)    # holding belly
            bob = math.sin(t * 18) * 12
            right_arm = (110, -265, 210, -230, 300, -200 + bob, (350, -185 + bob))  # pointing
        else:  # wave
            left_arm = (-110, -265, -165, -200, -150, -130, None)
            a = 0.6 * math.sin(t * 12)
            hx, hy = 205 + math.sin(a) * 110, -340 - math.cos(a) * 110
            right_arm = (110, -265, 205, -340, hx, hy, None)

        if phase != "laugh":
            self.arm(*left_arm[:6], finger=left_arm[6])

        # Body
        self.rrect(-115, -300, 115, -90, 44, BODY)
        self.rrect(-68, -262, 68, -150, 22, VISOR, width=4)
        pulse = 0.5 + 0.5 * math.sin(t * 10)
        self.circle(-30, -206, 18, mix_color(ACCENT, YELLOW, pulse), width=3)
        self.circle(22, -228, 9, "#6bcb77" if int(t * 6) % 2 else "#2d5a34", width=2)
        self.circle(22, -186, 9, "#ff6b6b" if int(t * 5) % 2 else "#5a2d2d", width=2)
        self.circle(46, -207, 9, "#4d96ff" if int(t * 7) % 2 else "#2d3d5a", width=2)

        # Neck, head, ears, visor
        self.rrect(-28, -318, 28, -292, 6, BODY_SHADE, width=5)
        for side in (-1, 1):
            self.rrect(150 if side > 0 else -182, -462, 182 if side > 0 else -150, -372, 12, ACCENT)
        self.rrect(-158, -530, 158, -305, 64, BODY)
        self.rrect(-125, -498, 125, -335, 48, VISOR, width=4)

        # Antenna
        self.line([0, -530, 0, -590], 10, OUTLINE)
        blink = "#ff4d6d" if int(t * 8) % 2 else YELLOW
        self.circle(0, -604, 20, blink)

        # Face
        self.draw_face(t, phase)

        if phase == "laugh":
            self.arm(*left_arm[:6])
        self.arm(*right_arm[:6], finger=right_arm[6])

    def draw_face(self, t, phase):
        ex = 55
        ey = -430
        if phase == "enter":
            for s in (-1, 1):
                self.circle(ex * s, ey, 34, EYE, outline=None)
                self.circle(ex * s + 10, ey - 12, 10, "white", outline=None)
            self.oval(0, -370, 16, 20, VISOR, outline=EYE, width=max(2, 6 * self.u))
        elif phase == "wag":
            for s in (-1, 1):
                self.oval(ex * s, ey + 6, 34, 16, EYE)
                self.line([s * 95, ey - 48, s * 22, ey - 26], 10, EYE)
            self.line([-34, -368, -12, -378, 12, -368, 34, -378], 8, EYE)
        elif phase == "laugh":
            for s in (-1, 1):
                self.line([ex * s - 32, ey + 12, ex * s, ey - 22, ex * s + 32, ey + 12], 11, EYE)
                self.oval(s * 98, -382, 20, 12, BLUSH)
            open_k = 0.35 + 0.65 * abs(math.sin(t * 20))
            mh = 40 * open_k * self.u
            x1, y1 = self.P(-48, -388)
            x2, _ = self.P(48, -388)
            self.c.create_arc(min(x1, x2), y1 - mh, max(x1, x2), y1 + mh,
                              start=180, extent=180, style="pieslice", fill=EYE,
                              outline="", tags="dyn")
        else:  # wave
            blink = (t % 0.9) < 0.1
            for s in (-1, 1):
                if blink:
                    self.line([ex * s - 28, ey, ex * s + 28, ey], 9, EYE)
                else:
                    self.circle(ex * s, ey, 28, EYE, outline=None)
                    self.circle(ex * s + 8, ey - 10, 8, "white", outline=None)
            self.line([-40, -380, 0, -360, 40, -380], 8, EYE, smooth=True)

    # ----- the cat
    def ellipse(self, lx, ly, rx, ry, fill, outline=OUTLINE, width=6, a0=0.0, a1=math.tau, n=28):
        pts = []
        for i in range(n + 1):
            a = a0 + (a1 - a0) * i / n
            pts.extend((lx + math.cos(a) * rx, ly + math.sin(a) * ry))
        self.poly(pts, fill=fill, outline=outline or "", width=max(1, width * self.u) if outline else 0)

    def cat_paw(self, x, y, open_paw=False):
        if open_paw:
            self.ellipse(x, y, 40, 36, CAT_FUR)
            self.ellipse(x, y + 8, 15, 12, CAT_PINK, outline=None)
            for dx, dy in ((-20, -16), (0, -24), (20, -16)):
                self.ellipse(x + dx, y + dy, 7, 6, CAT_PINK, outline=None)
        else:
            self.ellipse(x, y, 34, 26, CAT_FUR)
            for dx in (-10, 10):
                self.line([x + dx, y - 4, x + dx, y + 20], 4, OUTLINE)

    def cat_arm(self, pts):
        self.line(pts, 52, OUTLINE)
        self.line(pts, 40, CAT_FUR)

    def cat_resting_leg(self, side):
        x = 55 * side
        self.line([x, -170, x, -40], 60, OUTLINE)
        self.line([x, -170, x, -40], 46, CAT_FUR)
        self.cat_paw(x, -30)

    def middle_finger(self, fx, fy, k, t):
        """A cat fist with the middle finger raised; k (0..1) is how far it is up."""
        length = 115 * k
        if length > 6:
            self.rrect(fx - 18, fy - 30 - length, fx + 18, fy - 10, 17, CAT_FUR)
            self.ellipse(fx, fy - 30 - length + 18, 10, 8, CAT_PINK, outline=None)
        for dx in (-33, 33):
            self.circle(fx + dx, fy - 26, 18, CAT_FUR, width=5)
        self.ellipse(fx, fy, 52, 42, CAT_FUR)
        for dx in (-24, 24):
            self.line([fx + dx, fy - 10, fx + dx, fy + 18], 5, OUTLINE)
        if k > 0.6 and int(t * 10) % 2 == 0:
            tip_y = fy - 30 - length
            for a in (-2.3, -1.9, -1.25, -0.85):
                x1, y1 = fx + math.cos(a) * 50, tip_y + math.sin(a) * 50
                x2, y2 = fx + math.cos(a) * 85, tip_y + math.sin(a) * 85
                self.line([x1, y1, x2, y2], 7, YELLOW)

    def draw_cat(self, t, phase):
        ears_flat = phase == "hiss"

        # Tail (behind the body)
        if phase == "hiss":
            self.line([110, -60, 190, -110, 215, -210, 212, -320], 92, OUTLINE, smooth=True)
            self.line([110, -60, 190, -110, 215, -210, 212, -320], 76, CAT_FUR, smooth=True)
            self.circle(212, -320, 34, CAT_FUR_DARK, width=6)
        else:
            sway = 40 * math.sin(t * (9 if phase == "laugh" else 4))
            pts = [110, -50, 200, -70, 250, -150, 235 + sway, -250]
            self.line(pts, 48, OUTLINE, smooth=True)
            self.line(pts, 36, CAT_FUR, smooth=True)
            self.circle(235 + sway, -250, 19, CAT_FUR_DARK, width=5)

        # Hind feet, body, belly, stripes
        for s in (-1, 1):
            self.ellipse(95 * s, -20, 60, 27, CAT_FUR)
        self.ellipse(0, -170, 150, 165, CAT_FUR)
        self.ellipse(0, -140, 92, 112, CAT_BELLY, outline=None)
        for s in (-1, 1):
            for y in (-230, -190, -150):
                self.line([148 * s, y, 112 * s, y + 6], 10, CAT_FUR_DARK)

        # Front leg resting on the floor (the other one is raised in these phases)
        resting = {"hiss": 1, "finger": -1, "bye": -1}.get(phase)
        if resting:
            self.cat_resting_leg(resting)

        # Ears
        for s in (-1, 1):
            b1, b2 = (140 * s, -420), (50 * s, -478)
            if ears_flat:
                tx, ty = 215 * s, -455
            else:
                twitch = 10 * math.sin(t * 20) if phase == "bye" and s > 0 else 0
                tx, ty = 118 * s, -548 + twitch
            self.poly([b1[0], b1[1], tx, ty, b2[0], b2[1]], fill=CAT_FUR, outline=OUTLINE,
                      width=max(2, 6 * self.u))
            cx_, cy_ = (b1[0] + tx + b2[0]) / 3, (b1[1] + ty + b2[1]) / 3
            inner = []
            for px_, py_ in (b1, (tx, ty), b2):
                inner.extend((cx_ + (px_ - cx_) * 0.55, cy_ + (py_ - cy_) * 0.55))
            self.poly(inner, fill=CAT_PINK, outline="")

        # Head, cheek tufts, forehead stripes, muzzle
        for s in (-1, 1):
            self.poly([150 * s, -390, 190 * s, -350, 152 * s, -335, 180 * s, -310, 140 * s, -300],
                      fill=CAT_FUR, outline=OUTLINE, width=max(2, 6 * self.u))
        self.ellipse(0, -370, 158, 125, CAT_FUR)
        for x1, x2 in ((0, 0), (-36, -29), (36, 29)):
            self.line([x1, -490, x2, -455], 10, CAT_FUR_DARK)
        self.ellipse(0, -322, 72, 46, CAT_BELLY, outline=None)

        self.draw_cat_face(t, phase)

        # Raised paws (in front of everything)
        if phase == "enter":
            for s in (-1, 1):
                self.cat_arm([95 * s, -250, 160 * s, -300, 175 * s, -370])
                self.cat_paw(175 * s, -385, open_paw=True)
        elif phase == "hiss":
            swipe = 25 * math.sin(t * 20)
            self.cat_arm([-95, -250, -175, -270, -205, -330 + swipe])
            self.cat_paw(-205, -340 + swipe, open_paw=True)
            for dx in (-22, 0, 22):
                x, y = -205 + dx, -385 + swipe - (6 if dx == 0 else 0)
                self.poly([x - 6, y + 8, x + 6, y + 8, x, y - 14], fill="white", outline=OUTLINE,
                          width=max(1, 3 * self.u))
        elif phase in ("finger", "laugh"):
            k = ease_out_back(clamp((t - C_HISS_END) / 0.3))
            jitter = 5 * math.sin(t * 45) if t - C_HISS_END < 0.5 else 0
            bob = 10 * math.sin(t * 18) if phase == "laugh" else 0
            fx, fy = 190 + jitter, -250 - 140 * clamp(k, 0, 1.2) + bob
            self.cat_arm([95, -250, 200, -250, fx, fy])
            self.middle_finger(fx, fy, clamp(k, 0, 1.15), t)
            if phase == "laugh":
                self.cat_arm([-95, -250, -150, -195, -55, -165])
                self.cat_paw(-55, -170)
        else:  # bye: waving open paw
            a = 0.6 * math.sin(t * 12)
            hx, hy = 195 + math.sin(a) * 100, -280 - math.cos(a) * 100
            self.cat_arm([95, -250, 195, -280, hx, hy])
            self.cat_paw(hx, hy - 10, open_paw=True)

    def draw_cat_face(self, t, phase):
        ex, ey = 62, -385
        if phase == "enter":
            for s in (-1, 1):
                self.ellipse(ex * s, ey, 36, 42, "white")
                self.circle(ex * s, ey + 4, 24, OUTLINE, outline=None)
                self.circle(ex * s + 9, ey - 8, 8, "white", outline=None)
        elif phase == "hiss":
            for s in (-1, 1):
                self.ellipse(ex * s, ey, 34, 28, CAT_EYE)
                self.ellipse(ex * s, ey, 6, 24, OUTLINE, outline=None)
                self.line([100 * s, ey - 58, 28 * s, ey - 34], 10, OUTLINE)
        elif phase == "finger":
            for s in (-1, 1):
                self.ellipse(ex * s, ey, 34, 26, CAT_EYE)
                self.circle(ex * s + 6, ey + 6, 13, OUTLINE, outline=None)
                self.ellipse(ex * s, ey + 5, 38, 31, CAT_FUR, outline=None, a0=math.pi, a1=math.tau)
                self.line([ex * s - 36, ey + 5, ex * s + 36, ey + 5], 6, OUTLINE)
            self.line([-95, ey - 42, -30, ey - 40], 9, OUTLINE)
            self.line([30, ey - 50, 62, ey - 66, 95, ey - 52], 9, OUTLINE, smooth=True)
        elif phase == "laugh":
            for s in (-1, 1):
                self.line([ex * s - 32, ey + 10, ex * s, ey - 20, ex * s + 32, ey + 10], 11, OUTLINE)
                self.ellipse(108 * s, -335, 22, 13, BLUSH, outline=None)
        else:  # bye
            for s in (-1, 1):
                self.line([ex * s - 30, ey - 4, ex * s, ey + 10, ex * s + 30, ey - 4], 9, OUTLINE,
                          smooth=True)

        # Nose
        self.poly([-15, -350, 15, -350, 0, -334], fill=CAT_PINK, outline=OUTLINE,
                  width=max(1, 3 * self.u))

        # Mouth
        if phase == "enter":
            self.line([0, -334, 0, -318], 5, OUTLINE)
            self.ellipse(0, -300, 12, 15, CAT_MOUTH)
        elif phase == "hiss":
            self.ellipse(0, -298, 44, 32, CAT_MOUTH)
            self.ellipse(0, -280, 18, 9, CAT_PINK, outline=None)
            for s in (-1, 1):
                self.poly([24 * s, -327, 10 * s, -327, 17 * s, -302], fill="white", outline=OUTLINE,
                          width=max(1, 3 * self.u))
        elif phase == "finger":
            self.line([0, -334, 0, -318], 5, OUTLINE)
            self.line([-32, -310, -10, -304, 10, -310, 40, -328], 6, OUTLINE, smooth=True)
        elif phase == "laugh":
            open_k = 0.4 + 0.6 * abs(math.sin(t * 20))
            ry = 40 * open_k
            self.ellipse(0, -322, 50, ry, CAT_MOUTH, a0=0, a1=math.pi)
            self.ellipse(0, -322 + ry * 0.62, 22, 10 * open_k + 2, CAT_PINK, outline=None)
        else:
            self.line([0, -334, 0, -318], 5, OUTLINE)
            self.line([-30, -310, -15, -300, 0, -316, 15, -300, 30, -310], 6, OUTLINE, smooth=True)

        # Whiskers (spread out when hissing)
        spread = 1.6 if phase == "hiss" else 1.0
        for s in (-1, 1):
            for dy in (-25, 0, 25):
                self.line([65 * s, -328 + dy * 0.3, 190 * s, -328 + dy * spread], 4, OUTLINE)

    # ----- per frame
    def phase_at(self, t):
        start = 0.0
        for name, end in self.theme["phases"]:
            if t < end:
                return name, start
            start = end
        name = self.theme["phases"][-1][0]
        return name, start

    def pose(self, t, phase):
        """Set rotation/squash for the character; return (offset_y, shake_x, shake_y)."""
        u = self.u
        self.ang, self.sx, self.sy = 0.0, 1.0, 1.0
        oy = shake_x = shake_y = 0.0
        if phase == "enter":
            p = clamp(t / T_ENTER_END)
            # Fall from above the screen, then small bounces after the first touch-down
            height = self.h * 1.1 if p < 1 / 2.75 else self.h * 0.35
            oy = -(1 - ease_out_bounce(p)) * height
            return oy, 0.0, 0.0
        if t < T_ENTER_END + 0.25:   # squash after landing
            sq = 0.12 * math.sin(math.pi * clamp((t - T_ENTER_END) / 0.25))
            self.sx, self.sy = 1 + sq, 1 - sq
        if phase == "laugh":
            self.ang = 0.12 * math.sin(t * 9)
            oy = -abs(math.sin(t * 16)) * 26 * u
            shake_x = self.rng.uniform(-6, 6) * u
            shake_y = self.rng.uniform(-6, 6) * u
        elif phase == "hiss":
            self.sx *= 1.05
            shake_x = self.rng.uniform(-3, 3) * u
        elif phase in ("wag", "finger"):
            self.ang = 0.04 * math.sin(t * (8 if phase == "wag" else 3))
        else:
            self.ang = 0.05 * math.sin(t * 6)
        return oy, shake_x, shake_y

    def gif_box(self):
        """Area for the custom GIF: everything above the countdown bar."""
        return self.w * 0.96, self.h * 0.84

    def draw_gif(self, t):
        c, g = self.c, self.gif
        c.delete("dyn")
        local = t % g["total"]
        idx = 0
        while idx < len(g["ends"]) - 1 and local >= g["ends"][idx]:
            idx += 1
        if self.gif_item is None:
            c.create_rectangle(0, 0, self.w, self.h, fill=BG_TOP, outline="")
            self.gif_item = c.create_image(self.w / 2, self.h * 0.44, image=g["photos"][idx])
        else:
            c.itemconfigure(self.gif_item, image=g["photos"][idx])
        self.draw_lock_bar(t)

    def draw(self, t):
        if self.gif:
            self.draw_gif(t)
            return
        dt = clamp(t - self.last_t, 0.0, 0.1)
        self.last_t = t
        c, u, th = self.c, self.u, self.theme
        c.delete("dyn")
        phase, phase_start = self.phase_at(t)

        # Background rays and floor
        self.draw_rays(t, clamp((t - 0.6) / 0.5) * (1.0 if phase != th["calm_phase"] else 0.7))
        self.draw_floor()

        oy, shake_x, shake_y = self.pose(t, phase)
        self.rx = self.cx + shake_x
        self.ry = self.ground + oy + shake_y

        # Shadow (shrinks while the character is in the air)
        air = clamp(-oy / (self.h * 0.6))
        sw = 190 * u * (1 - 0.6 * air)
        c.create_oval(self.cx - sw, self.ground - 14 * u, self.cx + sw, self.ground + 14 * u,
                      fill="#0b0820", outline="", tags="dyn")

        # Landing dust
        if T_LAND <= t < T_LAND + 0.5:
            k = (t - T_LAND) / 0.5
            for i in range(8):
                a = math.pi + i * math.pi / 7
                d = (60 + 260 * k) * u
                r = (30 - 22 * k) * u
                x = self.cx + math.cos(a) * d
                y = self.ground - 10 * u + math.sin(a) * d * 0.25
                c.create_oval(x - r, y - r, x + r, y + r,
                              fill=mix_color("#b9a9e6", FLOOR, k), outline="", tags="dyn")

        th["draw"](self, t, phase)

        # Pop-up "!" next to the head
        if T_LAND <= t < T_ENTER_END + 0.2:
            k = ease_out_back(clamp((t - T_LAND) / 0.2))
            x, y = self.P(-240, -560)
            self.text(x, y, "!", 130 * u * k, YELLOW, angle=15)

        # Confetti bursts
        for at in th["bursts"]:
            if t >= at and at not in self.bursts:
                self.bursts.add(at)
                hx, hy = self.P(0, -450)
                self.burst(hx, hy, 45, t)
                self.burst(self.w * 0.08, self.ground, 25, t)
                self.burst(self.w * 0.92, self.ground, 25, t)
        self.draw_particles(dt)

        # Floating laugh words
        if phase == "laugh" and t >= self.next_ha:
            self.next_ha = t + 0.21
            side = self.rng.choice((-1, 1))
            self.has.append({
                "t0": t, "x": self.cx + side * self.rng.uniform(280, 540) * u,
                "y": self.ground - self.rng.uniform(250, 520) * u,
                "px": self.rng.uniform(60, 100) * u, "ang": self.rng.uniform(-25, 25),
                "word": self.rng.choice(th["laugh_words"]),
                "color": self.rng.choice((YELLOW, BLUSH, EYE, ACCENT))})
        live = []
        for hdat in self.has:
            age = t - hdat["t0"]
            if age > 0.9:
                continue
            live.append(hdat)
            k = ease_out_back(clamp(age / 0.2))
            fade = clamp((0.9 - age) / 0.3)
            self.text(hdat["x"], hdat["y"] - age * 120 * u, hdat["word"], hdat["px"] * k,
                      mix_color(BG_BOTTOM, hdat["color"], fade), angle=hdat["ang"],
                      shadow=mix_color(BG_BOTTOM, OUTLINE, fade))
        self.has = live

        # Speech bubble
        if phase in th["bubbles"]:
            text, prefer = th["bubbles"][phase]
            self.bubble(text, phase_start + 0.1, t, prefer)

        # Title (shrunk to fit narrow monitors)
        title = th["titles"][phase]
        tp = ease_out_back(clamp((t - max(phase_start, 0.15)) / 0.3))
        px = self.h * 0.085
        px = min(px, self.w * 0.9 / max(0.1, self.text_width_ratio(title)))
        px *= max(0.05, tp) * (1 + 0.04 * math.sin(t * 9))
        self.text(self.w / 2, self.h * 0.1, title, px, "white",
                  angle=math.sin(t * 5) * 4, shadow=ACCENT)

        self.draw_lock_bar(t)

    def draw_lock_bar(self, t):
        c, u = self.c, self.u
        left = max(0.0, DURATION - t)
        bw, bh = min(self.w * 0.5, 900 * u), max(10, 22 * u)
        x1, y1 = (self.w - bw) / 2, self.h * 0.92
        c.create_polygon(rounded_rect_points(x1, y1, x1 + bw, y1 + bh, bh / 2), smooth=True,
                         fill="#0b0820", outline=FLOOR_EDGE, width=2, tags="dyn")
        fill_w = bw * clamp(t / DURATION)
        if fill_w > bh:
            c.create_polygon(rounded_rect_points(x1, y1, x1 + fill_w, y1 + bh, bh / 2),
                             smooth=True, fill=mix_color(ACCENT, "#ff4d6d", clamp(t / DURATION)),
                             outline="", tags="dyn")
        label = "Locking in %d..." % math.ceil(left) if left > 0 else "Locked. Bye!"
        c.create_text(self.w / 2, y1 - bh * 1.1, text=label, font=font(max(14, 30 * u)),
                      fill="#d9d2ff", tags="dyn")


THEMES = {
    "robot": {
        "draw": Scene.draw_robot,
        "phases": [("enter", T_ENTER_END), ("wag", T_WAG_END), ("laugh", T_LAUGH_END),
                   ("wave", float("inf"))],
        "titles": {"enter": "HEY!", "wag": "HANDS OFF!", "laugh": "GOTCHA!", "wave": "NICE TRY!"},
        "bubbles": {"wag": ("Nope! Hands off, human!", 0),
                    "wave": ("Bye-bye! Locking now...", 0)},
        "bursts": (T_WAG_END, T_WAG_END + 1.0),
        "laugh_words": ("HA",),
        "calm_phase": "wave",
    },
    "cat": {
        "draw": Scene.draw_cat,
        "phases": [("enter", C_ENTER_END), ("hiss", C_HISS_END), ("finger", C_FINGER_END),
                   ("laugh", C_LAUGH_END), ("bye", float("inf"))],
        "titles": {"enter": "HEY!", "hiss": "PAWS OFF!", "finger": "THIS ONE'S FOR YOU",
                   "laugh": "HAHAHA!", "bye": "NICE TRY!"},
        "bubbles": {"hiss": ("Hssss! Paws off, human!", 0),
                    "finger": ("Mrrrow... take this.", -1),
                    "bye": ("Bye-bye, loser!", -1)},
        "bursts": (C_HISS_END + 0.15, C_FINGER_END),
        "laugh_words": ("HA", "HEHE", "MEOW"),
        "calm_phase": "bye",
    },
}


# ---------------------------------------------------------------- main

def main():
    enable_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    geoms = monitor_geometries() or [(0, 0, root.winfo_screenwidth(), root.winfo_screenheight())]
    scenes = [Scene(root, x, y, w, h, seed=i) for i, (x, y, w, h) in enumerate(geoms)]
    for s in scenes:
        s.win.lift()
    root.update()
    root.after(100, scenes[0].win.focus_force)

    frames = load_gif(os.path.join(HERE, GIF_FILE))
    if frames:
        try:
            boxes = {}
            for s in scenes:
                boxes.setdefault(tuple(int(v) for v in s.gif_box()), []).append(s)
            for (bw, bh), group in boxes.items():
                prepared = prepare_gif(frames, bw, bh, GIF_MEMORY_BUDGET / len(boxes), root)
                for s in group:
                    s.gif = prepared
        except Exception as exc:
            print("guard-animation: cannot show %s: %s" % (GIF_FILE, exc), file=sys.stderr)
            for s in scenes:
                s.gif = None
        frames = None

    player = play_sound()

    def shutdown(*_):
        if player and player.poll() is None:
            player.kill()
        os._exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    start = time.monotonic()

    def frame():
        t = time.monotonic() - start
        if t > SAFETY_TIMEOUT:
            shutdown()
        for s in scenes:
            s.draw(t)
        root.after(int(1000 / FPS), frame)

    frame()
    root.mainloop()


if __name__ == "__main__":
    main()
