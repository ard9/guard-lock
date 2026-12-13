# guard-lock

A "hands off" guard for Ubuntu (GNOME on X11). Press a hotkey and walk away:
the first time anyone touches the keyboard or mouse, a cartoon robot appears
on every monitor, wags its finger, laughs at them, and then the session locks
and asks for your password.

The touch itself is swallowed, so the key press or click never reaches the
app that was open on your screen.

## How it works

1. **`guard-lock.sh`** is the launcher you bind to a keyboard shortcut.
2. After a 3-second grace period, **`guard-grab.py`** grabs the keyboard and
   pointer at the X server level. Every input now goes to the guard instead
   of your apps, whatever device or virtual-machine driver it comes from.
3. On the first key press, click or mouse move, the launcher starts
   **`guard-animation.py`**: a full-screen animation with sound, one window
   per monitor.
4. Input stays blocked for 5 seconds while the animation plays. Then the
   guard releases the grab and runs `loginctl lock-session`.

No root access is needed. If the guard crashes or is killed, the X server
releases the grab automatically.

## Requirements

- Ubuntu (or another distro) with **GNOME on X11**. Check with
  `echo $XDG_SESSION_TYPE`, which should print `x11`.
- Python 3.8+ with Tk and python-xlib:

  ```bash
  sudo apt install python3-xlib python3-tk
  ```

- For sound: `paplay`, `pw-play` or `aplay` (present on a standard Ubuntu
  desktop). Without them the animation still runs, silently.

## Install

```bash
git clone https://github.com/ard9/guard-lock.git
cd guard-lock
mkdir -p ~/bin
cp guard-grab.py guard-animation.py guard-lock.sh ~/bin/
chmod +x ~/bin/guard-lock.sh
```

Then add a keyboard shortcut in **Settings → Keyboard → View and Customize
Shortcuts → Custom Shortcuts → +**:

| Field    | Value                                   |
|----------|-----------------------------------------|
| Name     | `Guard Lock`                            |
| Command  | `/home/YOUR_USER/bin/guard-lock.sh`     |
| Shortcut | e.g. `Super+Shift+G`                    |

Use the full path in the command field; `~` does not work there.

In VMware, avoid shortcuts that use `Ctrl+Alt`, because VMware uses that
combination to release the mouse and keyboard from the virtual machine.

## Usage

Press the shortcut, take your hands off the keyboard and mouse, and wait 3
seconds. A notification says when the guard is arming. From then on, any
touch triggers the animation and locks the session.

If nothing happens, check the log:

```bash
cat /run/user/$(id -u)/guard-lock.log
```

## Configuration

| Setting         | File                  | Default | Meaning                                      |
|-----------------|-----------------------|---------|----------------------------------------------|
| `GRACE`         | `guard-grab.py`       | `3.0`   | Seconds before the guard arms                |
| `HOLD`          | `guard-grab.py`       | `5.0`   | Seconds input stays blocked before locking   |
| `DURATION`      | `guard-animation.py`  | `5.0`   | Animation length; keep equal to `HOLD`       |

The sound is synthesized on the first run and cached in
`~/.cache/guard-lock/`. If you change the sound code, bump `SOUND_VERSION` in
`guard-animation.py` so the cache is rebuilt.

## Limitations

- **X11 only.** On Wayland, regular applications cannot grab the keyboard and
  pointer, so the guard will not arm.
- **It is a deterrent, not a security boundary.** Until someone touches the
  machine, your session is unlocked. Use the normal lock (`Super+L`) when you
  need real protection.
- Between releasing the grab and the lock screen appearing there is a very
  short gap. Keys pressed during that gap land in the animation window, not
  in your apps.
- On-screen text is in English: Tk does not shape right-to-left scripts such
  as Persian correctly.

## Uninstall

Remove the keyboard shortcut, then:

```bash
rm ~/bin/guard-grab.py ~/bin/guard-animation.py ~/bin/guard-lock.sh
rm -rf ~/.cache/guard-lock
```

## License

[MIT](LICENSE)
