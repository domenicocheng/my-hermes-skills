---
name: ai-article-review-and-publish
description: "Use when the user asks for a deep review of a recent AI article (or asks for one repeatedly, e.g. \"去外网找一篇比较深度的AI新文章写个点评给我 存到飞书\"). Covers the end-to-end workflow: pick a depth-over-breadth source, read carefully, write a Chinese review that adds the agent's own perspective (not summary), publish to Feishu under the correct sub-folder, and optionally archive the markdown source to the user's personal cloud (JianguoYun / WebDAV) for backup. Companion to `feishu-artemis-folder` for the publishing half and `webdav-cloud-upload` for the archive half. Not for: factual Q&A about a known article, summarizing a paper the user already has, or generating fake reviews without actually reading."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [ai-research, content-curation, review-writing, feishu-publish, artemis, user-preference]
    related_skills: [feishu-artemis-folder, arxiv, china-macro-data-sourcing, hermes-web-search-backends]
---

# AI Article Deep Review → Feishu Publish

The user repeatedly asks for "一篇比较深度的 AI 新文章写个点评给我 存到飞书". This skill encodes that whole loop. Two halves:

1. **Curation + review** (this skill) — pick source, read, write review with own perspective
2. **Publishing** (`feishu-artemis-folder`) — pick/create the right sub-folder, write the docx

The user values **depth over breadth**. They explicitly call out "深度". A list of headlines or a summary is not what they want — they want something with original take, structured critique, and actionable implications.

## When to Use

- "去外网找一篇比较深度的AI新文章写个点评给我 存到飞书"
- "找一篇新 AI 文章,写个评论" / "write me a review of a recent AI paper"
- Any variant of "find + read + review + save to Feishu" for an AI topic

## When NOT to Use

- User has already provided a specific URL/paper to review → just read & review, skip the curation step
- User wants a quick factual answer about an article (no review, no save)
- User wants to read multiple articles — the workflow is one-at-a-time per session unless they say otherwise

## Source Selection (depth-first)

The user has been satisfied with articles from these sources. Prefer them, in roughly this order:

1. **Quality individual blogs** — Simon Willison (simonwillison.net), Stratechery (stratechery.com), Interconnects (interconnects.ai), Latent Space, One Useful Thing. These give 5-15K character essays with original takes — exactly what "深度" means here.
2. **arXiv papers with strong methodology** — search `cat:cs.AI` or `cat:cs.CL`, sort by submittedDate. Prefer papers with: clear problem statement, novel theoretical or empirical contribution, large-scale experiments, **not** tiny incremental benchmarks. Concrete good-example: `arXiv:2606.27288v1` (Co-Failure Ceiling, 67 models).
3. **Substack newsletters** — Import AI, The Batch (deeplearning.ai). RSS feeds via `https://<name>.substack.com/feed` work when search backends are down.
4. **HN Algolia API** — `https://hn.algolia.com/api/v1/search?query=AI&tags=story` for serendipity, but pick carefully (lots of fluff).

**Avoid**: pure news roundups, vendor announcements without analysis, "Top 10 AI tools this week" content. These score 0 on the depth dimension.

## Workflow

### Step 1: Probe which sources are reachable

```bash
for url in simonwillison.net stratechery.com interconnects.ai lastweekin.ai arxiv.org; do
  curl -sS -o /dev/null -w "%{http_code} %{time_total}s $url\n" --max-time 8 "https://$url"
done
```

Skip unreachable ones; lean on the reachable quality blogs. (On this host, `web_search` via SearXNG often fails — see `hermes-web-search-backends`. When it works, use it as a discovery shortcut; when it doesn't, fall back to direct curl + recent archive listings.)

### Step 2: Get candidate titles

For blogs, the index page typically has `/2026/MMM/DD/slug/` patterns:
```bash
curl -sS https://simonwillison.net/ | grep -oE 'href="/2026/[A-Z][a-z]{2}/[0-9]+/[^"]+"'
```
Filter out own links, sightings (iNaturalist), and library release posts. Look for:
- Long titles (signal of a real essay)
- Author name in title or known essayist (Pope Leo XIV encyclical, Figma CEO interview, etc.)
- Topic keywords matching "深度" — methodology, mechanism, framework, implication, decline, ceiling, convergence

### Step 3: Read the full article

```bash
curl -sS <article-url> > /tmp/article.html
# For Simon Willison style blogs: extract from <div class="entry"> to <div class="entryFooter">
```

Skim the first 700 chars to confirm depth, then read the rest. **If the article is a link blog** (mostly quotes + 1-paragraph commentary, <2K chars body) — skip, find another. Link blogs are not "深度".

### Step 4: Write the review (Chinese, structured)

Required structure (this is what the user has been happy with):

| Section | Purpose |
|---|---|
| **基本信息表格** | Title, author, source URL, date, type — for citation |
| **核心观点** (3-5 paragraphs) | Faithful but compressed summary of the article's main argument. Include concrete numbers (β=0.052, "2.5x underpricing", "94% → 10%" etc.) — they're the proof of depth. |
| **为什么值得读** (3 sub-points) | Why this piece matters NOW. Tie to current events/trend. |
| **它戳中了什么盲点** (3 sub-points) | What's under-reported or unappreciated about the topic. |
| **我不太同意的几点** (2-4 bullets) | Pushback. **Critical** — user values independent perspective, not agreement. |
| **对从业者的实际含义** (table by role) | Concrete takeaways tied to user's world (投研 / FOF / 内部工具 / AI 产品). |
| **一句话总结** (callout) | Memorable one-liner the user can quote. |

Style:
- Concise, opinionated, Chinese
- Use callouts for the punchlines and weak points
- Use a table for "implications by role" — scannable
- End with a "上一篇/下一篇" backward-link to ground continuity
- **Don't pad**. If the article is short, the review is short.

### Step 4b: Save the markdown source to `~/articles/` BEFORE building Feishu XML

**The user has a standing preference (set 2026-06-27, verbatim: "以后生成的这类点评文章都在本地存一份原始搞"): keep a local `.md` copy of every review.** Reason: the local file is the "原始搞" — the writing-time source. Avoids having to fetch from Feishu cloud later, and the original markdown is the canonical source for republishing, blog conversion, or training-data export. The word 原始搞 is load-bearing — it means the markdown as it was when you wrote the review, not a derivative re-extracted from Feishu's XML later (which is lossy on callout styling, footnote structure, and embedded media).

This step is **mandatory and runs before Step 5/6/8**. The local file is the source of truth; Feishu and cloud-archive are downstream views of the same content.

```bash
mkdir -p ~/articles
# Filename convention: YYYY-MM-DD-<short-slug>-<author-or-source>.md
# Example: ~/articles/2026-01-14-this-is-agi-sequoia.md
filename="~/articles/$(date +%Y-%m-%d)-<slug>.md"
# write the markdown body (the Chinese review, structured per Step 4)
# — do NOT include Feishu's <callout>/<h2>/etc XML wrappers here; this is plain markdown
```

Why this step is **mandatory and runs first**, not as an afterthought:

- The XML sent to Feishu wraps the markdown in `<callout>` / `<h2>` etc — once you have XML, reconstructing the original markdown is lossy.
- The cloud-archive `.md` is meant to be human-editable. If you only have the XML, you can't easily edit it.
- If the Feishu publish fails or you want to re-publish with a different title, the local `.md` is what you re-read.

### Step 5: Build the XML for Feishu

The CLI prepends `<title>` to content if you pass `--title`, so **strip leading `<title>` from the content file**. Use relative paths only (CLI rejects absolute paths).

```python
# In a Python heredoc — cwd must be a writable relative path (typically $HOME)
xml = '''<callout emoji="📌" background-color="light-blue" border-color="blue">
<p><b>作者:</b>...</p>
<p><b>原文:</b><a href="URL">TITLE</a></p>
<p><b>发表:</b>...</p>
</callout>

<h2>一、文章核心观点</h2>
...
'''
import re
xml_clean = re.sub(r'<title>.*?</title>\s*', '', xml, count=1, flags=re.S)
open('review.xml', 'w', encoding='utf-8').write(xml_clean)
```

### Step 6: Publish to the right sub-folder

This is the `feishu-artemis-folder` skill's job. Key points for this workflow:

- **Sub-folder**: `AI-文章点评` (`NaFaf3zFUl0EybdNq0mcam4hnlB`) is the established home. Reuse it.
- **Identity**: `--as user` (default; bot can't see user's space)
- **Title format**: `AI 新文章点评 · <short-topic> (<author-or-source>, <date>)` — keeps the folder visually sortable
- After create, run `docs +fetch` to confirm it landed in the right sub-folder, not the root
- After create, **update `references/sub-folder-index.md`** in `feishu-artemis-folder` with the new doc's token + title

```bash
cd $HOME
lark-cli docs +create --api-version v2 --as user \
  --parent-token NaFaf3zFUl0EybdNq0mcam4hnlB \
  --title "AI 新文章点评 · <topic> (<author>, <date>)" \
  --content @review.xml
```

### Step 7: Reply to user

A short message — title, URL, 2-sentence pitch, and an offer to pick another or change direction. **Don't repeat the whole review in chat** — it's already in Feishu.

### Step 8: Archive the review to cloud storage (MANDATORY, .md + .epub)

**The user has a standing preference for cloud archive** (set 2026-06-27 along with the local `.md` rule). Every review that gets published to Feishu also gets pushed to JianguoYun — **as both the canonical `.md` AND a reader-friendly `.epub`**. This is no longer opt-in; it's part of the publish workflow.

**EPUB rationale:** the user reads on a dedicated e-reader that doesn't render markdown well. The EPUB gets proper TOC navigation (one chapter per "一、" "二、" section), proper Chinese font metadata, and metadata (title/author/language) that e-readers index. The `.md` stays canonical for re-publishing, blog conversion, and edit-in-place.

The companion skill `webdav-cloud-upload` owns the upload half. It provides a stdlib-only reference uploader at `~/.hermes/scripts/upload_to_jianguo.py` (canonical install location for this host) that supports `--commit`, `--to`, `--force`, dry-run, and byte-level SHA-256 verification. Credentials live in `~/.hermes/.env` as `JIANGUO_BASE` / `JIANGUO_USER` / `JIANGUO_PASS` — never in argv.

The reference uploader's **`--epub {auto,on,off}`** flag (default `auto`, ON for `.md` inputs) handles the EPUB side-product automatically:

- **`.md` is uploaded** to `<remote_dir>/` (e.g. `AI文章点评/`)
- **`.epub` is generated** via `~/.hermes/scripts/md2epub.py` (calls pandoc with `markdown_strict` reader — see pitfalls for why the default pandoc reader silently drops headers)
- **`.epub` is uploaded** to `<remote_dir>-epub/` (e.g. `AI文章点评-epub/`)
- Both files are byte-verified with SHA-256

The dual-target layout (`AI文章点评/` for markdown, `AI文章点评-epub/` for epub) keeps each format's directory listing clean — markdown sources don't get interleaved with reader downloads.

**Use the canonical uploader — don't rebuild one.** When this task comes up, invoke `~/.hermes/scripts/upload_to_jianguo.py`. If a one-off uploader already exists from a previous session, it's a **disposable draft**, not the durable entry point — re-derive from the canonical script or delete it. Building a fresh WebDAV client each session burns 20+ minutes rediscovering the same quirks (Chinese-safe URL encoding, hex case-sensitivity, root PUT disabled, Hermes `***` redaction in env vars — all in `references/jianguoyun-quirks.md`).

```bash
# The local source-of-truth .md was already saved in Step 4b at ~/articles/<date>-<slug>.md
local_md="$HOME/articles/<date>-<slug>.md"

# 1. Single command uploads both .md AND .epub (default --epub auto behavior)
~/.hermes/scripts/upload_to_jianguo.py "$local_md" --commit
# → uploads to /AI文章点评/<date>-<slug>.md  AND  /AI文章点评-epub/<date>-<slug>.epub

# 2. Dry-run to preview the plan
~/.hermes/scripts/upload_to_jianguo.py "$local_md"
# → shows BOTH upload plans, exit 0, no actual network calls

# 3. Skip EPUB if you only want markdown
~/.hermes/scripts/upload_to_jianguo.py "$local_md" --commit --epub off

# 4. Override EPUB target dir (default is <remote_dir>-epub/)
~/.hermes/scripts/upload_to_jianguo.py "$local_md" \
    --to "AI文章点评" \
    --epub-to "Books/AI-Reviews" \
    --commit

# 5. Batch — catch up on any reviews in ~/articles that aren't yet on the cloud
for f in ~/articles/*.md; do
    ~/.hermes/scripts/upload_to_jianguo.py "$f" --commit --quiet
done
```

The reference script does dedup-by-SHA-256 on both uploads, so running the batch is safe to repeat — already-uploaded files are reported as "Skipped" with exit 0.

Why this step is **outside** the publish-to-Feishu path:

- Feishu owns the rich, formatted, comment-threaded version (the canonical artifact).
- Cloud storage owns the durable, version-controllable, script-editable markdown (the source of truth).
- The two systems fail in different ways. A Feishu outage doesn't lock the user out of their own reviews. A cloud credential rotation doesn't delete the Feishu threads.
- The same .md can later be the input for blog-post conversion, mailing-list digest, or training-data export.

**Don't** skip the local .md save even if the user only asked for cloud archive (not Feishu) — Feishu-style XML is structurally different from Markdown, and re-deriving one from the other on demand is lossy.

If the upload fails (exit code 3, 4, 5, or 6), see the troubleshooting matrix in `webdav-cloud-upload`'s SKILL.md. The most common cause for first-time use is missing `JIANGUO_*` env vars in `~/.hermes/.env`.

## Common Pitfalls

1. **Picking a link blog or news roundup.** "深度" rules these out. If the article is <3K chars of body and mostly quotes, find another.

2. **Web search backend down (SearXNG connection reset).** Don't loop on `web_search` failures — go straight to direct curl on known-good sources. See `hermes-web-search-backends`.

3. **Using `+create-folder` to create a NEW `AI-文章点评`.** It already exists. Check the sub-folder index first. If you skip this, you create a duplicate folder that the user has to clean up later.

4. **Leaving `<title>` in the content file.** CLI prepends its own `--title`, so the doc ends up with two title blocks. Strip via `re.sub(r'<title>.*?</title>\s*', '', xml, count=1, flags=re.S)`.

5. **Review reads as summary, not opinion.** "The article says X. Then Y. Then Z." → that's a summary. The user wants: "The article's strongest claim is X, and I think it's half-right because Y, but it understates Z." Pushback is required.

6. **Forgetting to update the sub-folder index.** Next session won't know this doc exists; future searches/relisting will be incomplete. Add it to `references/sub-folder-index.md` immediately after create.

7. **Review is too long.** If you can't summarize in ~3000-5000 chars of XML, you're padding. The user reads on mobile too.

8. **Title duplication in Feishu.** If two reviews share a topic prefix, append a date or sub-topic. The folder shows them in mtime order, so this is mostly cosmetic — but a duplicate title in the index makes it hard to tell which is which.

9. **Cloud archive without saving the .md first.** Step 8 archives the markdown source. If you only saved the Feishu XML and try to push "to cloud," you'll either push the XML (which renders badly outside Feishu) or you'll regenerate Markdown from the XML and lose fidelity (callout styling, embedded media, footnotes). Always save the plain `.md` to `~/articles/` BEFORE the upload step, and use that file as the upload source.

10. **Cloud upload failing because credentials were never set up.** `~/.hermes/scripts/upload_to_jianguo.py` reads `~/.hermes/.env` for `JIANGUO_BASE` / `JIANGUO_USER` / `JIANGUO_PASS`. If the user asks "archive to my cloud" and the script exits with code 2 and a "missing env var" message, you need to walk them through the app-password generation in `webdav-cloud-upload`'s SKILL.md — don't fall back to shipping a base64 secret through argv.

11. **Trying to upload without `--commit`.** The script defaults to dry-run. If the user says "推送"/"上传"/"archive it" and you forget `--commit`, the script will print a plan and exit 0 — looking successful but uploading nothing. Always check that the line includes `Verify: OK` or `Remote already exists: Skipped`, which are the only two "actually done" markers in the output.

12. **Writing the Feishu XML before saving the local `.md`.** The user has a standing preference (set 2026-06-27) for keeping a local markdown copy of every review. The save happens at Step 4b — **before** any XML is built or any Feishu write is attempted. If you only realize the local copy is needed after publishing to Feishu, you'll be stuck fetching from Feishu and re-deriving the markdown (lossy). Treat the local `.md` as the source of truth; Feishu and cloud-archive are downstream views.

13. **Storing the XML wrapper in `~/articles/`.** The file in `~/articles/` is plain Markdown — the user-facing structured text (title, sections, callouts as `> ...`, etc.). Feishu's `<callout>` / `<h2>` XML wrapping belongs only in the `docs +create --content @file.xml` payload, never in the long-term `.md` archive. If `~/articles/foo.md` starts with `<callout>` or contains `<h2>` tags, you've archived the wrapper instead of the content — the file will render poorly on any non-Feishu reader and defeats the purpose of the local archive.

14. **Generating EPUB with pandoc's default `markdown` reader.** Pandoc 3.x has a known interaction where a leading non-`#` title line in a Chinese-punctuated markdown file causes the extended markdown reader to silently drop ALL subsequent ATX headers (`#`/`##`/`###`). Symptom: `pandoc foo.md -t native` shows `Header` count = 1 (the document title only), all 6 chapter headings vanish from the EPUB's TOC. **Fix:** use `--from=markdown_strict` (or `gfm` / `commonmark`), which correctly parses every ATX header. `~/.hermes/scripts/md2epub.py` already does this — don't override it back to `markdown`. Verified pandoc 3.1.3, June 2026. Full reproduction recipe in `references/pandoc-markdown-strict-bug.md`.

## Continuity Pattern (recurring workflow)

User has asked this exact question **multiple times**. Maintain continuity between reviews:

- End each review with: "上一篇为 <previous-title>(<previous-date>)。生成时间 <today>。"
- In the first message of the next review session, briefly acknowledge the previous one if it's still fresh
- Don't blindly rotate sources — if the user liked Simon Willison's angle, look at his other recent essays before broadening

## Related

- `feishu-artemis-folder` — the publishing half: sub-folder selection, parent token rules, sub-folder-index maintenance
- `webdav-cloud-upload` — the cloud-archive half (Step 8): JianguoYun / Nextcloud / ownCloud / any WebDAV endpoint, with stdlib-only uploader at `~/.hermes/scripts/upload_to_jianguo.py`
- `arxiv` — arXiv search skill for academic sources
- `hermes-web-search-backends` — what to do when `web_search` is unreachable (SearXNG failures are common on this host)
- `china-macro-data-sourcing` — sister skill for macro/data reviews; same shape, different topic