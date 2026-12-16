#!/usr/bin/env python3
"""Read-only A06 artifact review. No raw output, extraction, uploads or provider access."""
from __future__ import annotations
import collections
import io
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile

MAX_ARCHIVE = 32 * 1024 * 1024
MAX_MEMBER = 24 * 1024 * 1024
MAX_TOTAL_DOWNLOAD = 750 * 1024 * 1024
MAX_TOTAL_READ = 2 * 1024 * 1024 * 1024
MAX_MEMBERS = 20000
MAX_ARTIFACTS = 250
TEXT_SUFFIXES = {".txt", ".log", ".json", ".jsonl", ".md", ".csv", ".yaml", ".yml", ".toml", ".ini", ".xml", ".html", ".htm", ".js", ".css", ".trace", ".network", ".stacks"}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico", ".woff", ".woff2", ".ttf", ".pdf", ".parquet", ".sqlite", ".sqlite3", ".db", ".feather", ".arrow"}
PATTERNS = {
    "private_key_header": re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----", re.I),
    "github_token": re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    "telegram_token": re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{25,}\b"),
    "bearer_value": re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{16,}", re.I),
    "credential_assignment": re.compile(r"""(?i)\b(?:api[_-]?key|password|passwd|access[_-]?token|refresh[_-]?token|bot[_-]?token|private[_-]?key|secret)["']?\s*[:=]\s*["']?[A-Za-z0-9_./:+-]{16,}"""),
    "numeric_private_identifier": re.compile(r"""(?i)\b(?:account[_-]?id|chat[_-]?id|user[_-]?id)["']?\s*[:=]\s*["']?-?\d{4,}"""),
}
CANDLE_HEADER = re.compile(r"(?im)^[^\n]{0,300}\bopen\b[^\n]{0,150}\bhigh\b[^\n]{0,150}\blow\b[^\n]{0,150}\bclose\b[^\n]{0,150}\bvolume\b")
repo = os.environ["GITHUB_REPOSITORY"]
token = os.environ["GITHUB_TOKEN"]
if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
    raise SystemExit("Invalid repository identity")
base = f"https://api.github.com/repos/{repo}"
counts = collections.Counter()
hits = collections.Counter()
read_total = 0
download_total = 0
member_total = 0

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

opener = urllib.request.build_opener(NoRedirect)

def api_request(path):
    if not path.startswith("/actions/artifacts"):
        raise ValueError("Unsupported API path")
    req = urllib.request.Request(base + path, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    return opener.open(req, timeout=45)

def download(artifact_id):
    global download_total
    try:
        with api_request(f"/actions/artifacts/{artifact_id}/zip") as response:
            blob = response.read(MAX_ARCHIVE + 1)
    except urllib.error.HTTPError as exc:
        if exc.code not in (301, 302, 303, 307, 308):
            raise
        location = exc.headers.get("Location", "")
        parsed = urllib.parse.urlsplit(location)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Unsafe archive redirect")
        # Never send GitHub Authorization to the signed artifact-storage URL.
        with urllib.request.urlopen(urllib.request.Request(location), timeout=90) as response:
            if urllib.parse.urlsplit(response.geturl()).scheme != "https":
                raise ValueError("Unsafe archive transport")
            blob = response.read(MAX_ARCHIVE + 1)
    if len(blob) > MAX_ARCHIVE or download_total + len(blob) > MAX_TOTAL_DOWNLOAD:
        raise ValueError("Archive download limit")
    download_total += len(blob)
    return blob

def scan_zip(blob, depth, local_hits, local_counts):
    global read_total, member_total
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            member_total += 1
            local_counts["members"] += 1
            if member_total > MAX_MEMBERS:
                raise ValueError("Member count limit")
            suffix = "." + info.filename.rsplit(".", 1)[-1].lower() if "." in info.filename else ""
            if suffix in BINARY_SUFFIXES:
                local_counts["binary_members_unreviewed"] += 1
                if suffix in {".parquet", ".sqlite", ".sqlite3", ".db", ".feather", ".arrow"}:
                    local_counts["data_container_members"] += 1
                continue
            if info.file_size > MAX_MEMBER or read_total + info.file_size > MAX_TOTAL_READ:
                local_counts["bounded_members_unreviewed"] += 1
                continue
            with archive.open(info) as stream:
                data = stream.read(MAX_MEMBER + 1)
            read_total += len(data)
            if len(data) > MAX_MEMBER or read_total > MAX_TOTAL_READ:
                local_counts["bounded_members_unreviewed"] += 1
                continue
            if data.startswith(b"PK\x03\x04"):
                if depth >= 1:
                    local_counts["nested_archives_unreviewed"] += 1
                else:
                    scan_zip(data, depth + 1, local_hits, local_counts)
                continue
            try:
                if b"\x00" in data[:4096]:
                    raise UnicodeError
                text = data.decode("utf-8")
            except UnicodeError:
                local_counts["binary_members_unreviewed"] += 1
                continue
            local_counts["text_members_screened"] += 1
            for rule, pattern in PATTERNS.items():
                local_hits[rule] += sum(1 for _ in pattern.finditer(text))
            if suffix == ".csv" and CANDLE_HEADER.search(text[:4096]):
                local_counts["candle_like_csv_members"] += 1

def main():
    items = []
    for page in range(1, 5):
        with api_request(f"/actions/artifacts?per_page=100&page={page}") as response:
            payload = json.load(response)
        items.extend(payload.get("artifacts", []))
        if len(items) >= payload.get("total_count", 0):
            break
    if len(items) < payload.get("total_count", 0) or len(items) > MAX_ARTIFACTS:
        print("Incomplete inventory; audit not accepted.")
        return 2
    print(f"Artifact inventory count: {len(items)}")
    for item in sorted(items, key=lambda a: a["id"]):
        aid = item["id"]
        if type(aid) is not int:
            counts["invalid_artifact_id"] += 1
            continue
        if item.get("expired"):
            counts["expired_artifacts_unreviewed"] += 1
            continue
        if item.get("size_in_bytes", MAX_ARCHIVE + 1) > MAX_ARCHIVE:
            counts["oversize_artifacts_unreviewed"] += 1
            continue
        local_hits, local_counts = collections.Counter(), collections.Counter()
        try:
            scan_zip(download(aid), 0, local_hits, local_counts)
        except Exception:
            # Exception strings may contain signed URLs or private filenames.
            print(f"Artifact {aid}: unavailable or invalid; details withheld")
            counts["failed_artifacts"] += 1
            continue
        counts["artifacts_screened"] += 1
        counts.update(local_counts)
        hits.update(local_hits)
        findings = {k: v for k, v in local_hits.items() if v}
        if findings:
            print(f"Artifact {aid}: candidate rule counts {json.dumps(findings, sort_keys=True)}")
    print(f"Artifact review counters: {json.dumps(dict(counts), sort_keys=True)}")
    print(f"Credential-pattern counts: {json.dumps({k: v for k, v in hits.items() if v}, sort_keys=True)}")
    print(f"Downloaded bytes: {download_total}; decoded/read bytes: {read_total}")
    print("Binary content, private identifiers outside supported patterns, and provider licensing remain separate review items.")
    if any(hits.values()) or any(counts[k] for k in ("failed_artifacts", "invalid_artifact_id", "expired_artifacts_unreviewed", "oversize_artifacts_unreviewed", "bounded_members_unreviewed", "nested_archives_unreviewed")):
        print("Manual candidate or coverage review required.")
        return 1
    print("No unreviewed credential-pattern candidates in screened artifact text.")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        print("Artifact audit failed; sensitive diagnostics withheld.")
        raise SystemExit(2)
