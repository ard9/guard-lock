#!/usr/bin/env python3
"""X11 input guard. Runs as the normal user (no root needed).

Grabs the keyboard and pointer at the X server level, so every input reaches
this script instead of other applications, whatever device or VM driver it
comes from. Protocol on stdout, one word per line:
  ARMED    - keyboard and pointer are grabbed
  TOUCHED  - first input received; input stays blocked
After HOLD seconds the grab is released and the session is locked.

Skip key: Ctrl+Shift+SKIP_KEY locks the session right away, without the
animation (before it starts or while it plays). It never unlocks anything.

If this script crashes or is killed, the X server releases the grab itself.
"""
import select
import subprocess
import sys
import time

from Xlib import X, XK, display

GRACE = 3.0          # seconds before grabbing, so the hotkey can be released
HOLD = 5.0           # seconds input stays blocked after a touch (keep equal to DURATION in guard-animation.py)
RELEASE_DELAY = 1.0  # stay alive after locking so the animation covers the screen until the lock screen is up
GRAB_RETRY = 2.0     # seconds to keep retrying if another app holds the grab (e.g. an open menu)
SKIP_KEY = "l"       # Ctrl+Shift+this letter skips the animation and locks at once
COMBO_WAIT = 0.6     # after a lone Ctrl/Shift press, wait this long for the skip combo

POINTER_MASK = X.ButtonPressMask | X.ButtonReleaseMask | X.PointerMotionMask
SKIP_KEYSYM = XK.string_to_keysym(SKIP_KEY)
MODIFIER_KEYSYMS = {XK.XK_Control_L, XK.XK_Control_R, XK.XK_Shift_L, XK.XK_Shift_R}

# Event kinds, ordered by priority
NOTHING, MODIFIER, TOUCH, SKIP = 0, 1, 2, 3


def emit(word):
    print(word, flush=True)


def grab(disp, root):
    deadline = time.monotonic() + GRAB_RETRY
    while True:
        kb = root.grab_keyboard(False, X.GrabModeAsync, X.GrabModeAsync, X.CurrentTime)
        if kb == X.GrabSuccess:
            ptr = root.grab_pointer(False, POINTER_MASK, X.GrabModeAsync, X.GrabModeAsync,
                                    X.NONE, X.NONE, X.CurrentTime)
            if ptr == X.GrabSuccess:
                return True
            disp.ungrab_keyboard(X.CurrentTime)
            disp.flush()
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


def classify(disp, ev):
    if ev.type == X.KeyPress:
        keysym = disp.keycode_to_keysym(ev.detail, 0)
        if (keysym == SKIP_KEYSYM and ev.state & X.ControlMask
                and ev.state & X.ShiftMask):
            return SKIP
        if keysym in MODIFIER_KEYSYMS:
            return MODIFIER
        return TOUCH
    if ev.type in (X.ButtonPress, X.MotionNotify):
        return TOUCH
    return NOTHING


def wait_events(disp, timeout):
    """Wait up to `timeout` seconds (None = forever) and discard events.
    Return the highest-priority kind of event seen."""
    if not disp.pending_events():
        readable, _, _ = select.select([disp.fileno()], [], [], timeout)
        if not readable:
            return NOTHING
    seen = NOTHING
    while disp.pending_events():
        seen = max(seen, classify(disp, disp.next_event()))
    return seen


def block_for(disp, seconds):
    """Keep swallowing input for `seconds`. Return True if the skip combo was pressed."""
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        if wait_events(disp, left) == SKIP:
            return True
    return False


def wait_for_touch(disp):
    """Block until someone touches the machine. Return True for the skip combo."""
    pending_until = None
    while True:
        timeout = None if pending_until is None else max(0.0, pending_until - time.monotonic())
        kind = wait_events(disp, timeout)
        if kind == SKIP:
            return True
        if kind == TOUCH:
            return False
        if kind == MODIFIER and pending_until is None:
            pending_until = time.monotonic() + COMBO_WAIT
        if pending_until is not None and time.monotonic() >= pending_until:
            return False


def main():
    time.sleep(GRACE)
    try:
        disp = display.Display()
    except Exception as exc:
        print("guard-grab: cannot connect to X display: %s" % exc, file=sys.stderr)
        return 1
    root = disp.screen().root
    if not grab(disp, root):
        print("guard-grab: keyboard/pointer are held by another application", file=sys.stderr)
        return 1
    emit("ARMED")
    if not wait_for_touch(disp):
        emit("TOUCHED")
        block_for(disp, HOLD)
    disp.ungrab_keyboard(X.CurrentTime)
    disp.ungrab_pointer(X.CurrentTime)
    disp.sync()
    subprocess.run(["loginctl", "lock-session"], check=False)
    time.sleep(RELEASE_DELAY)
    return 0


if __name__ == "__main__":
    sys.exit(main())
