# guard-lock

A "hands off" guard for **Linux (GNOME on X11)** and **Windows**. Press a
hotkey and walk away: the first time anyone touches the keyboard or mouse, a
cartoon cat drops onto every monitor, hisses at them, gives them the middle
finger, laughs, and then the session locks and asks for your password.

Prefer something family-friendly? Set `THEME = "robot"` in
`guard-animation.py` for a robot that wags its finger and laughs instead.
Or play [any GIF you like](#use-your-own-gif).

The touch itself is swallowed, so the key press or click never reaches the
app that was open on your screen.

## Repository layout

```
guard-animation.py      shared full-screen animation with sound (Tk)
linux/guard-grab.py     Linux guard: grabs keyboard and pointer via X11
linux/guard-lock.sh     Linux launcher, bound to a keyboard shortcut
windows/guard-lock.pyw  Windows guard: low-level input hooks + launcher
```

## How it works

1. You press the shortcut. After a 3-second grace period the guard arms and
   starts swallowing all keyboard and mouse input.
2. On the first key press, click or mouse move, the guard starts
   `guard-animation.py`: a full-screen animation with sound, one window per
   monitor.
3. Input stays blocked for 5 seconds while the animation plays. Then the
   guard unblocks input and locks the session.

### Coming back yourself: skip the animation

Press **`Ctrl+Shift+L`** before touching the mouse. The guard locks the
session right away, without the animation or sound, and you type your
password as usual. Pressing it while the animation is playing skips the
rest of it. Wait for the password screen to appear before typing.

The skip key only locks faster; it never unlocks anything, so it is safe if
someone else presses it. After a lone `Ctrl` or `Shift` press the guard waits
0.6 seconds for the rest of the combination before starting the animation.

No administrator or root access is needed on either platform. If the guard
crashes or is killed, the system releases the input automatically.

---

## Linux

### Requirements

- **GNOME on X11.** Check with `echo $XDG_SESSION_TYPE`, which should print
  `x11`.
- Python 3.8+ with Tk and python-xlib:

  ```bash
  sudo apt install python3-xlib python3-tk
  ```

- For sound: `paplay`, `pw-play` or `aplay` (present on a standard Ubuntu
  desktop). Without them the animation still runs, silently.

### Install

```bash
git clone https://github.com/ard9/guard-lock.git
cd guard-lock
mkdir -p ~/bin
cp guard-animation.py linux/guard-grab.py linux/guard-lock.sh ~/bin/
chmod +x ~/bin/guard-lock.sh
```

Add a keyboard shortcut in **Settings → Keyboard → View and Customize
Shortcuts → Custom Shortcuts → +**:

| Field    | Value                                   |
|----------|-----------------------------------------|
| Name     | `Guard Lock`                            |
| Command  | `/home/YOUR_USER/bin/guard-lock.sh`     |
| Shortcut | e.g. `Super+Shift+G`                    |

Use the full path in the command field; `~` does not work there.

`~/bin` is only an example: the three files can live in any folder, as long
as they stay together and `guard-lock.sh` is executable (`chmod +x`).

In VMware, avoid shortcuts that use `Ctrl+Alt`, because VMware uses that
combination to release the mouse and keyboard from the virtual machine.

### Troubleshooting

```bash
cat /run/user/$(id -u)/guard-lock.log
```

### Uninstall

Remove the keyboard shortcut, then:

```bash
rm ~/bin/guard-animation.py ~/bin/guard-grab.py ~/bin/guard-lock.sh
rm -rf ~/.cache/guard-lock
```

---

## Windows

### Requirements

- Windows 10 or 11.
- Python 3.8+ from [python.org](https://www.python.org/downloads/windows/)
  (keep "tcl/tk and IDLE" selected during setup) or from the Microsoft Store.
  Nothing else needs to be installed; sound uses the built-in `winsound`.

### Install

1. Download the repository (**Code → Download ZIP**) and extract it to a
   permanent folder, for example `C:\Tools\guard-lock`. Keep the folder
   layout: `windows\guard-lock.pyw` looks for `guard-animation.py` in its own
   folder or the folder above it.
2. Open the `windows` folder, right-click `guard-lock.pyw` and choose
   **Show more options → Send to → Desktop (create shortcut)**.
3. Right-click the new shortcut on the desktop → **Properties**. Click the
   **Shortcut key** field and press a letter, e.g. `G`. Windows turns it into
   `Ctrl + Alt + G`. Click **OK**.

Shortcut keys only work for shortcuts on the desktop or in the Start menu.
If double-clicking the shortcut opens a code editor instead of running it,
set its **Target** to `pythonw.exe "C:\Tools\guard-lock\windows\guard-lock.pyw"`.

### Troubleshooting

Errors are written to `%LOCALAPPDATA%\guard-lock\guard-lock.log`. Paste that
path into the Explorer address bar to open it.

If the guard ever seems stuck, press `Ctrl+Alt+Del`, open **Task Manager**
and end the `pythonw.exe` process. Windows removes the input hooks as soon
as the process ends.

### Uninstall

Delete the desktop shortcut, the folder you extracted, and
`%LOCALAPPDATA%\guard-lock`.

---

## Use your own GIF

Instead of the drawn cat or robot, the guard can play any animated GIF, for
example one you downloaded from a GIF site.

1. Install Pillow:
   - Linux: `sudo apt install python3-pil python3-pil.imagetk`
   - Windows: `py -m pip install pillow`
2. Save the GIF as **`prank.gif`** in the same folder as
   `guard-animation.py`.
3. Optional: save a sound as **`prank.wav`** in the same folder. Without it,
   the synthesized sound of the current `THEME` plays.

The GIF is scaled to fit each monitor without cropping, loops until the
session locks, and shows the countdown bar underneath. Very long GIFs are
played with fewer frames to keep memory use reasonable. If Pillow is missing
or the file cannot be read, the drawn animation is used instead.

`prank.gif` and `prank.wav` are listed in `.gitignore`, so your files stay on
your machine. Most GIFs online belong to someone else; only share ones you
have the right to share.

## Configuration

| Setting    | File                                            | Default | Meaning                                    |
|------------|-------------------------------------------------|---------|--------------------------------------------|
| `GRACE`    | `linux/guard-grab.py`, `windows/guard-lock.pyw` | `3.0`   | Seconds before the guard arms              |
| `HOLD`     | `linux/guard-grab.py`, `windows/guard-lock.pyw` | `5.0`   | Seconds input stays blocked before locking |
| `SKIP_KEY` | `linux/guard-grab.py`, `windows/guard-lock.pyw` | `l`     | Letter for the `Ctrl+Shift+…` skip key     |
| `DURATION` | `guard-animation.py`                            | `5.0`   | Animation length; keep equal to `HOLD`     |
| `THEME`    | `guard-animation.py`                            | `"cat"` | `"cat"` (rude) or `"robot"` (polite)       |
| `GIF_FILE` | `guard-animation.py`                            | `"prank.gif"` | Your own GIF (see above)             |

The sound is synthesized on the first run and cached (`~/.cache/guard-lock/`
on Linux, `%LOCALAPPDATA%\guard-lock\` on Windows). If you change the sound
code, bump `SOUND_VERSION` in `guard-animation.py` so the cache is rebuilt.

## Limitations

- **It is a deterrent, not a security boundary.** Until someone touches the
  machine, your session is unlocked. Use the normal lock (`Super+L` /
  `Win+L`) when you need real protection.
- **Linux: X11 only.** On Wayland, regular applications cannot grab the
  keyboard and pointer, so the guard will not arm.
- **Windows:** `Ctrl+Alt+Del` cannot be blocked by any application; it opens
  the Windows security screen, which is harmless here. While an app running
  as administrator (for example Task Manager) is in the foreground, Windows
  hides its input from the guard.
- A mouse or touchpad that reports tiny movements on its own can trigger the
  guard right after it arms.
- On-screen text is in English: Tk does not shape right-to-left scripts such
  as Persian correctly.

## License

[MIT](LICENSE)
