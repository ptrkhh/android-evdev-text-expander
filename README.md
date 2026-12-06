# android-evdev-text-expander

A text expander (like [Beeftext](https://github.com/xmichelo/Beeftext) or espanso) for **rooted Android with a hardware keyboard** (tablet book cover, Bluetooth, USB). Type `brb` and it turns into `be right back` in any app.

It's a single Python script running as root. It intercepts the keyboard at the Linux input layer, so it doesn't depend on Accessibility:

- works in **every** field, including password fields, terminals (Termux) and games
- expands the moment the keyword is typed; no `;` prefix and no Space needed
- matching is case-insensitive and fires anywhere, even inside a word
- line breaks are typed as Shift+Enter, so chat apps don't send halfway through
- snippets over 1000 characters are pasted instead (see below)
- **Cmd/Meta+Space or Alt+Space opens app search** (Samsung Finder), like Spotlight
- the Book Cover's Lang key acts as Back and its Screenshot key as Delete (`REMAP` in `te.py`)

Accessibility-based apps such as SnipDroid or Antarvani cover the on-screen keyboard; this doesn't.

## How it works

`te.py` grabs every physical keyboard (`EVIOCGRAB`) and mirrors it through a uinput clone with the same name and IDs, so Android keeps its keyboard layout. When the typed tail matches a keyword, it sends backspaces and then types the replacement.

Long snippets are pasted rather than typed: web-based (WebView) apps scramble typed text once their text box holds about 1200 characters. `te.py` puts the snippet on the clipboard through Termux:API (the `termux-api` binary behind `termux-clipboard-set`) and presses Ctrl+V. This replaces whatever you had copied, and Android doesn't let background apps read the old clipboard to restore it. Change `PASTE_OVER` in `te.py` to move the limit.

## Requirements

- Root (tested with KernelSU, Android 16, Samsung Galaxy Tab S7 with Book Cover Keyboard)
- [Termux](https://termux.dev) with `pkg install python`
- For pasting long snippets: the [Termux:API](https://f-droid.org/packages/com.termux.api/) app (same source as your Termux, e.g. both F-Droid) and `pkg install termux-api`

## Use

```sh
mkdir -p ~/.config/textexpander
cp snippets.example.json ~/.config/textexpander/snippets.json
su -c "cd $PWD && HOME=$HOME nohup $PREFIX/bin/python3 te.py >>te.log 2>&1 &"
```

Self-test (uinput round trip plus matching rules): `su -c "HOME=$HOME $PREFIX/bin/python3 te.py --selftest"`

Snippets are a flat JSON object of `"keyword": "text"`. The file is reloaded on change; no restart is needed.

### Import from Beeftext

```sh
python3 import_beeftext.py path/to/comboList.json
```

This writes `snippets.json` with mode 600, because snippets often hold secrets.

### Start at boot

Copy `textexpander.sh` to `/data/adb/service.d/` (KernelSU or Magisk) and `chmod 755` it. It waits for the first unlock, then starts `te.py` from this repo at `~/git/android-evdev-text-expander`; edit `DIR` if you cloned it elsewhere.

## Limits

- US layout. Typed snippets are ASCII: common punctuation (→ — × ² curly quotes) becomes ASCII (`->`, `--`, ...) and other characters are skipped. Pasted snippets keep every character.
- Pasting doesn't work in Termux itself (Ctrl+V isn't paste there)
- Samsung's auto-disabler turns Termux:API off when it looks unused (it never opens, it only receives broadcasts). The next long snippet then waits about 7 s while `te.py` turns it back on (`pm enable com.termux.api`) and retries
- Keywords expand instantly, so no keyword may appear inside another
- Typed snippets take about 3 ms per character
- The app-search hotkey targets Samsung's launcher (`com.sec.android.app.launcher/.search.SearchActivity`); change `FINDER` in `te.py` for other launchers

## License

MIT
