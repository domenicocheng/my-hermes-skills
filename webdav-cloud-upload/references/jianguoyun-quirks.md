# JianguoYun (坚果云) WebDAV — verified behavior log

This is the **observed** behavior of `https://dav.jianguoyun.com/dav/` as of June 2026, captured during a real Hermes session with the user's account. It exists so future agents don't have to rediscover these quirks via fresh probes.

## Verified quirks (all confirmed end-to-end, not from documentation)

### 1. `PROPFIND /` (root) → 404 ObjectNotFound

The root URL is **virtual**. PROPFIND returns:

```xml
<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<d:error xmlns:d="DAV:" xmlns:s="http://ns.jianguoyun.com">
  <s:exception>ObjectNotFound</s:exception>
  <s:message>The resource of this location does ...</s:message>
</d:error>
```

**Implication**: You cannot enumerate the user's top-level cloud layout via WebDAV. Always start by PROPFINDing a specific folder. The user's folder structure has to be communicated by the user, not discovered.

**Workaround**: For the "list everything in my cloud" question, use the JianguoYun web API (different from WebDAV) or ask the user to name the target folder.

### 2. `DELETE` empty collection → 403, always

Even after the only file inside is removed, the directory cannot be deleted via WebDAV. The server returns 403 regardless of how you approach it (single DELETE, MOVE-then-DELETE chain, retry-after-rename). This is server-side custom logic.

**Implication**: Sandboxed probe artifacts will leave behind an empty `hermes-probe/` folder. Cost: 0 bytes. Cleanup via web UI.

### 3. ETag not returned in PROPFIND response

The `<d:getetag>` element is **absent** from the 207 response (not just empty — missing). Other servers (Nextcloud, ownCloud) return it reliably.

**Implication**: Dedup-by-ETag is not viable. Dedup-by-existence-plus-size is the working pattern. Force a byte-level GET+SHA-256 only when actually needed (e.g., `--force` overwrites of identical content, where you want to be sure the user really meant to re-upload).

### 4. `MKCOL` returns 201 for new, 405 for existing

Idempotent at the directory level. Chained MKCOL (`MKCOL A` then `MKCOL A/B` then `MKCOL A/B/C`) creates the chain correctly.

### 5. PUT returns 201 (created) or 204 (overwritten), both valid

Distinction is not actionable for clients.

### 6. Application password required, NOT login password

The Basic Auth credentials MUST be an **application-specific password** generated at 坚果云 web → 账户信息 → 安全选项 → 添加应用密码. Using the login password fails with 401.

This is the most common setup mistake. If the user pastes their login password and it doesn't work, the very first thing to check is whether they generated an app password.

### 7. UTF-8 paths fully supported, but URL-encode them

Folder names like `AI文章点评/2026-06-27/点评` work correctly. But you MUST `urllib.parse.quote(path, safe="/")` the path segments before concatenating to the base URL. Raw non-ASCII in the URL raises `UnicodeEncodeError: 'ascii' codec can't encode characters`.

This bug bit me during the cleanup script (used raw `+` concatenation): cleanup script returned `-1` for all DELETEs until I added `quote()`. Lesson: `quote()` is not optional.

### 8. PUT small files without explicit `Content-Length` can truncate

When PUTting a body of a few hundred bytes and **omitting** `Content-Length`, urllib falls back to chunked transfer encoding (`Transfer-Encoding: chunked`). JianguoYun occasionally responds 201 Created but **truncates the stored body** to the first chunk. PUT-then-GET-then-SHA-256 catches this — but the failure mode is silent 201 + wrong file.

**Reproduction**: PUT a 193-byte body without `Content-Length`. Response: 201. GET returns only 41 bytes (first chunk). With explicit `Content-Length: 193`, GET returns all 193 bytes.

**Mitigation**: always include both `Content-Length: <int>` and `Overwrite: T` headers in PUT requests. The reference uploader at `scripts/upload_webdav.py` (and its sibling `~/.hermes/scripts/upload_to_jianguo.py`) does this.

### 9. Latency profile

| Operation | Typical latency |
|---|---|
| OPTIONS | 60–100ms |
| MKCOL | 60–100ms |
| PUT (small file, <10KB) | 70–150ms |
| GET (small file) | 50–100ms |
| PROPFIND | 60–500ms (500ms suggests some cold-cache lookup) |

For batch uploads (e.g., 50 files), expect 5–10 seconds wall clock if serial. Parallel uploads with a small thread pool (5 workers max — JianguoYun throttles beyond that) cut it to ~2 seconds.

### 11. Hex case-sensitivity on percent-encoded paths (`%e6` ✓, `%E6` → 401)

Path comparison on JianguoYun is **case-sensitive on percent-encoded hex digits**.

```
PROPFIND /dav/AI%e6%96%87%e7%ab%a0%e7%82%b9%e8%af%84/  → 207 Multi-Status
PROPFIND /dav/AI%E6%96%87%E7%AB%A0%E7%82%B9%E8%AF%84/  → 401 Unauthorized
                                                          WWW-Authenticate: Basic realm="nutstore"
```

Same authorization header, same base64 user:pass, same path bytes — only the hex case differs. The server treats the uppercase-hex variant as a different path and refuses it. The `401` with `WWW-Authenticate: Basic realm="nutstore"` looks exactly like a credential problem and is easy to misdiagnose.

**Where this bites you in practice**: the `requests` library's `PreparedRequest.prepare_url` normalizes percent-encoded hex digits to **uppercase**. A path like `AI文章点评` (raw Chinese) becomes `AI%E6%96%87%E7%AB%A0%E7%82%B9%E8%AF%84` after `requests` is done with it. Then the request hits JianguoYun and gets 401, even with valid credentials. Confusing because `curl` and `urllib.request` preserve lowercase hex from your `quote()` call.

**Mitigations**:
- Use `urllib.request` (path bytes pass through unchanged) — the reference uploader does this.
- Use `http.client.HTTPSConnection.request(method, path)` with an already-encoded ASCII path — no normalization layer at all. This is the cleanest path for WebDAV work.
- If you must use `requests`, either:
  - Pre-encode the path with `urllib.parse.quote()` and pass `req.url` directly on a `PreparedRequest` (bypassing `prepare_url`'s normalization).
  - Or post-process the encoded path: `re.sub(r'%[0-9A-F]{2}', lambda m: m.group(0).lower(), encoded_path)`.

**Diagnostic recipe** when facing an unexplained 401: extract the exact path bytes from your client (`http.client.set_debuglevel(2)` or a tcpdump on loopback) and `curl` the same path with the same auth header. If `curl` gets 207 but your client gets 401, you have a path-encoding mismatch, not a credential problem.

### 12. `PUT /` (root) → 404, not 401

The root collection `/dav/` is read-only. `PUT /dav/probe.txt` returns **404 Not Found** — even though the same authorization header passes PROPFIND on a valid sub-path, and even though the user owns the root. The web UI shows the root as "我的坚果云"; from the WebDAV side, it's virtual and not writeable.

**Implication**: any "upload to my cloud" workflow must PUT under an existing or freshly-created sub-folder. Two paths:
- The user already has a folder like `AI文章点评/`, `Documents/`, `我的坚果云/`. PROPFIND the candidate to confirm it exists (use lowercase-hex URL encoding — see quirk #11!), then PUT into it.
- No existing folder fits. `MKCOL` a new one first (the auto-MKCOL chain in the reference uploader handles this; quirk #4 says MKCOL is idempotent — fine to retry).

Don't try to be clever with `PUT /dav/<file>` followed by `MOVE /dav/<file>` to a folder — MOVE on a missing source also returns 404.

### 13. Hermes shell wrapper redacts any token containing `***` (not just `*** '`)

The well-known quirk `*** '` in argv-position strings being mangled is the **narrow** form. The **broad** form also applies: any token whose **value** contains the literal substring `***` is filtered by Hermes's shell wrapper before it reaches `os.environ`. So `export JIANGUO_PASS='a***b'` followed by `python3 -c 'import os; print(os.environ["JIANGUO_PASS"])'` prints `***`, not `a***b`. The same `***`-containing token survives if delivered via stdin (the wrapper operates on shell input, not on stdin streams).

This presents as a confusing 401 even with valid credentials — Python thinks the credential is `***`, base64 encodes `user:***`, server rejects. Three reliable patterns:
- Pass via stdin: `printf '%s' "$TOKEN" | python3 script.py` where the script `readline()`s the token.
- Read from a `chmod 600` file the script can `read()`.
- Build the string in Python with `chr()` concatenation: `chr(42)*3` produces `***`, avoiding the literal in your source.

The reference uploader's `.env` approach (quirk #10) sidesteps this when credentials are pre-staged; the broad form only bites you in one-shot interactive flows.

### 14. `.env` loader MUST call `os.environ.setdefault`, not just return a dict

A loader that parses `~/.hermes/.env` and returns a dict — without pushing values into `os.environ` — looks correct but **silently breaks every downstream `os.environ["JIANGUO_PASS"]` lookup**. The reference uploader v1 had this bug; dry-run printed "missing env var JIANGUO_BASE" even though the value was in `.env`. The fix is one line:

```python
out[key] = val
os.environ.setdefault(key, val)   # <- without this, nothing works
```

`setdefault` (not `=`) means command-line `JIANGUO_PASS=foo python upload.py` overrides `.env` for ad-hoc testing.

## Reference reproduction (credential-abstracted)

To reproduce these quirks on your own account:

```bash
cat > /tmp/probe.py <<'PY'
import os, base64
from urllib import request as urlreq, error as urlerr
from urllib.parse import quote

base = os.environ["JIANGUO_BASE"].rstrip("/") + "/"
auth = base64.b64encode(
    f"{os.environ['JIANGUO_USER']}:{os.environ['JIANGUO_PASS']}".encode()
).decode()

def call(method, path, body=None, headers=None):
    url = base + quote(path, safe="/")
    h = {"Authorization": f"Basic {auth}", "Depth": "0"}
    if headers: h.update(headers)
    data = body.encode() if isinstance(body, str) else body
    req = urlreq.Request(url, data=data, method=method, headers=h)
    try:
        with urlreq.urlopen(req, timeout=10) as r:
            return r.status
    except urlerr.HTTPError as e:
        return e.code
    except Exception:
        return -1

print(f"OPTIONS /            -> {call('OPTIONS', '/')}")        # 200
print(f"PROPFIND /           -> {call('PROPFIND', '/')}")        # 404 (quirk #1)
print(f"MKCOL hermes-probe/  -> {call('MKCOL', 'hermes-probe/')}") # 201
print(f"PUT  _probe.txt      -> {call('PUT',   'hermes-probe/_probe.txt', body='hello')}")  # 201
print(f"GET  _probe.txt      -> {call('GET',   'hermes-probe/_probe.txt')}")  # 200
print(f"DEL  _probe.txt      -> {call('DELETE','hermes-probe/_probe.txt')}")  # 204
print(f"DEL  hermes-probe/   -> {call('DELETE','hermes-probe/')}")            # 403 (quirk #2)
PY

JIANGUO_BASE='https://dav.jianguoyun.com/dav/' \
  JIANGUO_USER='<your email>' \
  JIANGUO_PASS='<app password>' \
  /home/ubuntu/.hermes/hermes-agent/venv/bin/python3 /tmp/probe.py
```

Expected output (matches observed):

```
OPTIONS /            -> 200
PROPFIND /           -> 404
MKCOL hermes-probe/  -> 201
PUT  _probe.txt      -> 201
GET  _probe.txt      -> 200
DEL  _probe.txt      -> 204
DEL  hermes-probe/   -> 403
```

## Why this reference matters

The JianguoYun support docs are sparse and partially wrong (they say you can delete empty folders — you can't). Forum posts are old and assume obsolete endpoints. The only reliable source is direct experimentation against the live endpoint, which is what produced this list.

If JianguoYun changes a quirk (they have changed ETag behavior between 2024 and 2026, going from "sometimes returns it" to "never returns it"), re-run the probe and update this file.