# My Hermes Skills

Personal skill pack for OpenClaw / Hermes Agent. Each skill is in its own
directory; sibling `scripts/` contains the Python helpers referenced from
the skill bodies.

## Skills

- **`webdav-cloud-upload/`** — Upload files to a WebDAV-compatible cloud
  storage service (JianguoYun / Nextcloud / ownCloud / Synology NAS).
  Includes a stdlib-only reference uploader at `scripts/upload_to_jianguo.py`.
- **`ai-article-review-and-publish/`** — End-to-end workflow for finding,
  reading, reviewing, and publishing a recent AI article. Uses
  `scripts/md2epub.py` (pandoc) and `scripts/upload_to_jianguo.py`
  (WebDAV) — both ship in this repo.

## Install (OpenClaw / Hermes side)

```bash
# One-time: add this repo as a skill tap
hermes skills tap add domenicocheng/my-hermes-skills

# Install each skill (use --force because both skills touch ~/.hermes/.env
# and Hermes' static scanner flags that as "exfiltration" — false positive,
# they only read the user's own WebDAV credentials)
hermes skills install domenicocheng/my-hermes-skills/webdav-cloud-upload --force
hermes skills install domenicocheng/my-hermes-skills/ai-article-review-and-publish --force

# Copy the helper scripts to the canonical install location
mkdir -p ~/.hermes/scripts
cp scripts/upload_to_jianguo.py ~/.hermes/scripts/
cp scripts/md2epub.py ~/.hermes/scripts/
chmod +x ~/.hermes/scripts/*.py
```

## WebDAV credentials

The `webdav-cloud-upload` skill reads credentials from `~/.hermes/.env`:

```
JIANGUO_BASE=https://dav.jianguoyun.com/dav/
JIANGUO_USER=user@example.com
JIANGUO_PASS=<app-password-from-web-ui>
```

Generate an app-specific password at
`https://www.jianguoyun.com/dashboard#/account/security` — NOT your login
password. See the skill's Step 2 for full detail.
