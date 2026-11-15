"""Security-hardening tests for the 2026-11-15 code audit (TODO.md).

Covers: SVG sanitizer hardening, SSRF-safe image download, agent task
owner-scoping, and sandbox workspace quotas/cleanup.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import httpx
import pytest

from app.core.rate_limit import InMemoryRateLimiter
from app.services import code_sandbox
from app.services.agents import apply_task_ack, apply_task_log, apply_task_result
from app.services.ai.images import ImageGenerationError, _download_url
from app.skills.handlers import SkillError, _sanitize_svg

# --- SVG sanitizer -----------------------------------------------------------


@pytest.mark.parametrize(
    "svg",
    [
        "<svg><style>@import url(https://evil)</style></svg>",
        '<svg onload="alert(1)"></svg>',
        '<svg/onload="alert(1)"></svg>',
        '<svg><rect onclick="x()"/></svg>',
        '<svg><rect fill="url(https://evil/x)"/></svg>',
        '<svg><a href="//evil.example">x</a></svg>',
        '<svg><image href="http://evil/x.png"/></svg>',
        '<svg><rect fill="data:text/html,x"/></svg>',
        "<svg><script>alert(1)</script></svg>",
    ],
)
def test_sanitize_svg_rejects_dangerous_markup(svg: str) -> None:
    with pytest.raises(SkillError):
        _sanitize_svg(svg)


def test_sanitize_svg_allows_same_document_gradient_refs() -> None:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg">'
        '<defs><linearGradient id="g"/></defs>'
        '<rect fill="url(#g)"/>'
        "</svg>"
    )
    assert _sanitize_svg(svg) == svg


# --- SSRF-safe image download ------------------------------------------------


def _transport(handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


async def test_download_url_rejects_non_https() -> None:
    with pytest.raises(ImageGenerationError):
        await _download_url("http://cdn.example.com/x.png", max_bytes=1024)


@pytest.mark.parametrize("url", ["https://127.0.0.1/x.png", "https://10.0.0.5/x.png"])
async def test_download_url_rejects_private_ip_literal(url: str) -> None:
    with pytest.raises(ImageGenerationError):
        await _download_url(url, max_bytes=1024)


async def test_download_url_rejects_too_many_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://cdn.example.com/next.png"})

    with pytest.raises(ImageGenerationError):
        await _download_url(
            "https://cdn.example.com/x.png", max_bytes=1024, transport=_transport(handler)
        )


async def test_download_url_rejects_oversized_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 100)

    with pytest.raises(ImageGenerationError):
        await _download_url(
            "https://cdn.example.com/x.png", max_bytes=10, transport=_transport(handler)
        )


async def test_download_url_follows_valid_redirect() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/x.png":
            return httpx.Response(302, headers={"location": "https://cdn.example.com/y.png"})
        return httpx.Response(200, content=b"PNGDATA")

    data = await _download_url(
        "https://cdn.example.com/x.png", max_bytes=1024, transport=_transport(handler)
    )
    assert data == b"PNGDATA"


# --- agent task owner-scoping ------------------------------------------------


class _FakeSession:
    def __init__(self, task) -> None:
        self.task = task
        self.commits = 0

    async def get(self, model, id):  # noqa: A002 - mirrors AsyncSession.get
        return self.task

    async def commit(self) -> None:
        self.commits += 1

    async def refresh(self, task) -> None:
        return None


def _task(device_id: uuid.UUID):
    return SimpleNamespace(
        id=uuid.uuid4(),
        device_id=device_id,
        status="queued",
        output="",
        exit_code=None,
        error=None,
        updated_at=None,
    )


async def test_task_ack_scoped_to_owning_device() -> None:
    owner, other = uuid.uuid4(), uuid.uuid4()
    task = _task(owner)

    foreign = _FakeSession(task)
    await apply_task_ack(foreign, {"id": str(task.id)}, device_id=other)
    assert task.status == "queued"
    assert foreign.commits == 0

    own = _FakeSession(task)
    await apply_task_ack(own, {"id": str(task.id)}, device_id=owner)
    assert task.status == "running"
    assert own.commits == 1


async def test_task_log_and_result_scoped_to_owning_device() -> None:
    owner, other = uuid.uuid4(), uuid.uuid4()
    task = _task(owner)

    foreign = _FakeSession(task)
    await apply_task_log(foreign, {"id": str(task.id), "text": "hi"}, device_id=other)
    assert task.output == ""

    own = _FakeSession(task)
    await apply_task_log(own, {"id": str(task.id), "text": "hi"}, device_id=owner)
    assert task.output == "hi"

    done = await apply_task_result(
        _FakeSession(task),
        task.id,
        status="ok",
        exit_code=0,
        output="done",
        error=None,
        device_id=owner,
    )
    assert done is not None and task.status == "ok"

    foreign_result = await apply_task_result(
        _FakeSession(_task(owner)),
        task.id,
        status="failed",
        exit_code=1,
        output="x",
        error="e",
        device_id=other,
    )
    assert foreign_result is None


# --- sandbox quotas and cleanup ---------------------------------------------


def test_write_workspace_file_rejects_oversized_file() -> None:
    workspace = f"test-{uuid.uuid4()}"
    result = code_sandbox.write_workspace_file(
        workspace, "big.py", "x" * (code_sandbox._MAX_WORKSPACE_FILE_BYTES + 1)
    )
    assert result["status"] == "failed"
    code_sandbox.cleanup_workspace(workspace)


def test_write_workspace_file_enforces_total_quota(monkeypatch) -> None:
    workspace = f"test-{uuid.uuid4()}"
    monkeypatch.setattr(code_sandbox, "_MAX_WORKSPACE_TOTAL_BYTES", 100)
    first = code_sandbox.write_workspace_file(workspace, "a.py", "a" * 60)
    assert first["status"] == "ok"
    second = code_sandbox.write_workspace_file(workspace, "b.py", "b" * 60)
    assert second["status"] == "failed"
    code_sandbox.cleanup_workspace(workspace)


def test_cleanup_workspace_removes_scratch_dir() -> None:
    workspace = f"test-{uuid.uuid4()}"
    code_sandbox.write_workspace_file(workspace, "a.py", "print('hi')")
    base = code_sandbox._local_workspace(workspace)
    assert base.is_dir()
    code_sandbox.cleanup_workspace(workspace)
    assert not base.exists()


# --- rate limiter memory -----------------------------------------------------


def test_rate_limiter_prunes_stale_keys() -> None:
    now = [0.0]
    limiter = InMemoryRateLimiter(5, window_seconds=10, now=lambda: now[0])
    for index in range(300):
        limiter.check(f"key-{index}")
    # Advance past the window and drive enough calls to trigger opportunistic prune.
    now[0] = 1000.0
    for index in range(256):
        limiter.check(f"new-{index}")
    # Old, fully-expired keys are gone; the dict stays bounded.
    assert len(limiter._attempts) < 400
