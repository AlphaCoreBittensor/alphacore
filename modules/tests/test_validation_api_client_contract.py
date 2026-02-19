from __future__ import annotations

import asyncio
import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType, SimpleNamespace


def _load_validation_client_module():
    if "bittensor" not in sys.modules:
        bt_stub = SimpleNamespace(
            logging=SimpleNamespace(
                info=lambda *args, **kwargs: None,
                warning=lambda *args, **kwargs: None,
                error=lambda *args, **kwargs: None,
                debug=lambda *args, **kwargs: None,
            )
        )
        sys.modules["bittensor"] = bt_stub

    subnet_pkg = sys.modules.get("subnet")
    if subnet_pkg is None:
        subnet_pkg = ModuleType("subnet")
        subnet_pkg.__path__ = []  # type: ignore[attr-defined]
        sys.modules["subnet"] = subnet_pkg

    validator_pkg = sys.modules.get("subnet.validator")
    if validator_pkg is None:
        validator_pkg = ModuleType("subnet.validator")
        validator_pkg.__path__ = []  # type: ignore[attr-defined]
        sys.modules["subnet.validator"] = validator_pkg

    client_path = (
        Path(__file__).resolve().parents[2]
        / "subnet"
        / "validator"
        / "validation_client.py"
    )
    module_name = f"validation_client_test_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(module_name, client_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to load module spec for {client_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


_CLIENT_MOD = _load_validation_client_module()
ValidationAPIClient = _CLIENT_MOD.ValidationAPIClient
ValidationAPIClientPool = _CLIENT_MOD.ValidationAPIClientPool
ValidationSubmitResponse = _CLIENT_MOD.ValidationSubmitResponse


class _FakeHttpxResponse:
    def __init__(self, *, status_code: int, json_data=None, text: str = "", headers=None):
        self.status_code = status_code
        self._json_data = json_data or {}
        self.text = text
        self.headers = headers or {}

    def json(self):
        return self._json_data


class _FakeHttpxSession:
    def __init__(self, *, get_responses=None, post_responses=None):
        self._get_responses = list(get_responses or [])
        self._post_responses = list(post_responses or [])

    async def get(self, *args, **kwargs):
        if not self._get_responses:
            raise RuntimeError("No fake GET response configured")
        return self._get_responses.pop(0)

    async def post(self, *args, **kwargs):
        if not self._post_responses:
            raise RuntimeError("No fake POST response configured")
        return self._post_responses.pop(0)

    async def aclose(self):
        return None


def _run(coro):
    return asyncio.run(coro)


def test_validation_submit_response_parses_payload():
    payload = {
        "job_id": "job-1",
        "task_id": "task-1",
        "result": {"status": "pass", "score": 0.9, "msg": "ok"},
        "log_url": "/validate/job-1/log",
        "log_path": "/tmp/log.txt",
        "submission_path": "/tmp/sub.zip",
        "tap": "tap-value",
    }
    response = ValidationSubmitResponse(payload)
    assert response.job_id == "job-1"
    assert response.task_id == "task-1"
    assert response.status == "pass"
    assert response.score == 0.9
    assert response.message == "ok"
    assert response.tap == "tap-value"


def test_health_check_returns_true_when_ready():
    client = ValidationAPIClient(endpoint="http://example.test")
    client.session = _FakeHttpxSession(
        get_responses=[
            _FakeHttpxResponse(
                status_code=200,
                json_data={"sandbox_ready": True, "token_ready": True},
            )
        ]
    )
    assert _run(client.health_check()) is True


def test_health_check_returns_false_on_unhealthy_status():
    client = ValidationAPIClient(endpoint="http://example.test")
    client.session = _FakeHttpxSession(
        get_responses=[_FakeHttpxResponse(status_code=503, json_data={})]
    )
    assert _run(client.health_check()) is False


def test_submit_validation_returns_none_for_missing_zip(tmp_path: Path):
    client = ValidationAPIClient(endpoint="http://example.test")
    missing = tmp_path / "missing.zip"
    result = _run(
        client.submit_validation(
            workspace_zip_path=str(missing),
            task_json={"task_id": "task-1"},
            task_id="task-1",
        )
    )
    assert result is None


def test_submit_validation_success_with_httpx(monkeypatch, tmp_path: Path):
    zip_path = tmp_path / "payload.zip"
    zip_path.write_bytes(b"dummy")

    client = ValidationAPIClient(endpoint="http://example.test")
    client.session = _FakeHttpxSession(
        post_responses=[
            _FakeHttpxResponse(
                status_code=200,
                json_data={
                    "job_id": "job-42",
                    "task_id": "task-42",
                    "result": {"status": "pass", "score": 1.0},
                    "log_url": "/validate/job-42/log",
                    "log_path": "/tmp/log",
                    "submission_path": str(zip_path),
                },
            )
        ]
    )
    # Avoid creating real httpx client if code path tries to connect.
    monkeypatch.setattr(client, "connect", lambda: None)

    result = _run(
        client.submit_validation(
            workspace_zip_path=str(zip_path),
            task_json={"task_id": "task-42"},
            task_id="task-42",
        )
    )
    assert isinstance(result, ValidationSubmitResponse)
    assert result is not None
    assert result.job_id == "job-42"
    assert result.status == "pass"
    assert result.score == 1.0


def test_submit_validation_retries_after_exception(monkeypatch, tmp_path: Path):
    zip_path = tmp_path / "payload.zip"
    zip_path.write_bytes(b"dummy")

    client = ValidationAPIClient(endpoint="http://example.test", max_retries=1)
    attempts = {"count": 0}

    async def _fake_submit(payload, attempt):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("transient")
        return ValidationSubmitResponse(
            {
                "job_id": "job-retry",
                "task_id": "task-retry",
                "result": {"status": "pass", "score": 0.7},
                "log_url": "/validate/job-retry/log",
                "log_path": "/tmp/log",
                "submission_path": str(zip_path),
            }
        )

    async def _fake_sleep(_seconds):
        return None

    monkeypatch.setattr(client, "_submit_with_httpx", _fake_submit)
    monkeypatch.setattr(asyncio, "sleep", _fake_sleep)

    result = _run(
        client.submit_validation(
            workspace_zip_path=str(zip_path),
            task_json={"task_id": "task-retry"},
            task_id="task-retry",
        )
    )
    assert result is not None
    assert result.job_id == "job-retry"
    assert attempts["count"] == 2


def test_get_status_and_log_with_httpx():
    client = ValidationAPIClient(endpoint="http://example.test")
    client.session = _FakeHttpxSession(
        get_responses=[
            _FakeHttpxResponse(status_code=200, json_data={"job_id": "job-1", "status": "done"}),
            _FakeHttpxResponse(status_code=200, text="line1\nline2"),
        ]
    )

    status = _run(client.get_validation_status("job-1"))
    assert status == {"job_id": "job-1", "status": "done"}

    log = _run(client.get_validation_log("job-1", tail=20))
    assert log == "line1\nline2"


def test_validation_client_pool_start_submit_stop(monkeypatch):
    calls = {"connect": 0, "disconnect": 0, "submit": 0}

    async def _fake_connect(self):
        calls["connect"] += 1
        return None

    async def _fake_disconnect(self):
        calls["disconnect"] += 1
        return None

    async def _fake_submit(self, **kwargs):
        calls["submit"] += 1
        return ValidationSubmitResponse(
            {
                "job_id": "pool-job",
                "task_id": kwargs.get("task_id"),
                "result": {"status": "pass", "score": 0.8},
                "log_url": "/validate/pool-job/log",
                "log_path": "/tmp/log",
                "submission_path": kwargs.get("workspace_zip_path", ""),
            }
        )

    monkeypatch.setattr(ValidationAPIClient, "connect", _fake_connect)
    monkeypatch.setattr(ValidationAPIClient, "disconnect", _fake_disconnect)
    monkeypatch.setattr(ValidationAPIClient, "submit_validation", _fake_submit)

    async def _scenario():
        pool = ValidationAPIClientPool(endpoint="http://example.test", pool_size=2)
        await pool.start()
        result = await pool.submit_validation(
            workspace_zip_path="/tmp/fake.zip",
            task_json={"task_id": "task-pool"},
            task_id="task-pool",
        )
        await pool.stop()
        return result

    result = _run(_scenario())
    assert result is not None
    assert result.job_id == "pool-job"
    assert calls["connect"] == 2
    assert calls["submit"] == 1
    assert calls["disconnect"] == 2
