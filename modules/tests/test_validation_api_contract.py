from __future__ import annotations

import importlib
from pathlib import Path

from fastapi.testclient import TestClient


def _load_validation_api():
    import modules.evaluation.validation.sandbox.validation_api as validation_api

    return importlib.reload(validation_api)


def _configure_common_env(
    monkeypatch,
    tmp_path: Path,
    *,
    with_token: bool,
    with_aws_creds: bool = False,
) -> None:
    monkeypatch.setenv("ALPHACORE_SANDBOX_WORKERS", "1")
    monkeypatch.setenv("ALPHACORE_SANDBOX_QUEUE_SIZE", "8")
    monkeypatch.setenv("ALPHACORE_VALIDATION_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("ALPHACORE_VALIDATION_SUBMISSIONS_DIR", str(tmp_path / "submissions"))
    monkeypatch.delenv("ALPHACORE_GCP_CREDS_FILE", raising=False)
    if with_aws_creds:
        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA_TEST_KEY")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "TEST_SECRET")
    else:
        monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)
        monkeypatch.delenv("AWS_SECRET_ACCESS_KEY", raising=False)
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    if with_token:
        monkeypatch.setenv("GOOGLE_OAUTH_ACCESS_TOKEN", "token-for-tests")
    else:
        monkeypatch.delenv("GOOGLE_OAUTH_ACCESS_TOKEN", raising=False)


def _make_dummy_zip(path: Path) -> Path:
    path.write_bytes(b"not-a-real-zip-but-has-zip-extension")
    return path


def test_health_and_active_routes(monkeypatch, tmp_path: Path):
    _configure_common_env(monkeypatch, tmp_path, with_token=True)
    validation_api = _load_validation_api()
    app = validation_api.create_app()

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "healthy"
        assert body["sandbox_ready"] is True
        assert body["sandbox_workers"] == 1
        assert body["sandbox_queue_size"] == 8
        assert body["sandbox_queued"] == 0
        assert body["sandbox_running"] == 0
        assert body["token_ready"] is True

        active = client.get("/validate/active")
        assert active.status_code == 200
        assert active.json() == {"active": []}


def test_validate_rejects_unsupported_provider(monkeypatch, tmp_path: Path):
    _configure_common_env(monkeypatch, tmp_path, with_token=True)
    validation_api = _load_validation_api()
    app = validation_api.create_app()

    with TestClient(app) as client:
        resp = client.post(
            "/validate",
            json={
                "workspace_zip_path": str(tmp_path / "payload.zip"),
                "task_json": {"provider": "digitalocean"},
            },
        )
        assert resp.status_code == 400
        assert "Unsupported provider" in resp.json()["detail"]


def test_validate_rejects_gcp_when_token_unavailable(monkeypatch, tmp_path: Path):
    _configure_common_env(monkeypatch, tmp_path, with_token=False, with_aws_creds=True)
    validation_api = _load_validation_api()
    app = validation_api.create_app()

    with TestClient(app) as client:
        resp = client.post(
            "/validate",
            json={
                "workspace_zip_path": str(tmp_path / "payload.zip"),
                "task_json": {"provider": "gcp"},
            },
        )
        assert resp.status_code == 503
        assert "GCP token manager not ready" in resp.json()["detail"]


def test_validate_rejects_aws_when_credentials_missing(monkeypatch, tmp_path: Path):
    _configure_common_env(monkeypatch, tmp_path, with_token=True)
    validation_api = _load_validation_api()
    app = validation_api.create_app()

    with TestClient(app) as client:
        resp = client.post(
            "/validate",
            json={
                "workspace_zip_path": str(tmp_path / "payload.zip"),
                "task_json": {"provider": "aws"},
            },
        )
        assert resp.status_code == 503
        assert resp.json()["detail"] == "AWS credentials not configured"


def test_validate_rejects_non_zip_extension(monkeypatch, tmp_path: Path):
    _configure_common_env(monkeypatch, tmp_path, with_token=True)
    validation_api = _load_validation_api()
    app = validation_api.create_app()

    with TestClient(app) as client:
        resp = client.post(
            "/validate",
            json={
                "workspace_zip_path": str(tmp_path / "payload.txt"),
                "task_json": {"provider": "gcp"},
            },
        )
        assert resp.status_code == 400
        assert resp.json()["detail"] == "workspace_zip_path must end with .zip"


def test_validate_rejects_missing_zip_file(monkeypatch, tmp_path: Path):
    _configure_common_env(monkeypatch, tmp_path, with_token=True)
    validation_api = _load_validation_api()
    app = validation_api.create_app()

    missing = tmp_path / "missing.zip"
    with TestClient(app) as client:
        resp = client.post(
            "/validate",
            json={
                "workspace_zip_path": str(missing),
                "task_json": {"provider": "gcp"},
            },
        )
        assert resp.status_code == 400
        assert "workspace_zip_path is not a file" in resp.json()["detail"]


def test_validate_rejects_path_outside_archive_root(monkeypatch, tmp_path: Path):
    _configure_common_env(monkeypatch, tmp_path, with_token=True)
    archive_root = tmp_path / "allowed"
    archive_root.mkdir(parents=True, exist_ok=True)
    outside_zip = _make_dummy_zip(tmp_path / "outside.zip")
    monkeypatch.setenv("ALPHACORE_VALIDATION_ARCHIVE_ROOT", str(archive_root))

    validation_api = _load_validation_api()
    app = validation_api.create_app()

    with TestClient(app) as client:
        resp = client.post(
            "/validate",
            json={
                "workspace_zip_path": str(outside_zip),
                "task_json": {"provider": "gcp"},
            },
        )
        assert resp.status_code == 403
        assert "outside ALPHACORE_VALIDATION_ARCHIVE_ROOT" in resp.json()["detail"]


def test_validate_returns_429_when_queue_is_full(monkeypatch, tmp_path: Path):
    _configure_common_env(monkeypatch, tmp_path, with_token=True)
    queued_zip = _make_dummy_zip(tmp_path / "queue-full.zip")

    validation_api = _load_validation_api()
    monkeypatch.setattr(validation_api.asyncio.Queue, "full", lambda self: True)
    app = validation_api.create_app()

    with TestClient(app) as client:
        resp = client.post(
            "/validate",
            json={
                "workspace_zip_path": str(queued_zip),
                "task_json": {"provider": "gcp"},
            },
        )
        assert resp.status_code == 429
        assert resp.json()["detail"] == "Validator is busy; queue is full"


def test_unknown_job_and_task_lookup_contract(monkeypatch, tmp_path: Path):
    _configure_common_env(monkeypatch, tmp_path, with_token=True)
    validation_api = _load_validation_api()
    app = validation_api.create_app()

    with TestClient(app) as client:
        status = client.get("/validate/unknown-job")
        assert status.status_code == 404
        assert status.json()["detail"] == "Unknown job_id"

        log = client.get("/validate/unknown-job/log")
        assert log.status_code == 404
        assert log.json()["detail"] == "Unknown job_id"

        task = client.get("/task/nonexistent-task")
        assert task.status_code == 200
        task_body = task.json()
        assert task_body["task_id"] == "nonexistent-task"
        assert task_body["jobs"] == []
        assert task_body["submission_index_dir"] is None
