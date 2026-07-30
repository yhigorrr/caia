"""
recipes.py - the built-in conversion registry.

To add a conversion you can either edit this file (if you installed caia editable)
or - without touching the source - add a [[recipes]] block to your user config
(run `caia --config` to find it). Both use the same schema:

    {
        "src":  "pdf",                 # input extension (no dot), or a list of extensions
        "dst":  "md",                  # the format you type after --to
        "tool": "docling",             # primary tool (used for the --list availability check)
        "cmd":  "{docling} convert {in} --to md --output {outdir}",
        "produces": "{stem}.md",       # filename the tool writes INTO {outdir} (omit if cmd uses {out})
        "desc": "PDF -> Markdown (Docling)",
    }

Placeholders the runner substitutes (paths are absolute):
    {in}        input file
    {out}       final output file  (use this when the tool lets you name the output directly)
    {outdir}    output directory   (use this + "produces" when the tool names the file itself)
    {stem}      input filename without extension
    {tmpdir}    a fresh temp directory for this run (for pipeline intermediates)
    {docling} {ebook-convert} {markitdown} {ffmpeg} {magick} {whisper}  (and any tool you
                define in your config's [tools]) -> the resolved tool/command

Two shapes:
    - single step:  "cmd": "..."                       (a string)
    - pipeline:     "steps": ["...", "..."]            (a list, run in order)

Rules of thumb:
    - Tool writes where YOU name it -> put {out} in the command. No "produces" needed.
    - Tool writes into a directory and names the file itself (docling, whisper) ->
      pass {outdir} and set "produces" to the filename it creates (e.g. "{stem}.md").
    - "src" may be a list to cover many extensions; add "cat" for a nice --list label.
    - Order matters on ties (same src->dst): the FIRST match is the default, others need --tool.

Anything after a literal `--` on the command line is appended to the (last) command,
so you can pass tool-specific flags ad hoc:
    caia clip.mp4 --to mp4 -- -crf 20
    caia talk.mp3 --to txt -- --model medium
"""

IMAGE_EXTS = ["png", "jpg", "jpeg", "tiff", "tif", "webp", "bmp", "gif", "heic"]
AUDIO_EXTS = ["mp3", "wav", "m4a", "flac", "aac", "ogg", "opus", "wma"]
# Transport streams (camcorders, DVB/PVR recordings, HLS segments). Listed separately
# because they remux into MP4 losslessly - see the TS -> MP4 recipe below.
STREAM_EXTS = ["ts", "m2ts", "mts", "tsv"]
VIDEO_EXTS = ["mp4", "mkv", "mov", "webm", "avi", "m4v"] + STREAM_EXTS

BUILTIN_RECIPES = [
    # ------------------------------------------------------------------ Docling
    {"src": "pdf", "dst": "md",   "tool": "docling",
     "cmd": "{docling} convert {in} --to md --output {outdir}",
     "produces": "{stem}.md",   "desc": "PDF -> Markdown (Docling)"},
    {"src": "pdf", "dst": "json", "tool": "docling",
     "cmd": "{docling} convert {in} --to json --output {outdir}",
     "produces": "{stem}.json", "desc": "PDF -> JSON / structured (Docling)"},
    {"src": "pdf", "dst": "txt",  "tool": "docling",
     "cmd": "{docling} convert {in} --to text --output {outdir}",
     "produces": "{stem}.txt",  "desc": "PDF -> plain text (Docling)"},
    {"src": "pdf", "dst": "html", "tool": "docling",
     "cmd": "{docling} convert {in} --to html --output {outdir}",
     "produces": "{stem}.html", "desc": "PDF -> HTML (Docling)"},
    {"src": "pdf", "dst": "yaml", "tool": "docling",
     "cmd": "{docling} convert {in} --to yaml --output {outdir}",
     "produces": "{stem}.yaml", "desc": "PDF -> YAML (Docling)"},
    # PDF -> DOCX: docling has no docx output, so extract to HTML then let Calibre make the docx.
    {"src": "pdf", "dst": "docx", "tool": "docling",
     "steps": ["{docling} convert {in} --to html --output {tmpdir}",
               "{ebook-convert} {tmpdir}/{stem}.html {out}"],
     "desc": "PDF -> DOCX (Docling extract -> Calibre)"},
    # Image -> Markdown via OCR (Docling default; MarkItDown alt below).
    {"src": IMAGE_EXTS, "cat": "image", "dst": "md", "tool": "docling",
     "cmd": "{docling} convert {in} --to md --output {outdir}",
     "produces": "{stem}.md", "desc": "Image -> Markdown / OCR (Docling)"},

    # ----------------------------------------------------------------- Calibre
    {"src": "epub", "dst": "pdf",  "tool": "ebook-convert",
     "cmd": "{ebook-convert} {in} {out}", "desc": "EPUB -> PDF (Calibre)"},
    {"src": "epub", "dst": "docx", "tool": "ebook-convert",
     "cmd": "{ebook-convert} {in} {out}", "desc": "EPUB -> DOCX (Calibre)"},
    {"src": "epub", "dst": "txt",  "tool": "ebook-convert",
     "cmd": "{ebook-convert} {in} {out}", "desc": "EPUB -> TXT (Calibre)"},
    {"src": "epub", "dst": "htmlz", "tool": "ebook-convert",
     "cmd": "{ebook-convert} {in} {out}", "desc": "EPUB -> HTML (zipped .htmlz, Calibre)"},
    {"src": "epub", "dst": "azw3", "tool": "ebook-convert",
     "cmd": "{ebook-convert} {in} {out}", "desc": "EPUB -> AZW3 (Calibre)"},
    {"src": "epub", "dst": "mobi", "tool": "ebook-convert",
     "cmd": "{ebook-convert} {in} {out}", "desc": "EPUB -> MOBI (Calibre)"},
    # EPUB -> Markdown: Calibre makes a clean DOCX, MarkItDown turns it into Markdown.
    {"src": "epub", "dst": "md", "tool": "ebook-convert",
     "steps": ["{ebook-convert} {in} {tmpdir}/{stem}.docx",
               "{markitdown} {tmpdir}/{stem}.docx -o {out}"],
     "desc": "EPUB -> Markdown (Calibre -> MarkItDown)"},

    # ---------------------------------------------------------------- MarkItDown
    {"src": "docx", "dst": "md", "tool": "markitdown",
     "cmd": "{markitdown} {in} -o {out}", "desc": "DOCX -> Markdown (MarkItDown)"},
    {"src": "pptx", "dst": "md", "tool": "markitdown",
     "cmd": "{markitdown} {in} -o {out}", "desc": "PPTX -> Markdown (MarkItDown)"},
    {"src": "xlsx", "dst": "md", "tool": "markitdown",
     "cmd": "{markitdown} {in} -o {out}", "desc": "XLSX -> Markdown (MarkItDown)"},
    {"src": ["html", "htm"], "cat": "html", "dst": "md", "tool": "markitdown",
     "cmd": "{markitdown} {in} -o {out}", "desc": "HTML -> Markdown (MarkItDown)"},
    {"src": IMAGE_EXTS, "cat": "image", "dst": "md", "tool": "markitdown",
     "cmd": "{markitdown} {in} -o {out}", "desc": "Image -> Markdown (MarkItDown, alt)"},

    # ------------------------------------------------------ Whisper (via uvx)
    # First run downloads the model once; thereafter it's cached. CPU+int8 by default.
    {"src": AUDIO_EXTS, "cat": "audio", "dst": "txt", "tool": "whisper",
     "cmd": "{whisper} {in} --model base --device cpu --compute_type int8 --output_format txt --output_dir {outdir}",
     "produces": "{stem}.txt", "desc": "Audio -> Text (faster-whisper)"},
    {"src": AUDIO_EXTS, "cat": "audio", "dst": "srt", "tool": "whisper",
     "cmd": "{whisper} {in} --model base --device cpu --compute_type int8 --output_format srt --output_dir {outdir}",
     "produces": "{stem}.srt", "desc": "Audio -> Subtitles .srt (faster-whisper)"},
    {"src": AUDIO_EXTS, "cat": "audio", "dst": "vtt", "tool": "whisper",
     "cmd": "{whisper} {in} --model base --device cpu --compute_type int8 --output_format vtt --output_dir {outdir}",
     "produces": "{stem}.vtt", "desc": "Audio -> Subtitles .vtt (faster-whisper)"},
    {"src": AUDIO_EXTS, "cat": "audio", "dst": "json", "tool": "whisper",
     "cmd": "{whisper} {in} --model base --device cpu --compute_type int8 --output_format json --output_dir {outdir}",
     "produces": "{stem}.json", "desc": "Audio -> JSON segments (faster-whisper)"},

    # ----------------------------------------------- FFmpeg + Whisper (pipeline)
    {"src": VIDEO_EXTS, "cat": "video", "dst": "txt", "tool": "whisper",
     "steps": ["{ffmpeg} -y -i {in} -vn -ac 1 -ar 16000 {tmpdir}/{stem}.wav",
               "{whisper} {tmpdir}/{stem}.wav --model base --device cpu --compute_type int8 --output_format txt --output_dir {outdir}"],
     "produces": "{stem}.txt", "desc": "Video -> Text (FFmpeg + faster-whisper)"},
    {"src": VIDEO_EXTS, "cat": "video", "dst": "srt", "tool": "whisper",
     "steps": ["{ffmpeg} -y -i {in} -vn -ac 1 -ar 16000 {tmpdir}/{stem}.wav",
               "{whisper} {tmpdir}/{stem}.wav --model base --device cpu --compute_type int8 --output_format srt --output_dir {outdir}"],
     "produces": "{stem}.srt", "desc": "Video -> Subtitles .srt (FFmpeg + faster-whisper)"},

    # ------------------------------------------------- Container remux (lossless)
    # A .ts transport stream almost always already holds H.264/AAC, so going to MP4 is
    # just a container swap: no re-encode, no quality loss, near-instant. This must come
    # BEFORE the generic video -> mp4 recipe below so it wins the tie.
    # If a particular file has MP4-incompatible audio (e.g. MP2), force a real re-encode:
    #   caia clip.ts --to mp4 -- -c:v libx264 -crf 18 -c:a aac
    {"src": STREAM_EXTS, "cat": "video", "dst": "mp4", "tool": "ffmpeg",
     "cmd": "{ffmpeg} -y -i {in} -c copy -movflags +faststart {args} {out}",
     "desc": "TS -> MP4 (lossless remux, no re-encode)"},

    # ----------------------------------------------------------------- FFmpeg
    # These default to HIGH QUALITY. To make a smaller file, override per-run with `--`,
    # e.g.  caia clip.mp4 --to mp4 -- -crf 28     ({args} sits before {out} so ffmpeg,
    # which only honours output options placed BEFORE the output file, takes the override).
    {"src": VIDEO_EXTS, "cat": "video", "dst": "mp3", "tool": "ffmpeg",
     "cmd": "{ffmpeg} -y -i {in} -vn -b:a 320k {args} {out}", "desc": "Video -> MP3 (extract audio, 320k)"},
    {"src": VIDEO_EXTS, "cat": "video", "dst": "wav", "tool": "ffmpeg",
     "cmd": "{ffmpeg} -y -i {in} -vn -c:a pcm_s16le {args} {out}",
     "desc": "Video -> WAV (extract audio, lossless, keeps source rate/channels)"},
    # Two-pass palette = sharp, properly-dithered gif instead of a muddy single-pass one.
    {"src": VIDEO_EXTS, "cat": "video", "dst": "gif", "tool": "ffmpeg",
     "steps": ["{ffmpeg} -y -i {in} -vf \"fps=15,scale=720:-1:flags=lanczos,palettegen\" {tmpdir}/palette.png",
               "{ffmpeg} -y -i {in} -i {tmpdir}/palette.png -filter_complex \"fps=15,scale=720:-1:flags=lanczos[x];[x][1:v]paletteuse\" {args} {out}"],
     "desc": "Video -> GIF (15fps, 720px, 2-pass palette = high quality)"},
    {"src": VIDEO_EXTS, "cat": "video", "dst": "mp4", "tool": "ffmpeg",
     "cmd": "{ffmpeg} -y -i {in} -c:v libx264 -crf 18 -preset slow -pix_fmt yuv420p -c:a aac -b:a 192k {args} {out}",
     "desc": "Video -> MP4 (high quality, crf 18, visually lossless)"},
    {"src": AUDIO_EXTS, "cat": "audio", "dst": "mp3", "tool": "ffmpeg",
     "cmd": "{ffmpeg} -y -i {in} -b:a 320k {args} {out}", "desc": "Audio -> MP3 (320k)"},
    {"src": AUDIO_EXTS, "cat": "audio", "dst": "wav", "tool": "ffmpeg",
     "cmd": "{ffmpeg} -y -i {in} -c:a pcm_s16le {args} {out}",
     "desc": "Audio -> WAV (lossless, keeps source rate/channels)"},

    # -------------------------------------------------------------- ImageMagick
    # {args} before {out} so overrides apply, e.g.  caia photo.png --to jpg -- -quality 92
    {"src": IMAGE_EXTS, "cat": "image", "dst": "jpg",  "tool": "magick",
     "cmd": "{magick} {in} {args} {out}", "desc": "Image -> JPG"},
    {"src": IMAGE_EXTS, "cat": "image", "dst": "png",  "tool": "magick",
     "cmd": "{magick} {in} {args} {out}", "desc": "Image -> PNG"},
    {"src": IMAGE_EXTS, "cat": "image", "dst": "webp", "tool": "magick",
     "cmd": "{magick} {in} {args} {out}", "desc": "Image -> WebP"},
    {"src": IMAGE_EXTS, "cat": "image", "dst": "pdf",  "tool": "magick",
     "cmd": "{magick} {in} {args} {out}", "desc": "Image -> PDF"},

    # --------------------------------------------------- Web -> Markdown (stubs)
    # Not wired up (URLs aren't files). Kept as a reminder:
    #   Jina Reader (no key):  https://r.jina.ai/<url>  ->  save body as .md
    #   Firecrawl (API key):   POST https://api.firecrawl.dev/v1/scrape
]
