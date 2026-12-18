"""A07 combined-integration CI hardening regression (A06 SEC-005/SEC-007/SEC-013).

Every workflow in the combined branch, inherited or new, must use immutable
action pins, non-persisted checkout credentials, explicit read-only token
permissions, no secrets and no privileged triggers. The legacy VPS workflow
must remain the exact approved fail-closed quarantine blob.
"""
import hashlib
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.y*ml"))
QUARANTINE = ROOT / ".github" / "workflows" / "run-trade-experiment.yml"
QUARANTINE_BLOB = "380ef46d626e131233794e4c02a27ac4f20bd6e5"
UNSAFE_ORIGINAL_BLOB = "d446fba4fc684ec3ef98c4859c86c75828fef435"


def git_blob(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def load(path):
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    # PyYAML parses the bare key `on` as boolean True.
    doc["on"] = doc.pop(True, doc.get("on"))
    return doc


def steps(doc):
    for job in (doc.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            yield job, step


def test_workflow_inventory_is_nonempty():
    assert len(WORKFLOWS) >= 18


def test_legacy_vps_workflow_is_exact_quarantine_blob():
    data = QUARANTINE.read_bytes().replace(b"\r\n", b"\n")
    assert git_blob(data) == QUARANTINE_BLOB
    assert git_blob(data) != UNSAFE_ORIGINAL_BLOB


def test_no_workflow_reintroduces_remote_collection():
    pattern = re.compile(r"\b(ssh|scp|rsync|ssh-keyscan|known_hosts|sshpass)\b", re.I)
    for path in WORKFLOWS:
        if path == QUARANTINE:
            continue
        assert not pattern.search(path.read_text(encoding="utf-8")), path.name


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_actions_are_pinned_to_immutable_commits(path):
    for _, step in steps(load(path)):
        uses = step.get("uses")
        if uses is None or uses.startswith("./"):
            continue
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", uses), f"{path.name}: {uses}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_checkout_never_persists_credentials(path):
    for _, step in steps(load(path)):
        if str(step.get("uses", "")).startswith("actions/checkout@"):
            assert (step.get("with") or {}).get("persist-credentials") is False, path.name


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_least_privilege_and_no_secrets_or_privileged_triggers(path):
    text = path.read_text(encoding="utf-8")
    doc = load(path)
    assert doc.get("permissions") == {"contents": "read"}, path.name
    for name, job in (doc.get("jobs") or {}).items():
        perms = job.get("permissions")
        assert perms is None or all(v in ("read", "none") for v in perms.values()), (path.name, name)
    assert "secrets." not in text, path.name
    triggers = doc["on"] if isinstance(doc["on"], (dict, list)) else [doc["on"]]
    assert not {"pull_request_target", "workflow_run"} & set(triggers), path.name


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_credentialed_git_network_commands(path):
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"\bgit\s+(fetch|push|pull|clone)\b", text), path.name
