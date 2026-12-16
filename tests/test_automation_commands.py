import json

import pytest

from scripts.automation.parse_run_request import load_request, normalize_experiment


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1", "EXP-001"),
        ("exp1", "EXP-001"),
        ("EXP-001", "EXP-001"),
        ("exp_21", "EXP-021"),
        (999, "EXP-999"),
    ],
)
def test_normalize_experiment(raw, expected):
    assert normalize_experiment(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "EXP-000", "EXP-1000", "EXP-1; rm -rf /", "../EXP-001", "one"],
)
def test_normalize_experiment_rejects_unsafe_values(raw):
    with pytest.raises(ValueError):
        normalize_experiment(raw)


def test_load_request_accepts_only_explicit_run(tmp_path):
    request = tmp_path / "request.json"
    request.write_text(
        json.dumps(
            {
                "action": "run",
                "experiment": "exp7",
                "request_id": "EXP-007-r02",
                "requested_by": "chatgpt",
            }
        ),
        encoding="utf-8",
    )

    parsed = load_request(request)

    assert parsed["action"] == "run"
    assert parsed["experiment"] == "EXP-007"
    assert parsed["request_id"] == "EXP-007-r02"


def test_load_request_rejects_non_run_action(tmp_path):
    request = tmp_path / "request.json"
    request.write_text(
        json.dumps(
            {
                "action": "prepare",
                "experiment": "EXP-001",
                "request_id": "EXP-001-r01",
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="exactly 'run'"):
        load_request(request)


def test_load_request_rejects_shell_like_request_id(tmp_path):
    request = tmp_path / "request.json"
    request.write_text(
        json.dumps(
            {
                "action": "run",
                "experiment": "EXP-001",
                "request_id": "x;touch-pwned",
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="request_id"):
        load_request(request)


@pytest.mark.parametrize("request_id", [".", "..", ".hidden", "../outside", "a/b", "a\\b", "a\nline", "a" * 101])
def test_unsafe_request_ids_are_rejected_by_both_boundaries(tmp_path, request_id):
    from scripts.automation.execute_run_request import create_run_dir
    request = tmp_path / "request.json"
    request.write_text(json.dumps({"action": "run", "experiment": "1", "request_id": request_id}), encoding="utf-8")
    with pytest.raises(ValueError, match="request_id"):
        load_request(request)
    with pytest.raises(ValueError, match="Invalid request ID"):
        create_run_dir(tmp_path, request_id)
    assert not (tmp_path / ".automation-runs").exists()


def test_run_directory_is_new_and_confined(tmp_path):
    from scripts.automation.execute_run_request import create_run_dir
    created = create_run_dir(tmp_path, "EXP-001-r01")
    assert created.parent == tmp_path.resolve() / ".automation-runs"
    with pytest.raises(FileExistsError):
        create_run_dir(tmp_path, "EXP-001-r01")


def test_symlink_run_root_is_rejected(tmp_path):
    from scripts.automation.execute_run_request import create_run_dir
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (tmp_path / ".automation-runs").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable")
    with pytest.raises(ValueError, match="symlink"):
        create_run_dir(tmp_path, "EXP-001-r01")
    assert not list(outside.iterdir())
