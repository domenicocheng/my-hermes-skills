#!/usr/bin/env python3
"""Convert a Chinese article-review markdown to an EPUB.

Why this exists: the user reads on a dedicated e-reader that doesn't render
markdown well but handles EPUB nicely. Source-of-truth .md is still the
canonical artifact (per user preference 2026-06-27); the EPUB is a
derived reading view.

Pipeline:
  1. Read the .md
  2. Auto-promote numbered sections ("一、" → H1, "1)" / "(1)" → H3) so pandoc
     produces a navigable TOC. The source .md uses these pseudo-headers
     because that's what the user-facing review style already produces;
     we don't rewrite the source, just synthesize heading levels at convert time.
  3. Render with pandoc to EPUB3, with Chinese font metadata, a real title
     (parsed from the first heading line "AI 新文章点评 · <topic> (<source>, <date>)"),
     and an author extracted from the "作者:" line.
  4. Write to <stem>.epub alongside the .md.

Usage:
  md2epub.py <file.md> [<file2.md> ...]
  md2epub.py ~/articles/*.md
  # Output is sibling .epub; existing file overwritten.

Exit codes:
  0  success
  2  no input files / file not found
  3  pandoc not on PATH (install via apt: sudo apt-get install pandoc)
  4  pandoc conversion failed (bad source / font issue / etc.)
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# --- heading promotion rules (Chinese review style)
H1_PAT = re.compile(r"^([一二三四五六七八九十]+)、(.+)$")           # 一、文章核心观点
H2_PAT = re.compile(r"^(\d+)\)\s*(.+)$")                          # 1) 定义
H3_PAT = re.compile(r"^[（(](\d+)[)）]\s*(.+)$")                   # (1) ... 或 (1) ...
# Original H1 (# / ## / ###) is left alone

# "作者:..." line → EPUB metadata
AUTHOR_PAT = re.compile(r"^作者[::]\s*(.+)$", re.MULTILINE)
TITLE_PAT  = re.compile(r"^#\s+(.+)$")   # H1 produced after promotion


def promote_headings(text: str) -> tuple[str, str | None, str | None]:
    """Rewrite pseudo-headers in-place. Returns (rewritten, title, author).

    Title is taken from the FIRST NON-EMPTY line of the source (which is the
    user-facing review's header line — e.g. "AI 新文章点评 · 2026 This is AGI
    (Sequoia, 2026-01-14)"). That line is NOT promoted to a markdown H1
    because the user wants it readable as a subtitle block, not a giant
    heading on top.
    """
    raw_lines = text.splitlines()
    title: str | None = None
    author: str | None = None
    out: list[str] = []

    # capture author before rewriting
    m = AUTHOR_PAT.search(text)
    if m:
        author = m.group(1).strip()

    for line in raw_lines:
        s = line.rstrip()
        if not s.strip():
            out.append("")
            continue
        # First non-empty line is the title — keep as-is (it'll be set as
        # EPUB metadata, not rendered as a giant H1).
        if title is None:
            title = s.strip()
            out.append(s)
            continue
        # existing real markdown headers — leave alone
        if s.lstrip().startswith("#"):
            out.append(s)
            continue
        if H1_PAT.match(s):
            out.append("# " + s)         # H1 — these are the real chapter heads
        elif H2_PAT.match(s):
            out.append("## " + s)        # H2 — subsection
        elif H3_PAT.match(s):
            out.append("### " + s)       # H3 — sub-subsection
        else:
            out.append(s)

    return "\n".join(out) + "\n", title, author


def md_to_epub(md_path: Path, out_path: Path) -> int:
    if not md_path.exists():
        print(f"error: {md_path} not found", file=sys.stderr)
        return 2
    src = md_path.read_text(encoding="utf-8")
    promoted, title, author = promote_headings(src)

    # write to a temp .md beside the original (avoids polluting the canonical
    # .md with promoted headings)
    tmp_md = md_path.with_suffix(".promoted.md")
    tmp_md.write_text(promoted, encoding="utf-8")

    cmd = [
        "pandoc",
        str(tmp_md),
        "-o", str(out_path),
        # Use markdown_strict (CommonMark-ish) instead of pandoc's default
        # extended markdown. The extended reader has a known interaction with
        # Chinese punctuation + a leading non-# title line that silently drops
        # all subsequent ATX headers (verified pandoc 3.1.3, June 2026).
        # markdown_strict correctly parses every # / ## / ### ATX header.
        "--from=markdown_strict",
        "--to", "epub3",
        "--toc", "--toc-depth=2",           # nav.xhtml: H1 + H2
        "--split-level=1",                  # any H1 triggers a new chapter
        "--epub-chapter-level=1",
        "--metadata", f"title={title or md_path.stem}",
        "--metadata", "lang=zh-CN",
        "--metadata", "language=zh-CN",
    ]
    if author:
        cmd += ["--metadata", f"author={author}"]
    # Chinese font + smoothed heading-size curve.
    #
    # Heading-size curve (relative to body = 1.0em):
    #   pandoc default:  h1=2.0  h2=1.5  h3=1.3  h4=1.2  h5=1.1  h6=1.0
    #                    ^ 0.5 jump — h1 visually dwarfs h2, looks like "title+subtitle"
    #                      rather than "level 1 → level 2 of the same hierarchy"
    #   ours:            h1=1.4  h2=1.2  h3=1.1  h4=1.05 h5=1.0  h6=1.0
    #                    ^ smooth ~10% steps, hierarchy reads as a gradient.
    #
    # Other tweaks vs pandoc default:
    #   - Drop page-break-before on h1: with 6 H1 chapters per review that
    #     forced 6 blank-page starts on most e-readers, making the book feel
    #     like 6 separate pamphlets stitched together. Now h1 sits at the
    #     top of the same page; chapter breaks happen naturally via
    #     --split-level=1.
    #   - Tighter margins between same-level blocks so the document
    #     doesn't feel airy on a 6" e-ink screen.
    #   - Chinese line-height 1.6 (CJK characters need more vertical room
    #     than Latin default 1.2).
    css_path = out_path.parent / "_epub_chinese.css"
    css_path.write_text("""\
@font-face {
  font-family: "WQY";
  src: url("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc");
}
body, p, li, h1, h2, h3, h4, h5, h6 {
  font-family: "WQY", "Noto Sans CJK SC", "Droid Sans Fallback", serif;
  line-height: 1.6;
}
h1 {
  font-size: 1.4em;
  font-weight: bold;
  margin: 1.2em 0 0.4em 0;
  text-indent: 0;
}
h2 {
  font-size: 1.2em;
  font-weight: bold;
  margin: 1.0em 0 0.3em 0;
  text-indent: 0;
}
h3 {
  font-size: 1.1em;
  font-weight: bold;
  margin: 0.9em 0 0.25em 0;
  text-indent: 0;
}
h4 {
  font-size: 1.05em;
  font-weight: bold;
  margin: 0.8em 0 0.2em 0;
  text-indent: 0;
}
h5, h6 {
  font-size: 1.0em;
  font-weight: bold;
  margin: 0.7em 0 0.2em 0;
  text-indent: 0;
}
""")
    cmd += ["--css", str(css_path)]

    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        print("error: pandoc not on PATH. Install: sudo apt-get install pandoc",
              file=sys.stderr)
        return 3
    if r.returncode != 0:
        print(f"error: pandoc failed for {md_path}:\n{r.stderr}", file=sys.stderr)
        return 4

    # cleanup the intermediate
    try:
        tmp_md.unlink()
    except OSError:
        pass
    print(f"OK  {md_path.name}  →  {out_path.name}  ({out_path.stat().st_size} B)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Convert article-review .md files to EPUB via pandoc",
    )
    ap.add_argument("files", nargs="+", type=Path, help="input .md files")
    args = ap.parse_args()

    if not shutil.which("pandoc"):
        print("error: pandoc not on PATH. Install: sudo apt-get install pandoc",
              file=sys.stderr)
        return 3

    rc = 0
    for f in args.files:
        out = f.with_suffix(".epub")
        sub_rc = md_to_epub(f, out)
        rc = rc or sub_rc
    return rc


if __name__ == "__main__":
    sys.exit(main())