#!/system/bin/sh
# Text expander + Cmd/Alt+Space app search; runs te.py from the repo checkout (Termux, available after first unlock).
PY=/data/data/com.termux/files/usr/bin/python3
DIR=/data/data/com.termux/files/home/git/android-evdev-text-expander
(
  until [ -x "$PY" ] && [ -r "$DIR/te.py" ]; do sleep 5; done
  cd "$DIR" && HOME=/data/data/com.termux/files/home exec "$PY" te.py >>te.log 2>&1
) &
