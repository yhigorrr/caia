"""
User config + tool resolution for caia.

The shipped package contains NO machine-specific paths. Anything that isn't on the
PATH (e.g. Calibre's ebook-convert on Windows) goes in the user's config file:

    Windows:  %APPDATA%\\caia\\config.toml
    else:     $XDG_CONFIG_HOME/caia/config.toml  (or ~/.config/caia/config.toml)

Config format (TOML):

    [tools]
    ebook-convert = "C:/Program Files/Calibre2/ebook-convert.exe"   # off-PATH binary
    markitdown    = ["C:/venv/Scripts/python.exe", "-m", "markitdown"]   # multi-arg command
    pandoc        = "pandoc"                                        # add a brand-new tool

    [[recipes]]                                                     # extra/override recipes
    src = "pdf"
    dst = "md"
    tool = "docling"
    cmd = "{docling} convert {in} --to md --output {outdir}"
    produces = "{stem}.md"
    desc = "PDF -> Markdown (Docling)"
"""

import os
import shutil
import sys

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - we require >=3.11, this is just a clear failure
    tomllib = None

from caia.recipes import BUILTIN_RECIPES

APP = "caia"

# Built-in tools and the command name we look for on PATH.
BUILTIN_TOOL_NAMES = {
    "docling": "docling",
    "ebook-convert": "ebook-convert",
    "markitdown": "markitdown",
    "ffmpeg": "ffmpeg",
    "magick": "magick",
}

# Shown in --list / errors when a tool is missing (machine-agnostic).
HINTS = {
    "docling":       "pip install docling",
    "ebook-convert": "install Calibre, then add its path under [tools] in your config "
                     "(see `caia --config`)",
    "markitdown":    "uv tool install 'markitdown[all]'  (or pipx install 'markitdown[all]')",
    "ffmpeg":        "install FFmpeg and put it on PATH",
    "magick":        "install ImageMagick and put it on PATH",
    "whisper":       "install uv (astral.sh/uv); caia runs faster-whisper via uvx",
}


def config_path():
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, APP, "config.toml")


def load_config():
    path = config_path()
    if tomllib is None or not os.path.isfile(path):
        return {}
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        print(f"caia: ignoring bad config at {path}: {e}", file=sys.stderr)
        return {}


def _resolve_value(value):
    """A config tool value -> usable command, or None. Accepts a bare command name
    (looked up on PATH), an absolute path, or a list (multi-arg command)."""
    if isinstance(value, list):
        return value
    found = shutil.which(value)
    if found:
        return found
    if os.path.isfile(value):
        return value
    return None


def build_tools(cfg):
    """Resolve every tool: PATH first, then apply [tools] overrides/additions from config."""
    tools = {name: shutil.which(cmd) for name, cmd in BUILTIN_TOOL_NAMES.items()}
    # whisper runs through uvx so nothing has to be installed ahead of time.
    tools["whisper"] = ["uvx", "whisper-ctranslate2"] if shutil.which("uvx") else None
    for key, value in (cfg.get("tools") or {}).items():
        tools[key] = _resolve_value(value)
    return tools


def all_recipes(cfg):
    """User recipes first so they win on ties (same src->dst), then the built-ins."""
    return list(cfg.get("recipes") or []) + list(BUILTIN_RECIPES)


SAMPLE_CONFIG = """\
# caia config - tool path overrides and extra recipes.
# Only list tools that are NOT already on your PATH.

[tools]
# ebook-convert = "C:/Program Files/Calibre2/ebook-convert.exe"
# markitdown = ["C:/path/to/.venv/Scripts/python.exe", "-m", "markitdown"]
# pandoc = "pandoc"

# Extra or override recipes (same fields as the built-ins; yours win on ties).
# [[recipes]]
# src = "pdf"
# dst = "md"
# tool = "docling"
# cmd = "{docling} convert {in} --to md --output {outdir}"
# produces = "{stem}.md"
# desc = "PDF -> Markdown (Docling)"
"""
