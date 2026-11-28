#!/usr/bin/env python3
"""Import a Beeftext comboList.json into snippets.json.  Usage: import_beeftext.py [comboList.json]"""
import json, os, sys

SRC = sys.argv[1] if len(sys.argv) > 1 else "comboList.json"
DST = os.path.expanduser("~/.config/textexpander/snippets.json")
ASCII = str.maketrans({"→": "->", "—": "--", "–": "-", "×": "x", "²": "^2",
                       "‘": "'", "’": "'", "“": '"', "”": '"', "…": "..."})

combos = json.load(open(SRC))["combos"]
snips = {c["keyword"]: c["snippet"].replace("\r", "").translate(ASCII) for c in combos if c["enabled"]}
for k, v in snips.items():
    left = {ch for ch in v if ord(ch) > 126 or (ord(ch) < 32 and ch not in "\n\t")}
    if left:
        print(f"{k}: unsupported chars will be skipped: {''.join(left)!r}")
tmp = DST + ".tmp"
with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:  # holds passwords/keys
    json.dump(snips, f, indent=1, ensure_ascii=False)
os.replace(tmp, DST)  # atomic: the running daemon never reads a half-written file
print(f"imported {len(snips)} snippets into {DST}")
