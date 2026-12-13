"""guard-lock for Windows.

Bind a shortcut key to this file (see README). After a short grace period it
installs low-level keyboard and mouse hooks that swallow all input. On the
first key press, click or mouse move it starts the prank animation, keeps
input blocked for HOLD seconds, then locks the workstation.

Uses only the Python standard library. Runs as the normal user.
If this process crashes or is ended, Windows removes the hooks automatically.
Errors are written to %LOCALAPPDATA%\\guard-lock\\guard-lock.log.
"""
import ctypes
import os
import subprocess
import sys
import time
import traceback
from ctypes import wintypes

GRACE = 3.0          # seconds before arming, so the shortcut keys can be released
NOTICE = 2.0         # seconds the "arming" notice stays on screen (must be < GRACE)
HOLD = 5.0           # seconds input stays blocked after a touch (keep equal to DURATION in guard-animation.py)
RELEASE_DELAY = 1.0  # keep the animation up while the lock screen appears
TIMER_MS = 50

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
HC_ACTION = 0
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_APP = 0x8000
ERROR_ALREADY_EXISTS = 183
MUTEX_NAME = "Local\\guard-lock-single-instance"

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
user32.GetMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.SetTimer.argtypes = (wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p)
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = (wintypes.HWND, ctypes.c_size_t)
user32.KillTimer.restype = wintypes.BOOL
user32.LockWorkStation.restype = wintypes.BOOL
kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
kernel32.CreateMutexW.restype = wintypes.HANDLE

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or HERE, "guard-lock")
LOG_FILE = os.path.join(LOG_DIR, "guard-lock.log")

state = {"touched_at": None, "thread_id": 0}


def log(message):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except OSError:
        pass


def register_touch():
    if state["touched_at"] is None:
        state["touched_at"] = time.monotonic()
        # Wake the message loop right away; the hook itself must return quickly.
        user32.PostThreadMessageW(state["thread_id"], WM_APP, 0, 0)


def keyboard_proc(n_code, w_param, l_param):
    if n_code == HC_ACTION:
        # Count only key presses, so releasing the shortcut keys late does not trigger.
        if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
            register_touch()
        return 1  # swallow the event
    return user32.CallNextHookEx(None, n_code, w_param, l_param)


def mouse_proc(n_code, w_param, l_param):
    if n_code == HC_ACTION:
        register_touch()
        return 1  # swallow the event
    return user32.CallNextHookEx(None, n_code, w_param, l_param)


# Keep references so the callbacks are not garbage collected while hooked.
KEYBOARD_PROC = HOOKPROC(keyboard_proc)
MOUSE_PROC = HOOKPROC(mouse_proc)


def show_notice(seconds):
    """Small, temporary 'arming' message in the bottom-right corner."""
    try:
        import tkinter as tk
        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        tk.Label(root, text="Guard arming in %d s - hands off!" % round(GRACE),
                 font=("Segoe UI", 12, "bold"), bg="#2b2140", fg="white",
                 padx=18, pady=10).pack()
        root.update_idletasks()
        x = root.winfo_screenwidth() - root.winfo_width() - 24
        y = root.winfo_screenheight() - root.winfo_height() - 72
        root.geometry("+%d+%d" % (x, y))
        root.after(int(seconds * 1000), root.destroy)
        root.mainloop()
    except Exception:
        log("notice failed:\n" + traceback.format_exc())


def find_animation():
    for path in (os.path.join(HERE, "guard-animation.py"),
                 os.path.join(os.path.dirname(HERE), "guard-animation.py")):
        if os.path.exists(path):
            return path
    return None


def start_animation():
    path = find_animation()
    if path is None:
        log("guard-animation.py not found next to this script or in its parent folder")
        return None
    exe = sys.executable
    windowed = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(windowed):
        exe = windowed  # no console window
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        err = open(LOG_FILE, "a", encoding="utf-8")
        return subprocess.Popen([exe, path], stdout=subprocess.DEVNULL, stderr=err)
    except OSError:
        log("could not start animation:\n" + traceback.format_exc())
        return None


def run_guard():
    state["thread_id"] = kernel32.GetCurrentThreadId()
    hmod = kernel32.GetModuleHandleW(None)
    kb_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, KEYBOARD_PROC, hmod, 0)
    ms_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, MOUSE_PROC, hmod, 0)
    if not kb_hook or not ms_hook:
        log("could not install input hooks (error %d)" % ctypes.get_last_error())
        for hook in (kb_hook, ms_hook):
            if hook:
                user32.UnhookWindowsHookEx(hook)
        return False, None

    timer = user32.SetTimer(None, 0, TIMER_MS, None)
    animation = None
    msg = wintypes.MSG()
    try:
        while True:
            result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if result in (0, -1):
                break
            touched_at = state["touched_at"]
            if touched_at is None:
                continue
            if animation is None:
                animation = start_animation()
            if time.monotonic() - touched_at >= HOLD:
                break
    finally:
        if timer:
            user32.KillTimer(None, timer)
        user32.UnhookWindowsHookEx(kb_hook)
        user32.UnhookWindowsHookEx(ms_hook)
    return state["touched_at"] is not None, animation


def main():
    mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if mutex and ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return 0  # another guard is already running

    show_notice(NOTICE)
    time.sleep(max(0.0, GRACE - NOTICE))

    touched, animation = run_guard()
    if touched:
        if not user32.LockWorkStation():
            log("LockWorkStation failed (error %d)" % ctypes.get_last_error())
        time.sleep(RELEASE_DELAY)
    if animation is not None and animation.poll() is None:
        animation.terminate()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        log("crashed:\n" + traceback.format_exc())
        sys.exit(1)
