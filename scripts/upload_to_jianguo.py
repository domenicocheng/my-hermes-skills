#!/usr/bin/env python3
"""Upload a file to JianguoYun (Nutstore) via WebDAV.

Pure stdlib. Reads credentials from ~/.hermes/.env or environment variables:
    JIANGUO_BASE  e.g. https://dav.jianguoyun.com/dav/
    JIANGUO_USER  account email
    JIANGUO_PASS  application-specific password (NOT your login password)

Usage:
    upload_to_jianguo.py LOCAL_PATH [--to REMOTE_DIR] [--name NAME]
                              [--commit] [--force] [--quiet]
                              [--epub {auto,on,off}]

Examples:
    upload_to_jianguo.py article.md
        # dry-run; shows what would happen; exits 0 if path is valid.
    upload_to_jianguo.py article.md --commit
        # actually upload to /AI文章点评/article.md
    upload_to_jianguo.py notes.md --to AI文章点评/2026-06-27 --commit
        # upload into a dated subfolder, auto-created if missing
    upload_to_jianguo.py article.md --commit --force
        # upload even if a file with same name+content exists
    upload_to_jianguo.py article.md --commit --epub off
        # upload ONLY the .md (skip EPUB generation for non-article files)

EPUB side-product (default ON for .md inputs, since 2026-06-27 per user
preference — see "Standing rule: every review also gets an EPUB"). The .md
is uploaded to the requested directory; the .epub is uploaded to a sibling
subdirectory named "<REMOTE_DIR>-epub/" by default, so the markdown and
the reader-friendly version don't pollute each other's listings.

Override the EPUB target dir via --epub-to, or skip EPUB generation
entirely with --epub off.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib import request as urlreq, error as urlerr
from urllib.parse import quote


# ---------- config ----------

ENV_FILE = Path.home() / ".hermes" / ".env"
DEFAULT_REMOTE_DIR = "AI文章点评"
CHUNK = 64 * 1024  # streaming read


# ---------- .env loader (no shell, no dotenv dep) ----------

def load_env() -> dict[str, str]:
    """Read ~/.hermes/.env and merge into os.environ (only keys that aren't set).

    Existing os.environ values win — so a one-off `JIANGUO_PASS=foo python
    upload.py ...` on the command line overrides whatever's in .env, which
    is what you want for ad-hoc testing.
    """
    if not ENV_FILE.exists():
        return {}
    out = {}
    for raw in ENV_FILE.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([A-Z_][A-Z0-9_]*)=(.*)$", line)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        # strip surrounding quotes if present
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        out[key] = val
        # Mirror into os.environ only if not already set there
        os.environ.setdefault(key, val)
    return out


# ---------- WebDAV client ----------

class JianguoClient:
    def __init__(self, base: str, user: str, password: str):
        self.base = base.rstrip("/") + "/"
        self.auth_header = "Basic " + base64.b64encode(
            f"{user}:{password}".encode("utf-8")
        ).decode("ascii")
        self.user_agent = "hermes-upload/1.0"

    # ---- low-level ----
    def _request(self, method: str, path: str, *, body=None, headers=None,
                 timeout: float = 30.0) -> tuple[int, dict, bytes]:
        url = self.base + quote(path, safe="/")
        h = {
            "Authorization": self.auth_header,
            "User-Agent": self.user_agent,
        }
        if headers:
            h.update(headers)
        data = None
        if body is not None:
            if isinstance(body, str):
                data = body.encode("utf-8")
            else:
                data = body  # bytes
        req = urlreq.Request(url, data=data, method=method, headers=h)
        try:
            with urlreq.urlopen(req, timeout=timeout) as r:
                return r.status, dict(r.headers), r.read()
        except urlerr.HTTPError as e:
            return e.code, dict(e.headers), e.read()
        except Exception as e:  # network / DNS / SSL
            raise RuntimeError(f"{method} {path} -> network error: {e}") from e

    # ---- high-level ----
    def ensure_collection(self, path: str) -> tuple[int, str]:
        """Create a directory (and any missing parents). Returns (final_status, message)."""
        # Normalize: strip trailing slashes, split into segments
        path = path.strip("/")
        if not path:
            return 200, "root (skipped)"
        segments = path.split("/")
        cumulative = ""
        last_status, last_msg = 200, "ok"
        for i, seg in enumerate(segments):
            cumulative = f"{cumulative}/{seg}" if cumulative else seg
            status, _, _ = self._request("MKCOL", cumulative)
            if status == 201:
                last_status, last_msg = 201, f"created /{cumulative}"
            elif status == 405:
                last_status, last_msg = 405, f"/{cumulative} already exists"
            elif status == 301:
                last_status, last_msg = 301, f"/{cumulative} redirected (likely parent missing)"
            else:
                return status, f"failed at /{cumulative} -> HTTP {status}"
        return last_status, last_msg

    def stat(self, path: str) -> dict | None:
        """Return resource info if it exists, else None."""
        s, _, b = self._request("PROPFIND", path,
            headers={"Depth": "0"},
            body='<?xml version="1.0"?><d:propfind xmlns:d="DAV:">'
                 '<d:prop><d:getcontentlength/><d:getetag/></d:prop></d:propfind>')
        if s == 404 or s == 403:
            return None
        if s != 207:
            return None
        try:
            root = ET.fromstring(b)
            ns = {"d": "DAV:"}
            length = root.find(".//d:getcontentlength", ns)
            etag = root.find(".//d:getetag", ns)
            return {
                "size": int(length.text) if length is not None and length.text else None,
                "etag": (etag.text or "").strip('"') if etag is not None and etag.text else None,
            }
        except ET.ParseError:
            return None

    def get_bytes(self, path: str) -> tuple[int, bytes]:
        s, _, b = self._request("GET", path)
        return s, b

    def put_bytes(self, path: str, data: bytes, content_type: str) -> int:
        s, _, _ = self._request("PUT", path, body=data, headers={
            "Content-Type": content_type,
            "Content-Length": str(len(data)),
            "Overwrite": "T",
        })
        return s

    def delete(self, path: str) -> int:
        s, _, _ = self._request("DELETE", path)
        return s


# ---------- helpers ----------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def sniff_content_type(path: Path) -> str:
    mime, _ = mimetypes.guess_type(str(path))
    # Override for common text formats that mimetypes doesn't always know
    suffix = path.suffix.lower()
    if suffix == ".md":
        return "text/markdown; charset=utf-8"
    if suffix in (".txt", ".csv", ".log"):
        return f"{mime or 'text/plain'}; charset=utf-8"
    return mime or "application/octet-stream"


def human_size(n: int | None) -> str:
    if n is None:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f}{unit}" if unit != "B" else f"{n}B"
        n /= 1024
    return f"{n:.1f}TB"


# ---------- main ----------

def upload_one(local: Path, remote_dir: str, remote_name: str,
               client: "JianguoClient", *, commit: bool, force: bool,
               log) -> int:
    """Run the full upload pipeline for one file.

    Returns the script exit code:
      0  success / dry-run complete / dedup-skipped
      3  remote directory creation failed
      4  PUT failed
      5  verify-GET failed
      6  byte-level content mismatch
    """
    remote_dir = remote_dir.strip("/")
    remote_path = f"{remote_dir}/{remote_name}"

    if not commit:
        size = local.stat().st_size
        digest = sha256_file(local)
        ctype = sniff_content_type(local)
        log(f"Local:  {local}")
        log(f"        size={human_size(size)}  sha256={digest[:12]}...  type={ctype}")
        log(f"Remote: /{remote_path}")
        log("\n[dry-run] nothing uploaded. re-run with --commit to upload for real.")
        return 0

    # Ensure remote directory exists
    t0 = time.monotonic()
    mk_status, mk_msg = client.ensure_collection(remote_dir)
    log(f"Ensure dir: {mk_msg} ({mk_status})")
    if mk_status not in (200, 201, 405, 301):
        print(f"error: failed to ensure remote directory: {mk_msg}", file=sys.stderr)
        return 3

    # Dedup check
    info = client.stat(remote_path)
    if info is not None and not force:
        size_str = human_size(info['size'])
        etag_str = f" etag={info['etag']!r}" if info.get('etag') else ""
        log(f"Remote already exists: size={size_str}{etag_str}")
        log("Skipped (use --force to overwrite).")
        return 0
    if info is not None and force:
        log(f"Remote exists (size={human_size(info['size'])}); --force set, will overwrite.")

    # Upload
    size = local.stat().st_size
    digest = sha256_file(local)
    ctype = sniff_content_type(local)
    with local.open("rb") as f:
        data = f.read()
    t1 = time.monotonic()
    put_status = client.put_bytes(remote_path, data, ctype)
    upload_ms = (time.monotonic() - t1) * 1000
    if put_status not in (200, 201, 204):
        print(f"error: PUT failed with HTTP {put_status}", file=sys.stderr)
        return 4
    log(f"PUT: HTTP {put_status} ({upload_ms:.0f}ms, {human_size(size)})")

    # Verify
    gs, got = client.get_bytes(remote_path)
    if gs != 200:
        print(f"error: verification GET failed with HTTP {gs}", file=sys.stderr)
        return 5
    got_digest = hashlib.sha256(got).hexdigest()
    total_ms = (time.monotonic() - t0) * 1000
    if got_digest != digest:
        print(f"error: content mismatch! local={digest} remote={got_digest}", file=sys.stderr)
        return 6
    log(f"Verify: OK (sha256 matches, total {total_ms:.0f}ms)")
    log(f"Done. https://www.jianguoyun.com/p/{remote_dir.replace('/', ' ')}")
    return 0


def generate_epub(md_path: Path, quiet: bool = False) -> tuple[Path | None, int]:
    """Invoke md2epub.py on `md_path`. Returns (epub_path_or_None, exit_code).

    Resolves md2epub.py from one of:
      - $MD2EPUB_PATH env var (override for testing)
      - ~/.hermes/scripts/md2epub.py (canonical install location)

    The epub is written alongside the .md (same stem, .epub suffix).
    """
    md2epub = os.environ.get("MD2EPUB_PATH") or os.path.expanduser(
        "~/.hermes/scripts/md2epub.py"
    )
    md2epub = Path(md2epub)
    if not md2epub.exists():
        print(f"warn: md2epub.py not found at {md2epub}; "
              f"skipping EPUB generation", file=sys.stderr)
        return None, 0

    cmd = ["python3", str(md2epub), str(md_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        print(f"warn: md2epub.py failed for {md_path}:\n{proc.stderr}",
              file=sys.stderr)
        return None, proc.returncode

    expected_epub = md_path.with_suffix(".epub")
    if not expected_epub.exists():
        print(f"warn: md2epub.py exited 0 but {expected_epub} not found",
              file=sys.stderr)
        return None, 1
    if not quiet:
        # md2epub.py already prints "OK ..."; only echo on failure paths.
        pass
    return expected_epub, 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Upload a file to JianguoYun WebDAV")
    ap.add_argument("local", help="path to local file")
    ap.add_argument("--to", default=DEFAULT_REMOTE_DIR,
                    help=f"remote directory (default: {DEFAULT_REMOTE_DIR})")
    ap.add_argument("--name", default=None,
                    help="remote filename (default: same as local)")
    ap.add_argument("--commit", action="store_true",
                    help="actually upload (default is dry-run)")
    ap.add_argument("--force", action="store_true",
                    help="upload even if remote already has the same content")
    ap.add_argument("--quiet", action="store_true",
                    help="suppress non-error output")
    ap.add_argument("--epub", choices=["auto", "on", "off"], default="auto",
                    help="generate an EPUB side-product for .md inputs "
                         "(default auto: ON for .md, OFF otherwise). "
                         "Uploads the .epub to <remote_dir>-epub/ by default.")
    ap.add_argument("--epub-to", default=None,
                    help="override the EPUB target directory (default: "
                         "<remote_dir>-epub/, e.g. 'AI文章点评-epub'). "
                         "Ignored when --epub off.")
    args = ap.parse_args()

    log = (lambda *a, **k: None) if args.quiet else print

    # Load credentials
    load_env()
    try:
        base = os.environ["JIANGUO_BASE"]
        user = os.environ["JIANGUO_USER"]
        pw   = os.environ["JIANGUO_PASS"]
    except KeyError as e:
        print(f"error: missing env var {e.args[0]}; set it in ~/.hermes/.env or export it",
              file=sys.stderr)
        return 2

    # Validate local file
    local = Path(args.local).expanduser().resolve()
    if not local.exists():
        print(f"error: local file not found: {local}", file=sys.stderr)
        return 2
    if not local.is_file():
        print(f"error: not a regular file: {local}", file=sys.stderr)
        return 2

    # Decide whether EPUB side-product is wanted
    want_epub = (
        args.epub == "on"
        or (args.epub == "auto" and local.suffix.lower() == ".md")
    )

    client = JianguoClient(base, user, pw)
    remote_name = args.name or local.name
    remote_dir = args.to.strip("/")

    # ----- upload the .md itself -----
    rc = upload_one(local, remote_dir, remote_name, client,
                    commit=args.commit, force=args.force, log=log)
    if rc != 0:
        return rc

    # ----- maybe also upload an EPUB side-product -----
    if not want_epub:
        return 0

    if not shutil.which("pandoc"):
        print("warn: --epub requested but pandoc not on PATH; "
              "install with `sudo apt-get install pandoc`. Skipping EPUB.",
              file=sys.stderr)
        return 0

    log("\n[EPUB] generating reader-friendly version...")
    epub_path, epub_rc = generate_epub(local, quiet=args.quiet)
    if epub_path is None:
        # md2epub failed; the .md upload already succeeded, so don't fail the
        # overall command — surface the warning and exit 0.
        return 0 if epub_rc == 0 else 0

    epub_remote_dir = args.epub_to or (remote_dir.rstrip("/") + "-epub")
    log(f"\n[EPUB] uploading {epub_path.name} → /{epub_remote_dir}/")
    epub_rc = upload_one(epub_path, epub_remote_dir, epub_path.name, client,
                         commit=args.commit, force=args.force, log=log)
    return epub_rc


if __name__ == "__main__":
    sys.exit(main())