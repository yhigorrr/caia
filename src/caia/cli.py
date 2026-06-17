"""
caia - one command to convert files between formats.

    caia file.pdf --to md          convert straight away
    caia file.pdf                  list every target available for .pdf, then pick
    caia --list                    show the whole capability matrix
    caia --config                  show where the user config lives
    caia file.docx --to md --out notes.md
    caia clip.mp4 --to gif -- -crf 20      (args after -- are passed to the tool)

The conversions live in recipes.py (plus your config); this module just finds the
tools, picks the right recipe, and runs it.
"""

import os
import sys
import shlex
import shutil
import tempfile
import subprocess

from caia import __version__
from caia.config import (
    build_tools, all_recipes, load_config, config_path, SAMPLE_CONFIG, HINTS,
)

CFG = load_config()
TOOLS = build_tools(CFG)
RECIPES = all_recipes(CFG)


# Colours (skipped when output isn't a terminal or on a dumb terminal).
_C = sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
DIM   = "\033[2m"  if _C else ""
BOLD  = "\033[1m"  if _C else ""
GREEN = "\033[32m" if _C else ""
RED   = "\033[31m" if _C else ""
CYAN  = "\033[36m" if _C else ""
RST   = "\033[0m"  if _C else ""


# --------------------------------------------------------------------------- #
# Recipe helpers.
# --------------------------------------------------------------------------- #
def srcs_of(recipe):
    s = recipe["src"]
    return [e.lower() for e in (s if isinstance(s, list) else [s])]


def cat_of(recipe):
    if "cat" in recipe:
        return recipe["cat"]
    s = recipe["src"]
    return s if isinstance(s, str) else "/".join(s)


def templates_of(recipe):
    return recipe["steps"] if "steps" in recipe else [recipe["cmd"]]


def tools_needed(recipe):
    blob = " ".join(templates_of(recipe))
    return [k for k in TOOLS if ("{%s}" % k) in blob]


def recipe_available(recipe):
    return all(TOOLS.get(k) for k in tools_needed(recipe))


def normalise_ext(ext):
    ext = ext.lower().lstrip(".")
    return {"jpeg": "jpg", "tif": "tiff", "htm": "html", "yml": "yaml"}.get(ext, ext)


def recipes_for(src_ext):
    src_ext = normalise_ext(src_ext)
    return [r for r in RECIPES if src_ext in srcs_of(r)]


# --------------------------------------------------------------------------- #
# Command building & execution.
# --------------------------------------------------------------------------- #
# Force UTF-8 in child Python tools (docling, markitdown, whisper). Without this they
# crash on Windows when printing non-Latin text to the cp1252 console.
RUN_ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def subst(token, ctx):
    """Expand one shell token. A token that IS a tool placeholder may become several
    argv entries (e.g. {whisper} -> uvx whisper-ctranslate2)."""
    if token in ctx and isinstance(ctx[token], list):
        return list(ctx[token])
    out = token
    for key, val in ctx.items():
        if isinstance(val, list):
            continue
        out = out.replace(key, val)
    return [out]


def build_argv(template, ctx):
    argv = []
    for tok in shlex.split(template, posix=True):
        argv.extend(subst(tok, ctx))
    return argv


def run(argv):
    printable = " ".join(shlex.quote(a) for a in argv)
    print(f"{DIM}$ {printable}{RST}")
    return subprocess.run(argv, env=RUN_ENV).returncode


def convert(recipe, in_path, out=None, outdir=None, passthrough=None):
    in_path = os.path.abspath(in_path)
    stem = os.path.splitext(os.path.basename(in_path))[0]
    dst = recipe["dst"]

    if out:
        out = os.path.abspath(out)
        outdir = os.path.dirname(out)
    elif outdir:
        outdir = os.path.abspath(outdir)
        out = os.path.join(outdir, f"{stem}.{dst}")
    else:
        outdir = os.path.dirname(in_path)
        out = os.path.join(outdir, f"{stem}.{dst}")
    os.makedirs(outdir, exist_ok=True)

    tmpdir = tempfile.mkdtemp(prefix="caia_")
    passthrough = passthrough or []
    ctx = {
        "{in}": in_path, "{out}": out, "{outdir}": outdir,
        "{stem}": stem, "{tmpdir}": tmpdir, "{args}": passthrough,
    }
    for key, path in TOOLS.items():
        if path is not None:
            ctx["{%s}" % key] = path

    templates = templates_of(recipe)
    writes_out = any("{out}" in t for t in templates)
    # A recipe can place {args} where the tool needs user overrides (e.g. ffmpeg wants them
    # BEFORE the output file). If it doesn't, we append them to the last command instead.
    uses_args = any("{args}" in t for t in templates)

    try:
        for i, template in enumerate(templates):
            argv = build_argv(template, ctx)
            if passthrough and not uses_args and i == len(templates) - 1:
                argv += passthrough
            code = run(argv)
            if code != 0:
                print(f"{RED}x step {i + 1} failed (exit {code}){RST}", file=sys.stderr)
                return None

        if writes_out:
            final = out
        else:
            produced = os.path.join(outdir, recipe.get("produces", f"{stem}.{dst}")
                                    .replace("{stem}", stem))
            if os.path.abspath(produced) != os.path.abspath(out):
                if os.path.exists(out):
                    os.remove(out)  # Windows rename won't overwrite
                shutil.move(produced, out)
            final = out

        if not os.path.exists(final):
            print(f"{RED}x finished but expected output not found: {final}{RST}", file=sys.stderr)
            return None
        return final
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# --------------------------------------------------------------------------- #
# Recipe selection.
# --------------------------------------------------------------------------- #
def pick_recipe(src_ext, dst, tool=None):
    cands = [r for r in recipes_for(src_ext) if r["dst"] == dst]
    if tool:
        cands = [r for r in cands if r["tool"] == tool]
    return cands[0] if cands else None


def choose_interactively(src_ext):
    cands = recipes_for(src_ext)
    if not cands:
        return None
    print(f"\n{BOLD}.{src_ext} can become:{RST}")
    for i, r in enumerate(cands, 1):
        ok = recipe_available(r)
        mark = f"{GREEN}*{RST}" if ok else f"{RED}x{RST}"
        line = f"  {i:>2}. {mark} {CYAN}{r['dst']:<6}{RST} {r['desc']}"
        if not ok:
            miss = [k for k in tools_needed(r) if not TOOLS.get(k)]
            line += f"  {DIM}(needs {', '.join(miss)}){RST}"
        print(line)
    print(f"\n{DIM}Pick a number (or q to cancel):{RST} ", end="", flush=True)
    try:
        ans = input().strip()
    except (EOFError, KeyboardInterrupt):
        return None
    if not ans or ans.lower() == "q":
        return None
    if ans.isdigit() and 1 <= int(ans) <= len(cands):
        return cands[int(ans) - 1]
    print(f"{RED}Not a valid choice.{RST}")
    return None


# --------------------------------------------------------------------------- #
# --list / --config output.
# --------------------------------------------------------------------------- #
def print_list():
    print(f"\n{BOLD}caia - available conversions{RST}\n")
    by_cat = {}
    for r in RECIPES:
        by_cat.setdefault(cat_of(r), []).append(r)
    for cat in sorted(by_cat):
        print(f"{BOLD}{cat}{RST}")
        for r in by_cat[cat]:
            ok = recipe_available(r)
            mark = f"{GREEN}*{RST}" if ok else f"{RED}x{RST}"
            line = f"  {mark} --to {CYAN}{r['dst']:<6}{RST} {r['desc']}"
            if not ok:
                miss = [k for k in tools_needed(r) if not TOOLS.get(k)]
                line += f"  {DIM}(needs {', '.join(miss)}){RST}"
            print(line)
        print()

    print(f"{BOLD}tools{RST}")
    for name, path in TOOLS.items():
        if path:
            shown = " ".join(path) if isinstance(path, list) else path
            print(f"  {GREEN}*{RST} {name:<14} {DIM}{shown}{RST}")
        else:
            print(f"  {RED}x{RST} {name:<14} {DIM}missing - {HINTS.get(name, '')}{RST}")
    print(f"\n{DIM}config: {config_path()}"
          f"{'' if os.path.isfile(config_path()) else ' (none yet - run: caia --config)'}{RST}")
    print()


def print_config():
    path = config_path()
    exists = os.path.isfile(path)
    print(f"\n{BOLD}caia user config{RST}")
    print(f"  path:   {path}")
    print(f"  exists: {'yes' if exists else 'no'}\n")
    if exists:
        tools = (CFG.get('tools') or {})
        n_recipes = len(CFG.get('recipes') or [])
        print(f"  [tools] overrides: {', '.join(tools) if tools else '(none)'}")
        print(f"  extra recipes:     {n_recipes}")
        print(f"\n{DIM}Edit that file to add tool paths or [[recipes]].{RST}\n")
    else:
        print(f"{DIM}Create it with this starting point:{RST}\n")
        print(SAMPLE_CONFIG)
    return 0


# --------------------------------------------------------------------------- #
# CLI.
# --------------------------------------------------------------------------- #
USAGE = """\
caia - convert files between formats.

  caia <file> --to <fmt>        convert
  caia <file>                   list targets for that file and pick one
  caia --list                   show every conversion and tool status
  caia doctor                   report which conversion engines are installed
  caia setup                    install the missing engines (uv / winget)
  caia --config                 show where the user config lives
  caia --version | -h

options:
  --to <fmt>      target format (e.g. md, pdf, txt, jpg, mp3)
  --tool <name>   force a specific tool when several can do the job
  --out <path>    exact output file path
  --outdir <dir>  output directory (filename keeps the input's stem)
  --yes           (setup) install without prompting
  --dry-run       (setup) show the install plan but do nothing
  -- <args...>    everything after -- is passed straight to the tool
"""


def parse_args(argv):
    opts = {"to": None, "tool": None, "out": None, "outdir": None,
            "list": False, "config": False, "help": False, "version": False,
            "setup": False, "doctor": False, "yes": False, "dry_run": False,
            "file": None, "passthrough": []}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            opts["passthrough"] = argv[i + 1:]
            break
        elif a in ("-h", "--help"):
            opts["help"] = True
        elif a in ("--version", "-V"):
            opts["version"] = True
        elif a in ("--list", "list", "-l"):
            opts["list"] = True
        elif a in ("--config", "config"):
            opts["config"] = True
        elif a in ("setup",):
            opts["setup"] = True
        elif a in ("doctor",):
            opts["doctor"] = True
        elif a in ("--yes", "-y"):
            opts["yes"] = True
        elif a in ("--dry-run",):
            opts["dry_run"] = True
        elif a == "--to":
            i += 1; opts["to"] = argv[i]
        elif a == "--tool":
            i += 1; opts["tool"] = argv[i]
        elif a == "--out":
            i += 1; opts["out"] = argv[i]
        elif a == "--outdir":
            i += 1; opts["outdir"] = argv[i]
        elif not a.startswith("-") and opts["file"] is None:
            opts["file"] = a
        else:
            print(f"{RED}Unknown argument: {a}{RST}", file=sys.stderr)
            sys.exit(2)
        i += 1
    return opts


def main(argv=None):
    opts = parse_args(sys.argv[1:] if argv is None else argv)

    if opts["help"]:
        print(USAGE)
        return 0
    if opts["version"]:
        print(f"caia {__version__}")
        return 0
    if opts["config"]:
        return print_config()
    if opts["setup"] or opts["doctor"]:
        from caia.setup_cmd import run_setup
        return run_setup(report_only=opts["doctor"], auto=opts["yes"], dry_run=opts["dry_run"])
    if opts["list"]:
        print_list()
        return 0
    if not opts["file"]:
        print(USAGE)
        return 0

    in_path = opts["file"]
    if not os.path.isfile(in_path):
        print(f"{RED}File not found: {in_path}{RST}", file=sys.stderr)
        return 1

    src_ext = normalise_ext(os.path.splitext(in_path)[1])
    if not recipes_for(src_ext):
        print(f"{RED}No conversions known for .{src_ext} files.{RST} "
              f"Run {BOLD}caia --list{RST} to see what's supported, "
              f"or add a recipe (see {BOLD}caia --config{RST}).", file=sys.stderr)
        return 1

    if opts["to"]:
        recipe = pick_recipe(src_ext, normalise_ext(opts["to"]), opts["tool"])
        if recipe is None:
            print(f"{RED}No recipe for .{src_ext} -> {opts['to']}"
                  f"{(' with --tool ' + opts['tool']) if opts['tool'] else ''}.{RST}")
            recipe = choose_interactively(src_ext)
            if recipe is None:
                return 1
    else:
        recipe = choose_interactively(src_ext)
        if recipe is None:
            return 0

    if not recipe_available(recipe):
        miss = [k for k in tools_needed(recipe) if not TOOLS.get(k)]
        print(f"{RED}Can't run this conversion - missing: {', '.join(miss)}{RST}", file=sys.stderr)
        for k in miss:
            print(f"  {DIM}{k}: {HINTS.get(k, '')}{RST}", file=sys.stderr)
        return 1

    print(f"{DIM}{recipe['desc']}{RST}")
    final = convert(recipe, in_path, out=opts["out"], outdir=opts["outdir"],
                    passthrough=opts["passthrough"])
    if final:
        print(f"{GREEN}* {final}{RST}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
