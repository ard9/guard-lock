#!/usr/bin/env python3
"""X11 input guard. Runs as the normal user (no root needed).

Grabs the keyboard and pointer at the X server level, so every input reaches
this script instead of other applications, whatever device or VM driver it
comes from. Protocol on stdout, one word per line:
  ARMED    - keyboard and pointer are grabbed
  TOUCHED  - first input received; input stays blocked
After HOLD seconds the grab is released and the session is locked.
If this script crashes or is killed, the X server releases the grab itself.
"""
import select
import subprocess
import sys
import time

from Xlib import X, display

GRACE = 3.0          # seconds before grabbing, so the hotkey can be released
HOLD = 5.0           # seconds input stays blocked after a touch (keep equal to DURATION in guard-animation.py)
RELEASE_DELAY = 1.0  # stay alive after locking so the animation covers the screen until the lock screen is up
GRAB_RETRY = 2.0     # seconds to keep retrying if another app holds the grab (e.g. an open menu)

TOUCH_EVENTS = (X.KeyPress, X.ButtonPress, X.MotionNotify)
POINTER_MASK = X.ButtonPressMask | X.ButtonReleaseMask | X.PointerMotionMask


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


def wait_events(disp, timeout):
    """Wait up to `timeout` seconds (None = forever) and discard events.
    Return True if a real input event was seen."""
    if not disp.pending_events():
        readable, _, _ = select.select([disp.fileno()], [], [], timeout)
        if not readable:
            return False
    seen = False
    while disp.pending_events():
        if disp.next_event().type in TOUCH_EVENTS:
            seen = True
    return seen


def block_for(disp, seconds):
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        wait_events(disp, left)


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
    while not wait_events(disp, None):
        pass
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
