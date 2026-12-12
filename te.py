#!/usr/bin/env python3
"""Root text expander for hardware keyboards (book cover / Bluetooth).

Grabs every real keyboard in /dev/input, mirrors it through a uinput clone, and when the
typed tail matches a trigger in snippets.json sends N backspaces + the replacement.
Run as root:  su -c 'python3 te.py'        Self-test: su -c 'python3 te.py --selftest'
"""
import contextlib, fcntl, glob, io, json, os, select, signal, struct, subprocess, sys, tempfile, threading, time

EV = "llHHi"  # struct input_event on 64-bit
EV_SYN, EV_KEY = 0, 1
BS, SPACE, CAPS, SHIFTL = 14, 57, 58, 42
SHIFTS = {42, 54}
MODS = {29, 97, 56, 100, 125, 126}  # ctrl, alt, meta
HOTMODS = {56, 100, 125, 126}  # alt, meta: +Space opens the launcher
FINDER = ["/system/bin/am", "start", "-n", "com.sec.android.app.launcher/.search.SearchActivity"]
SNIPPETS = os.path.expanduser("~/.config/textexpander/snippets.json")
# needs the Termux:API app; its binary, not the termux-clipboard-set sh wrapper, so a timeout kills it instead of orphaning it
CLIP = ["/data/data/com.termux/files/usr/libexec/termux-api", "Clipboard", "-e", "api_version", "2", "--ez", "set", "true"]
API_ON = ["/system/bin/pm", "enable", "com.termux.api"]  # Samsung's AutoDisableHandler disables it when it looks unused
CTRL, KEY_V = 29, 47
REMAP = {122: 158, 99: 111}  # Lang (KEY_HANGEUL) -> Back, Screenshot (SYSRQ) -> Delete; Vendor_04e8.kl: 158 BACK, 111 FORWARD_DEL
PASTE_OVER = 1000  # chars; typing scrambled at ~1200 in a WebView app, paste overwrites the clipboard
# One UI Home's Alt+Tab list starts with nothing focused until loaded; an Alt release before that switches nothing,
# so a quick Alt+Tab tap did nothing. Its repository logs this line once the list is loaded.
ALTS, TAB = {56, 100}, 15
SWITCHER_LOG = ["/system/bin/logcat", "-b", "main", "-v", "epoch", "-s", "HoneySpace.TaskSwitcherRepositoryImpl:I", "-T"]
SWITCHER_READY, SWITCHER_WAIT, SWITCHER_MARGIN = b"updateFilteredItems", 2.0, 0.15
ASCII = str.maketrans({"→": "->", "—": "--", "–": "-", "×": "x", "²": "^2",
                       "‘": "'", "’": "'", "“": '"', "”": '"', "…": "..."})

# US layout: Linux keycode -> (plain, shifted); OUT is the reverse
KEYMAP, OUT = {}, {}
for start, lo, hi in [(2, "1234567890-=", "!@#$%^&*()_+"), (16, "qwertyuiop[]", "QWERTYUIOP{}"),
                      (30, "asdfghjkl;'", 'ASDFGHJKL:"'), (41, "`", "~"), (43, "\\", "|"),
                      (44, "zxcvbnm,./", "ZXCVBNM<>?")]:
    for i, (a, b) in enumerate(zip(lo, hi)):
        KEYMAP[start + i] = (a, b)
        OUT[a], OUT[b] = (start + i, False), (start + i, True)
KEYMAP[SPACE] = (" ", " ")
OUT.update({" ": (SPACE, False), "\n": (28, True),  # Shift+Enter: newline without sending in chat apps
            "\t": (15, False)})


class Clone:
    """uinput device that mirrors a physical keyboard's name/ids/keys (keeps Android's key layout)."""

    def __init__(self, name, devid, keybits):
        self.fd = os.open("/dev/uinput", os.O_WRONLY)
        fcntl.ioctl(self.fd, 0x40045564, EV_KEY)  # UI_SET_EVBIT
        for code in range(len(keybits) * 8):
            if keybits[code // 8] >> (code % 8) & 1:
                fcntl.ioctl(self.fd, 0x40045565, code)  # UI_SET_KEYBIT
        for code in REMAP.values():  # remap targets the physical keyboard may not declare
            fcntl.ioctl(self.fd, 0x40045565, code)
        fcntl.ioctl(self.fd, 0x405C5503, struct.pack("8s80sI", devid, name, 0))  # UI_DEV_SETUP
        fcntl.ioctl(self.fd, 0x5501)  # UI_DEV_CREATE

    def frame(self, *evs):
        os.write(self.fd, b"".join(struct.pack(EV, 0, 0, t, c, v) for t, c, v in evs + ((EV_SYN, 0, 0),)))

    def tap(self, code, shift=False):
        if shift:
            self.frame((EV_KEY, SHIFTL, 1))
        self.frame((EV_KEY, code, 1))
        self.frame((EV_KEY, code, 0))
        if shift:
            self.frame((EV_KEY, SHIFTL, 0))

    def expand(self, trigger, text):
        if use_paste(text) and set_clipboard(text):  # long: paste like Beeftext; typing scrambles in laggy WebView apps
            time.sleep(0.1)
            for _ in trigger:
                self.tap(BS)
                time.sleep(0.002)
            self.frame((EV_KEY, CTRL, 1))
            self.tap(KEY_V)
            self.frame((EV_KEY, CTRL, 0))
            return
        for _ in trigger:
            self.tap(BS)
            time.sleep(0.002)
        for i, ch in enumerate(text.translate(ASCII)):
            if i and i % 32 == 0:  # breather: WebView apps scramble long bursts once their text box lags
                time.sleep(0.03)
            if ch not in OUT:  # shortcut: ASCII after the ASCII map, other chars dropped; paste keeps them
                print(f"skipping unsupported char {ch!r}", file=sys.stderr)
                continue
            self.tap(*OUT[ch])
            time.sleep(0.002)


def use_paste(text):
    return len(text) > PASTE_OVER


def boot_env():
    """Android's boot env vars this process lacks (BOOTCLASSPATH...), read from zygote, which init started with them."""
    pid = subprocess.run(["/system/bin/pidof", "zygote64"], capture_output=True, text=True).stdout.split()[0]
    pairs = (e.split("=", 1) for e in open(f"/proc/{pid}/environ").read().split("\0") if "=" in e)
    return {k: v for k, v in pairs if k not in os.environ and not k.startswith("ANDROID_SOCKET_")}  # zygote's own fds


def set_clipboard(text):
    """Copy via Termux:API; if that fails, re-enable the app and try once more. False: caller types instead."""
    for fix in (None, API_ON):
        try:
            if fix:
                subprocess.run(fix, stdout=subprocess.DEVNULL, timeout=10, check=True)
            subprocess.run(CLIP, input=text.encode(), timeout=5, check=True)
            return True
        except (OSError, subprocess.SubprocessError) as e:
            print(f"clipboard failed{' again, typing instead' if fix else ', re-enabling Termux:API'}: {e}", file=sys.stderr)
    return False


def switcher_watch():
    """Start reading One UI Home's Alt+Tab log; returns (logcat, deadline) for switcher_wait."""
    return (subprocess.Popen(SWITCHER_LOG + [f"{time.time() - 0.05:.3f}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL),
            time.time() + SWITCHER_WAIT)


def switcher_wait(proc, deadline):
    """Block until the Alt+Tab list was loaded SWITCHER_MARGIN ago (or the deadline). True if it loaded."""
    seen = b""
    try:
        while (i := seen.find(SWITCHER_READY)) < 0:
            left = deadline - time.time()
            if left <= 0 or not select.select([proc.stdout], [], [], left)[0]:
                return False
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                return False
            seen += chunk
        try:  # -v epoch: the line starts with its timestamp
            logged = float(seen[seen.rfind(b"\n", 0, i) + 1:i].split()[0])
        except (ValueError, IndexError):
            logged = time.time()
        # shortcut: fixed margin for the list's first bind (which sets the focus); raise it if quick taps still drop
        time.sleep(max(0.0, min(logged + SWITCHER_MARGIN - time.time(), SWITCHER_MARGIN)))
        return True
    finally:
        proc.kill()
        proc.wait()


class Expander:
    def __init__(self, path):
        self.path, self.mtime, self.snips = path, 0, {}
        self.buf, self.shift, self.caps, self.mods, self.pending = "", 0, False, set(), None
        self.held = set()  # physically held keys, released on the clone before expanding
        self.eat_space = self.launch = False

    def hotkey(self, code, value):
        """True if this key event belongs to Alt/Meta+Space and must not reach Android."""
        if code == SPACE and (self.eat_space or value == 1 and self.mods & HOTMODS):
            self.eat_space = value != 0
            self.launch = True
            return True
        return False

    def load(self):
        try:
            m = os.stat(self.path).st_mtime
            if m != self.mtime:
                self.snips, self.mtime = json.load(open(self.path)), m
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:  # keep the last good snippets
            print(f"snippets: {e}", file=sys.stderr)

    def release(self, code):
        self.held.discard(code)
        if code in SHIFTS:
            self.shift = max(0, self.shift - 1)
        self.mods.discard(code)

    def press(self, code):
        self.held.add(code)
        if code in SHIFTS:
            self.shift += 1
        elif code == CAPS:
            self.caps = not self.caps  # shortcut: assumes caps starts off
        elif code in MODS:
            self.mods.add(code)
            self.buf = ""
        elif code == BS:
            self.buf = self.buf[:-1]
        elif code not in KEYMAP or self.mods:
            self.buf = ""
        else:
            c = KEYMAP[code][1 if self.shift else 0]
            if self.caps and c.isalpha():
                c = c.swapcase()
            self.buf = (self.buf + c)[-64:]
            self.load()
            low = self.buf.lower()  # case-insensitive, fires anywhere ("xmyphone" too)
            for t in sorted(self.snips, key=len, reverse=True):  # shortcut: fires instantly, so no trigger may sit inside another
                if low.endswith(t.lower()):
                    self.pending, self.buf = (t, self.snips[t]), ""
                    return


def probe(path):
    """(name, id, keybits, is_keyboard, is_pointer) of an event node, or None for our own clones."""
    ev = os.path.basename(path)
    if "/virtual/" in os.path.realpath(f"/sys/class/input/{ev}/device"):
        return None
    fd = os.open(path, os.O_RDONLY)
    try:
        name = bytearray(256)
        n = fcntl.ioctl(fd, 0x81004506, name)  # EVIOCGNAME
        devid = bytearray(8)
        fcntl.ioctl(fd, 0x80084502, devid)  # EVIOCGID
        keys = bytearray(96)
        fcntl.ioctl(fd, 0x80604521, keys)  # EVIOCGBIT(EV_KEY)
    finally:
        os.close(fd)
    bit = lambda c: keys[c // 8] >> (c % 8) & 1
    name = bytes(name[:n]).split(b"\0")[0]
    return name, bytes(devid), bytes(keys), all(map(bit, (30, SPACE, 28))), (b"touch" in name.lower() or b"pen" in name.lower())


def main():
    ex, devs, seen, last, switcher = Expander(SNIPPETS), {}, set(), 0, None  # devs: fd -> (path, clone or None)
    ex.load()
    try:  # restarted via su from a shell without them (e.g. a Claude session), Termux's am hangs and long snippets get typed
        os.environ.update(boot_env())
    except (OSError, IndexError) as e:
        print(f"boot env: {e}; long snippets may get typed", file=sys.stderr)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    while True:
        if time.time() - last > 2:  # hotplug scan
            last = time.time()
            paths = set(glob.glob("/dev/input/event*"))
            seen &= paths
            for p in sorted(paths - seen):
                seen.add(p)
                try:
                    info = probe(p)
                    if not info or not (info[3] or info[4]):
                        continue
                    name, devid, keys, is_kb, _ = info
                    fd = os.open(p, os.O_RDONLY)
                    clone = None
                    if is_kb:
                        clone = Clone(name, devid, keys)
                        fcntl.ioctl(fd, 0x40044590, 1)  # EVIOCGRAB
                    devs[fd] = (p, clone)
                    print(f"{'grabbed' if is_kb else 'watching'} {p} {name.decode()}", file=sys.stderr)
                except OSError as e:
                    print(f"{p}: {e}", file=sys.stderr)
        ready = select.select(list(devs), [], [], 2)[0]
        for fd in ready:
            path, clone = devs[fd]
            try:
                data = os.read(fd, 24 * 64)
            except OSError:  # unplugged
                os.close(fd)
                del devs[fd]
                seen.discard(path)
                if clone:
                    os.close(clone.fd)
                print(f"lost {path}", file=sys.stderr)
                continue
            for off in range(0, len(data) - 23, 24):
                _, _, t, c, v = struct.unpack_from(EV, data, off)
                if t == EV_KEY:
                    c = REMAP.get(c, c)
                if not clone:  # touch/pen/pad: any contact ends the current word
                    if t == EV_KEY and v == 1 and c in (330, 272, 320):
                        ex.buf = ""
                    continue
                if t == EV_KEY and ex.hotkey(c, v):
                    continue
                if t == EV_KEY and v != 2:  # drop kernel repeats, Android repeats on its own
                    (ex.press if v else ex.release)(c)
                elif t != EV_SYN:
                    continue
                if t == EV_KEY and c in ALTS and v == 0 and switcher and not ex.mods & ALTS:
                    switcher_wait(*switcher)  # hold Alt's release until the Alt+Tab list can take it
                    switcher = None
                os.write(clone.fd, struct.pack(EV, 0, 0, t, c, v))
                if t == EV_KEY and c == TAB and v == 1 and ex.mods & ALTS and not switcher:
                    switcher = switcher_watch()
                # open after the modifier is up, else Meta's own release (Home) closes the search
                if t == EV_SYN and ex.launch and not ex.mods & HOTMODS:
                    ex.launch = False
                    subprocess.Popen(FINDER, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if t == EV_SYN and ex.pending:
                    trig, text = ex.pending
                    ex.pending = None
                    if ex.held:  # a still-held key would make Android drop the same key typed by the expansion
                        clone.frame(*((EV_KEY, k, 0) for k in sorted(ex.held)))
                        time.sleep(0.005)
                    clone.expand(trig, text)


def selftest():
    ex = Expander("/nonexistent")
    ex.snips = {";ab": "Hi, There!\n", "b": "short"}
    codes = {ch: OUT[ch][0] for ch in OUT}
    for ch in ";ab":
        ex.press(codes[ch])
    assert ex.pending == (";ab", "Hi, There!\n"), ex.pending  # longest match at the tail wins
    ex.pending = None
    ex.press(29), ex.press(codes[";"]), ex.release(29)  # ctrl+; must not start a trigger
    ex.press(codes["a"])
    assert ex.pending is None and ex.buf == "a"
    ex.buf = ""
    ex.press(codes["x"]), ex.press(SHIFTL), ex.press(codes["B"]), ex.release(SHIFTL)  # case-insensitive, glued to a word
    assert ex.pending == ("b", "short"), ex.pending
    ex.pending = None
    ex.press(125)  # meta+space: space swallowed (down, repeat, up), launch armed
    assert [ex.hotkey(SPACE, v) for v in (1, 2, 0)] == [True] * 3 and ex.launch
    ex.release(125)
    assert not ex.hotkey(SPACE, 1) and not ex.hotkey(SPACE, 0)  # plain space passes
    assert REMAP.get(122) == 158  # Lang -> Back
    # Alt+Tab hold: True once the list-loaded line shows up, False at the deadline; logcat is killed either way
    fake = lambda sh: subprocess.Popen(["sh", "-c", sh], stdout=subprocess.PIPE)
    t0 = time.time()
    p = fake(f'echo "  {t0:.3f} 1 1 I T: loadFilteredItems"; sleep 0.2; echo "  {t0 + 0.2:.3f} 1 1 I T: updateFilteredItems, x"; sleep 9')
    assert switcher_wait(p, t0 + 2) and p.returncode is not None
    assert 0.3 < time.time() - t0 < 1, time.time() - t0  # 0.2 s to load + the margin
    p, t0 = fake("sleep 9"), time.time()
    assert not switcher_wait(p, t0 + 0.3) and p.returncode is not None and time.time() - t0 < 1
    assert not use_paste("a→b\n" * 200) and use_paste("x" * 1001)
    assert "BOOTCLASSPATH" in {**os.environ, **boot_env()}  # Termux's am (CLIP) needs it however te.py was started
    global CLIP, API_ON  # a failed copy re-enables Termux:API and retries once, then gives up (caller types)
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()) as err:
        CLIP, API_ON = ["test", "-e", tmp + "/on"], ["touch", tmp + "/on"]  # fails until "re-enabled"
        assert set_clipboard("x")
        CLIP = ["false"]
        assert not set_clipboard("x")
    assert err.getvalue().count("clipboard failed") == 3, err.getvalue()
    # emission through a real uinput device, read back exclusively (grab) so Android never sees it
    clone = Clone(b"te-selftest", struct.pack("HHHH", 3, 1, 1, 1), bytes([0xFF] * 96))
    time.sleep(0.5)
    sysname = bytearray(64)
    fcntl.ioctl(clone.fd, 0x8040552C, sysname)  # UI_GET_SYSNAME
    node = glob.glob(f"/sys/devices/virtual/input/{bytes(sysname).split(bytes(1))[0].decode()}/event*")[0]
    rd = os.open("/dev/input/" + os.path.basename(node), os.O_RDONLY | os.O_NONBLOCK)
    fcntl.ioctl(rd, 0x40044590, 1)
    chunks = []
    threading.Thread(target=lambda: [chunks.append(os.read(rd, 4096)) for _ in iter(lambda: select.select([rd], [], [], 1)[0], [])], daemon=True).start()
    clone.expand(";ab", "Hi, There!\n~A→")
    time.sleep(1.5)
    data, text, shift = b"".join(chunks), ";ab", False
    for off in range(0, len(data), 24):
        _, _, t, c, v = struct.unpack_from(EV, data, off)
        if t != EV_KEY:
            continue
        if c == SHIFTL:
            shift = bool(v)
        elif v == 1:
            text = text[:-1] if c == BS else text + ("\n" if c == 28 else KEYMAP[c][shift])
    assert text == "Hi, There!\n~A->", repr(text)
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
