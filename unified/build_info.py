"""Identity of the code this process is running, captured once at startup."""
from __future__ import annotations

import hashlib
import subprocess
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.3.0-phase3"
SOURCE_DIRS = ("unified", "standalone", "standalone_mvp3", "src", "config", "examples")
SUFFIXES = {".py", ".html", ".js", ".css", ".yaml", ".sql"}


def _git(*args):
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                             timeout=10, stdin=subprocess.DEVNULL)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def fingerprint():
    """Hash of the application files, so edited-but-uncommitted code also differs."""
    digest = hashlib.sha256()
    for name in SOURCE_DIRS:
        for path in sorted((ROOT / name).rglob("*")):
            if path.suffix in SUFFIXES and path.is_file():
                digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
                digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()[:12]


@lru_cache(maxsize=1)
def build_info():
    commit = _git("rev-parse", "--short=8", "HEAD")
    changed = _git("status", "--porcelain", "--untracked-files=no")
    return dict(version=VERSION, commit=commit or "unknown", modified=bool(changed),
                fingerprint=fingerprint())


def describe(build):
    return (f"v{build.get('version', '?')}, commit {build.get('commit', 'unknown')}"
            + (" (modified)" if build.get("modified") else ""))
