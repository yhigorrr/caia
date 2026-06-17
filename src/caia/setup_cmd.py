"""
`caia doctor` and `caia setup` - check the conversion engines and install the missing ones.

  doctor : report which engines are present/missing (read-only).
  setup  : report, then offer to install what's missing -
             - docling / markitdown  -> `uv tool install ...` (or pip if uv is absent)
             - ffmpeg / ImageMagick / Calibre -> `winget install ...` (Windows)
             - uv (needed for Whisper) -> winget
           and wire Calibre's off-PATH `ebook-convert` into your config automatically.

caia never makes these installs a hard dependency (the engines are big and most users
want a subset), so this command is the friendly "get me set up" path instead.
"""

import os
import shutil
import subprocess
import sys

from caia.config import build_tools, load_config, config_path

IS_WIN = os.name == "nt"

CALIBRE_PATHS = [
    r"C:\Program Files\Calibre2\ebook-convert.exe",
    r"C:\Program Files (x86)\Calibre2\ebook-convert.exe",
]

ENGINES = ["docling", "markitdown", "ebook-convert", "ffmpeg", "magick", "whisper"]
LABEL = {
    "docling":       "Docling (PDF / Office / OCR)",
    "markitdown":    "MarkItDown (Office -> md)",
    "ebook-convert": "Calibre (e-books)",
    "ffmpeg":        "FFmpeg (audio / video)",
    "magick":        "ImageMagick (images)",
    "whisper":       "Whisper via uv (speech-to-text)",
}
WINGET_ID = {
    "ffmpeg":        "Gyan.FFmpeg",
    "magick":        "ImageMagick.ImageMagick",
    "ebook-convert": "calibre.calibre",
    "uv":            "astral-sh.uv",
}
UV_SPEC = {"docling": "docling", "markitdown": "markitdown[all]"}


def _have(cmd):
    return shutil.which(cmd) is not None


def _winget_cmd(pkg_id):
    return ["winget", "install", "-e", "--id", pkg_id,
            "--accept-package-agreements", "--accept-source-agreements"]


def _find_calibre():
    for p in CALIBRE_PATHS:
        if os.path.isfile(p):
            return p
    return None


def _toml_str(path):
    return '"%s"' % path.replace("\\", "/")


def add_tool_to_config(key, path):
    """Add `key = "path"` under [tools] in the user config. Returns a status word."""
    cfgp = config_path()
    if (load_config().get("tools") or {}).get(key):
        return "already in config"
    os.makedirs(os.path.dirname(cfgp), exist_ok=True)
    line = "%s = %s\n" % (key, _toml_str(path))
    if not os.path.isfile(cfgp):
        with open(cfgp, "w", encoding="utf-8") as f:
            f.write("# caia config\n\n[tools]\n" + line)
        return "wrote new config"
    # Exists: insert under an existing [tools] header, else append a fresh table.
    with open(cfgp, "r", encoding="utf-8") as f:
        text = f.read()
    out, inserted = [], False
    for ln in text.splitlines(keepends=True):
        if not ln.endswith("\n"):
            ln += "\n"
        out.append(ln)
        if not inserted and ln.strip() == "[tools]":
            out.append(line)
            inserted = True
    if not inserted:
        out.append("\n[tools]\n" + line)
    with open(cfgp, "w", encoding="utf-8") as f:
        f.write("".join(out))
    return "updated config"


def _status_line(key, present):
    return "  [%s] %-14s %s" % ("ok" if present else "--", key, LABEL[key])


def run_setup(report_only=False, auto=False, dry_run=False):
    tools = build_tools(load_config())
    title = "caia doctor" if report_only else "caia setup"
    print("\n%s - engine check\n" % title)
    for k in ENGINES:
        print(_status_line(k, bool(tools.get(k))))
    missing = [k for k in ENGINES if not tools.get(k)]
    print()
    if not missing:
        print("All engines present. You're good to go - try:  caia --list\n")
        return 0

    # Plan one action per missing engine.
    plans = []   # (key, label, command | ("CONFIG", path), note)
    manual = []  # (key, instruction) for things we can't automate here
    for k in missing:
        if k == "whisper":
            if not _have("uv"):
                if IS_WIN:
                    plans.append((k, "install uv (enables Whisper)", _winget_cmd(WINGET_ID["uv"]), None))
                else:
                    manual.append((k, "install uv: https://astral.sh/uv"))
        elif k in UV_SPEC:
            if _have("uv"):
                plans.append((k, LABEL[k], ["uv", "tool", "install", UV_SPEC[k]], None))
            else:
                plans.append((k, LABEL[k],
                              [sys.executable, "-m", "pip", "install", UV_SPEC[k]],
                              "via pip - no uv found"))
        elif k == "ebook-convert":
            found = _find_calibre()
            if found:
                plans.append((k, "configure Calibre path", ("CONFIG", found), "installed, off-PATH"))
            elif IS_WIN:
                plans.append((k, LABEL[k], _winget_cmd(WINGET_ID["ebook-convert"]),
                              "then caia adds its path to your config"))
            else:
                manual.append((k, "install Calibre: https://calibre-ebook.com"))
        elif k in ("ffmpeg", "magick"):
            if IS_WIN:
                plans.append((k, LABEL[k], _winget_cmd(WINGET_ID[k]), None))
            else:
                manual.append((k, "install %s with your system package manager" % k))

    if plans:
        print("Plan:")
        for k, _label, cmd, note in plans:
            shown = ("add to config -> " + cmd[1]) if isinstance(cmd, tuple) else " ".join(cmd)
            print("  - %-14s %s%s" % (k, shown, ("   (%s)" % note) if note else ""))
    for k, instr in manual:
        print("  - %-14s manual: %s" % (k, instr))
    print()

    if report_only or dry_run or not plans:
        if manual and not report_only:
            print("The manual items above can't be auto-installed here.\n")
        return 0

    if not auto:
        try:
            ans = input("Proceed with %d install(s)? [y/N] " % len(plans)).strip().lower()
        except (EOFError, KeyboardInterrupt):
            ans = ""
        if ans not in ("y", "yes"):
            print("Nothing installed.")
            return 0

    failures = 0
    for k, label, cmd, _note in plans:
        print("\n>>> %s" % label)
        if isinstance(cmd, tuple) and cmd[0] == "CONFIG":
            print("    " + add_tool_to_config("ebook-convert", cmd[1]) + "  (ebook-convert = %s)" % cmd[1])
            continue
        if subprocess.run(cmd).returncode != 0:
            failures += 1
            print("    ! failed")
            continue
        if k == "ebook-convert":
            found = _find_calibre()
            if found:
                print("    " + add_tool_to_config("ebook-convert", found) + "  (ebook-convert = %s)" % found)

    print("\nre-checking...\n")
    tools = build_tools(load_config())
    for k in ENGINES:
        print(_status_line(k, bool(tools.get(k))))
    still = [k for k in ENGINES if not tools.get(k)]
    print()
    if still:
        print("Still missing: %s" % ", ".join(still))
        print("Freshly-installed commands may only appear in a NEW terminal - reopen and run "
              "`caia doctor`.\n")
    else:
        print("All set. Try:  caia --list\n")
    return 1 if failures else 0
