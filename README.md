# android-evdev-text-expander

A text expander (like [Beeftext](https://github.com/xmichelo/Beeftext) or espanso) for **rooted Android with a hardware keyboard** (tablet book cover, Bluetooth, USB). Type `brb` and it turns into `be right back` in any app.

It's a single Python script running as root. It intercepts the keyboard at the Linux input layer, so it doesn't depend on Accessibility:

- works in **every** field, including password fields, terminals (Termux) and games
- expands the moment the keyword is typed; no `;` prefix and no Space needed
- matching is case-insensitive and fires anywhere, even inside a word
- line breaks are typed as Shift+Enter, so chat apps don't send halfway through
- **Cmd/Meta+Space or Alt+Space opens app search** (Samsung Finder), like Spotlight

Accessibility-based apps such as SnipDroid or Antarvani cover the on-screen keyboard; this doesn't.

## How it works

`te.py` grabs every physical keyboard (`EVIOCGRAB`) and mirrors it through a uinput clone with the same name and IDs, so Android keeps its keyboard layout. When the typed tail matches a keyword, it sends backspaces and then types the replacement.

## Requirements

- Root (tested with KernelSU, Android 16, Samsung Galaxy Tab S7 with Book Cover Keyboard)
- [Termux](https://termux.dev) with `pkg install python`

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

This converts common non-ASCII punctuation (→ — × ² and curly quotes) to ASCII, and writes `snippets.json` with mode 600 because snippets often hold secrets.

## Limits

- US layout, ASCII only (other characters are skipped)
- Keywords expand instantly, so no keyword may appear inside another
- Long snippets are typed key by key (about 2-5 ms per character)
- The app-search hotkey targets Samsung's launcher (`com.sec.android.app.launcher/.search.SearchActivity`); change `FINDER` in `te.py` for other launchers
- No autostart yet; start it from a KernelSU/Magisk `service.d` script if you want it at boot

## License

MIT
