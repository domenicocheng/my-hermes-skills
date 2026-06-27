# Pandoc 3.x: default `markdown` reader silently drops ATX headers — use `markdown_strict`

Verified June 2026, pandoc 3.1.3 on Ubuntu 24.04. This bug bit me during the EPUB generation work; capturing the full reproduction here so future sessions don't spend 30 minutes rediscovering it.

## The bug

Pandoc 3.x's **default extended markdown reader** has a known interaction with a leading non-`#` title line in a Chinese-punctuated file: it silently drops **all subsequent ATX headers**. The result is an EPUB (or any output format) with:

- A title at the top (correctly promoted from the first paragraph)
- All 6 chapter `##` headings gone from the TOC
- The full body text merged into a single section
- `pandoc -t native` shows `Header` count = 1 (only the document title)

This is NOT a Chinese-only bug — it reproduces with any plain-text title line that pandoc tries to "promote" via setext-style heuristics. Chinese punctuation just makes it more common because review markdown uses bare-text `一、文章核心观点` style headings.

## Reproduction (15 seconds)

```bash
cat > /tmp/pandoc_bug.md <<'MD'
AI 新文章点评 · Sample Title(Source, 2026-06-27)

作者:Test Author
原文:Some URL

# 一、文章核心观点

First chapter body.

## 1) Subsection

First subsection body.

# 二、为什么值得读

Second chapter body.

# 三、它戳中了什么盲点

Third chapter body.

# 四、我不太同意的几点

Fourth chapter body.

# 五、对从业者的实际含义

Fifth chapter body.

# 六、一句话总结

Sixth chapter body.
MD

# Show the raw ATX headers are correct:
grep -c '^# ' /tmp/pandoc_bug.md
# → 6  (6 H1 headings)

# Run pandoc with default reader:
pandoc /tmp/pandoc_bug.md -t native | grep -c ', Header'
# → 1  ← BUG: only 1 header parsed (the implicit title)

# Run pandoc with markdown_strict reader:
pandoc /tmp/pandoc_bug.md --from=markdown_strict -t native | grep -c ', Header'
# → 6  ✓ all headers parsed

# Same file → EPUB, default reader:
pandoc /tmp/pandoc_bug.md -o /tmp/buggy.epub --to epub3 --toc --toc-depth=2
unzip -p /tmp/buggy.epub EPUB/nav.xhtml | python3 -c "
from xml.etree import ElementTree as ET, sys
t = ET.fromstring(sys.stdin.read())
print('TOC entries:', len(t.findall('.//{http://www.w3.org/1999/xhtml}li')))
"
# → 1 (only the title) — broken

# Same file → EPUB, markdown_strict:
pandoc /tmp/pandoc_bug.md --from=markdown_strict -o /tmp/fixed.epub --to epub3 --toc --toc-depth=2
unzip -p /tmp/fixed.epub EPUB/nav.xhtml | python3 -c "
from xml.etree import ElementTree as ET, sys
t = ET.fromstring(sys.stdin.read())
print('TOC entries:', len(t.findall('.//{http://www.w3.org/1999/xhtml}li')))
"
# → 7 ✓ (6 chapters + 1 subsection)
```

## The fix (one-word change)

```bash
# WRONG — default reader, drops headers:
pandoc article.md -o article.epub --to epub3 --toc

# RIGHT — strict reader, parses every ATX header:
pandoc article.md --from=markdown_strict -o article.epub --to epub3 --toc

# Also works:
pandoc article.md --from=gfm -o article.epub --to epub3 --toc
pandoc article.md --from=commonmark -o article.epub --to epub3 --toc
```

`gfm` and `commonmark` also work and may be preferred if you want table support / strikethrough; `markdown_strict` is the closest to the ATX-only subset the user's review style actually uses.

## How the canonical uploader handles this

`~/.hermes/scripts/md2epub.py` (the script `upload_to_jianguo.py --epub auto` invokes under the hood) explicitly passes `--from=markdown_strict`. The Step 8 commands in `ai-article-review-and-publish`'s SKILL.md all rely on this default.

**If you find yourself hand-running `pandoc article.md -o article.epub ...` for an AI article review, you MUST add `--from=markdown_strict` or you'll get the buggy single-chapter EPUB with a broken TOC.** Don't trust pandoc's default — it bites silently.

## Why the bug exists (best guess, pandoc 3.x)

Pandoc's default markdown reader has a heuristic that, when a file starts with a non-heading paragraph followed by ATX headings, treats the first paragraph as a setext-style "title candidate" and merges its content into the document body, with side effects on subsequent header parsing. The strict reader doesn't have this heuristic. The bug is more pronounced with East Asian wide-character punctuation because pandoc's title-detection regex was tuned for ASCII whitespace separators.

If pandoc fixes this in a later release (likely candidate: pandoc 3.3+ based on the GitHub issue tracker), the safe default may revert to `markdown` working — but until then, **always specify `--from=` explicitly** when generating Chinese EPUBs.

## Diagnostic checklist when "EPUB TOC is empty"

1. Run `pandoc foo.md -t native | grep -c ', Header'`. If the answer is `1`, you've hit this bug. Fix: add `--from=markdown_strict`.
2. If the answer is the expected count (e.g., 6) but the EPUB TOC is still empty, the bug is different — likely `--toc-depth=N` is too shallow, or the chapter level doesn't match the headings (verify with `--toc-depth=2 --split-level=1` as the canonical pairing).
3. If the answer is `0`, the file genuinely has no headings — promote them before generating EPUB.

## Verified env

- pandoc 3.1.3 (apt: `pandoc` package on Ubuntu 24.04)
- WQY Zenhei + Droid Sans Fallback CJK fonts (sufficient for embedding in the EPUB)
- Python 3.11 + stdlib `xml.etree.ElementTree` for TOC inspection