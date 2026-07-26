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
import glob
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
    # For direct-write recipes, remember any pre-existing output so we can tell a real
    # conversion from a tool that exits 0 without writing (which would leave a stale file).
    pre_mtime = os.path.getmtime(out) if (writes_out and os.path.exists(out)) else None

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
            if not os.path.exists(out):
                print(f"{RED}x finished but expected output not found: {out}{RST}", file=sys.stderr)
                return None
            if pre_mtime is not None and os.path.getmtime(out) <= pre_mtime:
                print(f"{RED}x tool exited 0 but did not write the output (stale file kept): "
                      f"{out}{RST}", file=sys.stderr)
                return None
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


def choose_interactively(src_ext, count=1):
    cands = recipes_for(src_ext)
    if not cands:
        return None
    what = f".{src_ext}" if count == 1 else f"{count} .{src_ext} files"
    print(f"\n{BOLD}{what} can become:{RST}")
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

  caia <file> --to <fmt>        convert one file
  caia <file>                   list targets for that file and pick one
  caia *.pdf                    same, for a whole batch: pick the format once
  caia *.pdf --to md            convert many (glob or several paths)
  caia <folder>                 convert every convertible file in a folder
  caia --list                   show every conversion and tool status
  caia doctor                   report which conversion engines are installed
  caia setup                    install the missing engines (uv / winget)
  caia --config                 show where the user config lives
  caia --version | -h

options:
  --to <fmt>          target format (e.g. md, pdf, txt, jpg, mp3)
  --tool <name>       force a specific tool when several can do the job
  --out <path>        exact output file path (single input only)
  --outdir <dir>      output directory (filename keeps the input's stem)
  -r, --recursive     recurse into sub-folders (for folder inputs)
  --delete-original   trash the source file(s) after a verified conversion,
                      without asking (at a terminal caia asks anyway)
  --keep              never ask, never delete the originals
  --yes               skip confirmation prompts (setup installs)
  --dry-run           (setup) show the install plan but do nothing
  -- <args...>        everything after -- is passed straight to the tool
"""


def parse_args(argv):
    opts = {"to": None, "tool": None, "out": None, "outdir": None,
            "list": False, "config": False, "help": False, "version": False,
            "setup": False, "doctor": False, "yes": False, "dry_run": False,
            "recursive": False, "delete_original": False, "keep": False,
            "inputs": [], "passthrough": []}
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
        elif a in ("-r", "--recursive"):
            opts["recursive"] = True
        elif a in ("--delete-original", "--delete-originals"):
            opts["delete_original"] = True
        elif a in ("--keep", "--keep-originals", "--no-delete"):
            opts["keep"] = True
        elif a == "--to":
            i += 1; opts["to"] = argv[i]
        elif a == "--tool":
            i += 1; opts["tool"] = argv[i]
        elif a == "--out":
            i += 1; opts["out"] = argv[i]
        elif a == "--outdir":
            i += 1; opts["outdir"] = argv[i]
        elif not a.startswith("-"):
            opts["inputs"].append(a)
        else:
            print(f"{RED}Unknown argument: {a}{RST}", file=sys.stderr)
            sys.exit(2)
        i += 1
    return opts


# --------------------------------------------------------------------------- #
# Batch inputs + delete-original.
# --------------------------------------------------------------------------- #
def trash_kind():
    """Where deleting sends files on this machine, or 'none' if there's no safe way.
    We NEVER fall back to a permanent delete - a convenience flag must not destroy data."""
    if os.name == "nt":
        return "recycle"
    if sys.platform == "darwin":
        return "trash"  # via Finder / osascript
    if shutil.which("gio") or shutil.which("trash"):
        return "trash"
    return "none"


def send_to_trash(path):
    """Move a file to the OS recycle bin / trash (recoverable). Returns True on success,
    False if it couldn't (caller then keeps the file). Never permanently deletes."""
    path = os.path.abspath(path)
    try:
        if os.name == "nt":
            ps = ("Add-Type -AssemblyName Microsoft.VisualBasic; "
                  "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile("
                  "'%s','OnlyErrorDialogs','SendToRecycleBin')" % path.replace("'", "''"))
            for exe in ("powershell", "pwsh"):
                if shutil.which(exe):
                    subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", ps],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return not os.path.exists(path)
            return False
        if sys.platform == "darwin":
            escaped = path.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.run(["osascript", "-e",
                            'tell application "Finder" to delete POSIX file "%s"' % escaped],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return not os.path.exists(path)
        for tool in ("gio", "trash"):
            if shutil.which(tool):
                args = ["gio", "trash", "--", path] if tool == "gio" else ["trash", "--", path]
                subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return not os.path.exists(path)
        return False  # no trash mechanism - refuse to permanently delete
    except OSError:
        return False


def expand_inputs(raw_inputs, recursive):
    """Turn file paths / globs / directories into a de-duplicated list of files.
    Globs are expanded here too, because Windows shells pass `*.pdf` literally."""
    files = []
    for raw in raw_inputs:
        # Check real file/dir BEFORE globbing, so a literal path containing [ ] ? *
        # (a valid filename) isn't misinterpreted as a pattern.
        if os.path.isfile(raw):
            files.append(raw)
        elif os.path.isdir(raw):
            if recursive:
                for root, _dirs, names in os.walk(raw):
                    files.extend(os.path.join(root, n) for n in names)
            else:
                files.extend(os.path.join(raw, n) for n in sorted(os.listdir(raw))
                             if os.path.isfile(os.path.join(raw, n)))
        elif glob.has_magic(raw):
            files.extend(m for m in glob.glob(raw, recursive=recursive) if os.path.isfile(m))
        else:
            files.append(raw)  # a plain path (its non-existence is reported by the caller)
    seen, out = set(), []
    for f in files:
        key = os.path.normcase(os.path.realpath(f))  # realpath: collapse symlinks to the same file
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def convert_one(in_path, recipe, opts, show_desc=True):
    """Convert a single file with an already-resolved recipe. Returns the output or None."""
    if not recipe_available(recipe):
        miss = [k for k in tools_needed(recipe) if not TOOLS.get(k)]
        print(f"{RED}x {os.path.basename(in_path)}: missing {', '.join(miss)}{RST}", file=sys.stderr)
        for k in miss:
            print(f"  {DIM}{k}: {HINTS.get(k, '')}{RST}", file=sys.stderr)
        return None
    if show_desc:
        print(f"{DIM}{recipe['desc']}{RST}")
    return convert(recipe, in_path, out=opts["out"], outdir=opts["outdir"],
                   passthrough=opts["passthrough"])


def plan_recipes(files, opts):
    """Decide the recipe for every input, grouped by source extension. Uses the interactive
    picker (once per extension) when --to wasn't given. Returns {file: recipe} - files whose
    group was cancelled or unresolvable are simply absent."""
    groups = {}
    for f in files:
        groups.setdefault(normalise_ext(os.path.splitext(f)[1]), []).append(f)

    plan = {}
    for ext, members in groups.items():
        if not recipes_for(ext):
            print(f"{RED}x skipping {len(members)} .{ext} file(s): "
                  f"no conversions known for .{ext}{RST}", file=sys.stderr)
            continue
        if opts["to"]:
            recipe = pick_recipe(ext, normalise_ext(opts["to"]), opts["tool"])
            if recipe is None:
                tool = f" with --tool {opts['tool']}" if opts["tool"] else ""
                print(f"{RED}x skipping {len(members)} .{ext} file(s): "
                      f"no recipe for .{ext} -> {opts['to']}{tool}{RST}", file=sys.stderr)
                continue
        else:
            # No --to: ask. On EOF (piped/scripted input) the picker returns None and
            # we simply skip the group rather than guessing a target format.
            recipe = choose_interactively(ext, len(members))
            if recipe is None:
                continue
        for f in members:
            plan[f] = recipe
    return plan


def ask_delete_originals(count):
    """Up-front question: should the sources be trashed once converted? Default No."""
    kind = trash_kind()
    if kind == "none":
        return False
    where = {"recycle": "Recycle Bin", "trash": "Trash"}[kind]
    noun = "original" if count == 1 else f"all {count} originals"
    print(f"{DIM}Delete {noun} after converting? "
          f"(to the {where} - recoverable) [y/N]{RST} ", end="", flush=True)
    try:
        return input().strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


def delete_originals(pairs, auto):
    """pairs: list of (in_path, out_path) that converted successfully. Offer to move the
    originals to the OS trash - but only ones with a real, non-empty, UNIQUELY-owned output
    at a different path. If there's no trash mechanism, keep everything (never hard-delete)."""
    # Count outputs so a source whose output is shared by another pair is never deleted
    # (main() already prevents batch collisions; this is defensive depth for a delete op).
    counts = {}
    for _s, out in pairs:
        if out:
            counts[os.path.normcase(os.path.realpath(out))] = \
                counts.get(os.path.normcase(os.path.realpath(out)), 0) + 1
    victims = []
    for src, out in pairs:
        if not (out and os.path.isfile(out) and os.path.getsize(out) > 0):
            continue
        out_key = os.path.normcase(os.path.realpath(out))
        if counts[out_key] > 1:
            continue  # output shared by >1 input - unsafe to delete any of their sources
        if out_key == os.path.normcase(os.path.realpath(src)):
            continue  # in-place conversion - the "original" IS the output
        victims.append(src)
    if not victims:
        return

    kind = trash_kind()
    if kind == "none":
        print(f"\n{RED}Not deleting originals: no Recycle Bin / trash tool found "
              f"(install trash-cli or gio to enable). Kept all {len(victims)}.{RST}",
              file=sys.stderr)
        return
    where = {"recycle": "Recycle Bin", "trash": "Trash"}[kind]
    header = (f"{BOLD}Moving {len(victims)} original(s) to the {where}:{RST}" if auto
              else f"{BOLD}Delete {len(victims)} original(s)?{RST} "
                   f"{DIM}(moved to the {where} - recoverable){RST}")
    print(f"\n{header}")
    for p in victims[:10]:
        print(f"  {DIM}- {p}{RST}")
    if len(victims) > 10:
        print(f"  {DIM}... and {len(victims) - 10} more{RST}")
    if not auto:
        print(f"{DIM}Proceed? [y/N]{RST} ", end="", flush=True)
        try:
            ans = input().strip().lower()
        except (EOFError, KeyboardInterrupt):
            ans = ""
        if ans not in ("y", "yes"):
            print("Kept originals.")
            return
    moved = 0
    for p in victims:
        if send_to_trash(p):
            moved += 1
        else:
            print(f"{RED}x couldn't move to {where} (kept): {p}{RST}", file=sys.stderr)
    print(f"{GREEN}* moved {moved} original(s) to the {where}{RST}")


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
    if not opts["inputs"]:
        print(USAGE)
        return 0

    files = expand_inputs(opts["inputs"], opts["recursive"])
    missing = [f for f in files if not os.path.isfile(f)]
    files = [f for f in files if os.path.isfile(f)]
    for m in missing:
        print(f"{RED}File not found: {m}{RST}", file=sys.stderr)
    if not files:
        if not missing:
            print(f"{RED}No files matched.{RST}", file=sys.stderr)
        return 1

    if len(files) > 1 and opts["out"]:
        print(f"{RED}--out names a single file; use --outdir for multiple inputs.{RST}",
              file=sys.stderr)
        return 2

    # Decide the target format for every input first (one picker per extension when
    # --to wasn't given), so the whole run is planned before anything is written.
    plan = plan_recipes(files, opts)
    if not plan:
        return 0 if not opts["to"] else 1
    files = [f for f in files if f in plan]

    # Drop any input whose output would clobber (a) another input's output (e.g. same-stem
    # files sharing --outdir) or (b) another input's source file. Either would destroy data,
    # and deleting originals afterwards would then bin the wrong source.
    skipped = []
    if len(files) > 1:
        src_keys = {os.path.normcase(os.path.realpath(f)): f for f in files}
        claimed, kept = {}, []
        for f in files:
            stem = os.path.splitext(os.path.basename(f))[0]
            base = os.path.abspath(opts["outdir"]) if opts["outdir"] else os.path.dirname(os.path.abspath(f))
            out_key = os.path.normcase(os.path.realpath(
                os.path.join(base, f"{stem}.{plan[f]['dst']}")))
            self_key = os.path.normcase(os.path.realpath(f))
            if out_key in src_keys and out_key != self_key:
                print(f"{RED}x skipping {f}: its output would overwrite "
                      f"{src_keys[out_key]}{RST}", file=sys.stderr)
                skipped.append(f)
            elif out_key in claimed:
                print(f"{RED}x skipping {f}: its output collides with {claimed[out_key]}{RST}",
                      file=sys.stderr)
                skipped.append(f)
            else:
                claimed[out_key] = f
                kept.append(f)
        files = kept

    # Ask about the originals up front, right after the format choice - unless a flag
    # already settled it, or we're not attached to a terminal (scripts never get asked).
    if opts["keep"]:
        want_delete = False
    elif opts["delete_original"]:
        want_delete = True
    elif sys.stdin.isatty() and files:
        want_delete = ask_delete_originals(len(files))
    else:
        want_delete = False

    results = []  # (in_path, out_or_None)
    last_desc = None
    for f in files:
        show = plan[f]["desc"] != last_desc  # only re-announce when the recipe changes
        last_desc = plan[f]["desc"]
        out = convert_one(f, plan[f], opts, show_desc=show)
        results.append((f, out))
        if out:
            print(f"{GREEN}* {out}{RST}")

    ok = [(f, o) for f, o in results if o]
    failed = [f for f, o in results if not o]
    total = len(results) + len(skipped)
    if total > 1:
        extra = ([f"{len(failed)} failed"] if failed else []) + \
                ([f"{len(skipped)} skipped"] if skipped else [])
        tail = f" {RED}({', '.join(extra)}){RST}" if extra else ""
        print(f"\n{BOLD}{len(ok)}/{total} converted{RST}{tail}")

    if want_delete:
        # Already consented; list what's going and do it (only verified conversions).
        delete_originals(ok, auto=True)

    return 1 if (failed or skipped) else 0


if __name__ == "__main__":
    sys.exit(main())
