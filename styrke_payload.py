"""Provision the private STYRKE module payload at server start.

The payload is never part of this public repository. At start-up it is fetched from a
private GitHub repository at an explicitly approved commit, verified against an expected
SHA-256 and written atomically to NIV_STYRKE_FILE (outside the checkout). Any failure
leaves STYRKE unavailable (404) while the rest of the site keeps running.

Environment (set in Render, never in Git):
  NIV_STYRKE_REPO    owner/name of the private payload repository
  NIV_STYRKE_REF     full 40-character commit SHA of the approved release (no branch names)
  NIV_STYRKE_PATH    file path inside that repository (default: styrke-forklart.html)
  NIV_STYRKE_SHA256  expected SHA-256 of the file (64 hex characters)
  NIV_STYRKE_TOKEN   fine-grained token, this repository only, Contents: read-only (secret)
  NIV_STYRKE_FILE    absolute target path ending in styrke-forklart.html, outside the checkout
Rollback: set NIV_STYRKE_REF and NIV_STYRKE_SHA256 to an earlier approved release and restart.
"""
import hashlib
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.github.com/repos/{repo}/contents/{path}?ref={ref}"
MAX_BYTES = 60 * 1024 * 1024
TIMEOUT_S = 60


def _log(msg):
    print("styrke-payload: " + msg, file=sys.stderr, flush=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def settings(env=None):
    env = os.environ if env is None else env
    return {
        "repo": env.get("NIV_STYRKE_REPO", "").strip(),
        "ref": env.get("NIV_STYRKE_REF", "").strip().lower(),
        "path": env.get("NIV_STYRKE_PATH", "styrke-forklart.html").strip(),
        "sha256": env.get("NIV_STYRKE_SHA256", "").strip().lower(),
        "token": env.get("NIV_STYRKE_TOKEN", "").strip(),
        "file": env.get("NIV_STYRKE_FILE", "").strip(),
    }


def _valid(cfg, root):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", cfg["repo"]):
        return "NIV_STYRKE_REPO must be owner/name"
    if not re.fullmatch(r"[0-9a-f]{40}", cfg["ref"]):
        return "NIV_STYRKE_REF must be a full 40-character commit SHA"
    if not re.fullmatch(r"[0-9a-f]{64}", cfg["sha256"]):
        return "NIV_STYRKE_SHA256 must be 64 hex characters"
    if not re.fullmatch(r"[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*", cfg["path"]) or ".." in cfg["path"].split("/"):
        return "NIV_STYRKE_PATH is not a safe relative path"
    target = Path(cfg["file"])
    if not target.is_absolute() or target.name != "styrke-forklart.html":
        return "NIV_STYRKE_FILE must be an absolute path ending in styrke-forklart.html"
    if root is not None and (Path(root).resolve() == target.parent.resolve() or Path(root).resolve() in target.parent.resolve().parents):
        return "NIV_STYRKE_FILE must be outside the public checkout"
    if not cfg["token"]:
        return "NIV_STYRKE_TOKEN is not set"
    return None


def provision(env=None, root=None, opener=None):
    """Return True if a verified payload is in place at NIV_STYRKE_FILE, else False. Never raises."""
    try:
        cfg = settings(env)
        if not cfg["repo"]:
            return False  # private payload not configured; route stays disabled unless an independently verified file is provided
        problem = _valid(cfg, root)
        if problem:
            _log("not provisioned: " + problem)
            return False
        target = Path(cfg["file"])
        if target.is_file() and sha256_file(target) == cfg["sha256"]:
            _log(f"payload already in place and verified (sha256 {cfg['sha256'][:12]}, ref {cfg['ref'][:12]})")
            return True
        req = urllib.request.Request(
            API.format(repo=cfg["repo"], path=cfg["path"], ref=cfg["ref"]),
            headers={"Authorization": "Bearer " + cfg["token"],
                     "Accept": "application/vnd.github.raw+json",
                     "X-GitHub-Api-Version": "2022-11-28",
                     "User-Agent": "niv-render-private"})
        open_url = opener or urllib.request.urlopen
        try:
            with open_url(req, timeout=TIMEOUT_S) as resp:
                data = resp.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as e:
            _log(f"download failed: HTTP {e.code}")
            return False
        except Exception as e:  # network, TLS, timeout
            _log(f"download failed: {type(e).__name__}")
            return False
        if len(data) > MAX_BYTES:
            _log("download rejected: payload too large")
            return False
        digest = hashlib.sha256(data).hexdigest()
        if digest != cfg["sha256"]:
            _log(f"download rejected: SHA-256 mismatch (got {digest[:12]}, expected {cfg['sha256'][:12]})")
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".styrke-", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o600)
            os.replace(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        _log(f"payload provisioned and verified (sha256 {digest[:12]}, ref {cfg['ref'][:12]}, {len(data)} bytes)")
        return True
    except Exception as e:  # never break site start-up
        _log(f"not provisioned: unexpected {type(e).__name__}")
        return False
