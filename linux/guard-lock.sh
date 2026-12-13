#!/bin/bash
# guard-lock.sh - user-level launcher (bind this to the keyboard shortcut).
# Runs the X11 input guard, shows the prank animation when someone
# touches the keyboard/mouse; the guard then locks the session.

# The other scripts are expected in the same folder as this launcher
DIR="$(dirname "$(readlink -f "$0")")"
GUARD="$DIR/guard-grab.py"
ANIMATION="$DIR/guard-animation.py"
RUNDIR="${XDG_RUNTIME_DIR:-/tmp}"
PIDFILE="$RUNDIR/guard-lock.pid"
LOGFILE="$RUNDIR/guard-lock.log"

# Only one guard at a time
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    exit 0
fi
echo $$ > "$PIDFILE"

anim_pid=""
cleanup() {
    [ -n "$anim_pid" ] && kill "$anim_pid" 2>/dev/null
    rm -f "$PIDFILE"
}
trap cleanup EXIT

notify-send -t 2000 "Guard" "Arming in 3s - hands off!" 2>/dev/null

armed=0
while IFS= read -r line; do
    case "$line" in
        ARMED)
            armed=1
            ;;
        TOUCHED)
            python3 "$ANIMATION" 2>>"$LOGFILE" &
            anim_pid=$!
            ;;
    esac
done < <(python3 "$GUARD" 2>"$LOGFILE")

if [ "$armed" -eq 0 ]; then
    notify-send "Guard" "Could not start. See $LOGFILE" 2>/dev/null
fi
