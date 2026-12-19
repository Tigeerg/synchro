"""Read-only Playwright browser renderer and browser_read skill (stage 11)."""

from __future__ import annotations

import base64
import importlib.util
import json
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import Settings
from app.services import browser_render as browser_render_service
from app.services.browser_render import BrowserError, render_page
from app.services.chat import PLAN_MODE_READ_ONLY_SKILLS, _resolve_skills
from app.skills.handlers import SkillContext, SkillError, get_handler
from app.skills.handlers import browser_read as browser_read_skill
from app.skills.registry import get_skill

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"screenshot-body"


def _settings(**overrides) -> Settings:
    base = {
        "environment": "test",
        "ai_provider": "mock",
        "browser_url": "http://browser:8100",
        "browser_timeout_seconds": 20,
    }
    base.update(overrides)
    return Settings(**base)


def _load_browser_app():
    path = REPO_ROOT / "browser" / "app.py"
    spec = importlib.util.spec_from_file_location("synchro_browser_app_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


async def test_render_page_success_and_truncation_with_mock_transport() -> None:
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://browser:8100/render"
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "url": "https://8.8.8.8/final",
                "title": "Заголовок",
                "text": "abcdefgh",
                "console_errors": ["ReferenceError: x is not defined"],
                "screenshot_base64": "iVBORw0KGgo=",
                "http_status": 200,
            },
            request=request,
        )

    result = await render_page(
        "https://8.8.8.8/page",
        max_chars=4,
        screenshot=True,
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    )

    assert seen == {
        "url": "https://8.8.8.8/page",
        "timeout_seconds": 20,
        "max_text_chars": 4,
        "want_screenshot": True,
    }
    assert result["url"] == "https://8.8.8.8/final"
    assert result["final_url"] == "https://8.8.8.8/final"
    assert result["title"] == "Заголовок"
    assert result["text"] == "abcd"
    assert result["truncated"] is True
    assert result["console_errors"] == ["ReferenceError: x is not defined"]
    assert result["screenshot_base64"] == "iVBORw0KGgo="
    assert result["http_status"] == 200


async def test_render_page_without_screenshot_and_not_truncated() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "url": "https://8.8.8.8/page",
                "title": "OK",
                "text": "short",
                "console_errors": [],
                "screenshot_base64": None,
                "http_status": 200,
            },
            request=request,
        )

    result = await render_page(
        "https://8.8.8.8/page",
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    )
    assert result["text"] == "short"
    assert result["truncated"] is False
    assert "screenshot_base64" not in result


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(503, text="busy"), "слишком много запросов"),
        (httpx.Response(500, text="boom"), "сервис браузера недоступен"),
        (httpx.Response(400, json={"detail": "URL заблокирован"}), "URL заблокирован"),
    ],
)
async def test_render_page_maps_service_errors(response, expected: str) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            response.status_code,
            content=response.content,
            headers=response.headers,
            request=request,
        )

    with pytest.raises(BrowserError, match=expected):
        await render_page(
            "https://8.8.8.8/page",
            settings=_settings(),
            transport=httpx.MockTransport(handler),
        )


async def test_render_page_maps_timeout_and_network_errors() -> None:
    async def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    with pytest.raises(BrowserError, match="страница не ответила за 20 с"):
        await render_page(
            "https://8.8.8.8/page",
            settings=_settings(),
            transport=httpx.MockTransport(timeout_handler),
        )

    async def network_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(BrowserError, match="сервис браузера недоступен"):
        await render_page(
            "https://8.8.8.8/page",
            settings=_settings(),
            transport=httpx.MockTransport(network_handler),
        )


async def test_render_page_requires_browser_url_and_blocks_private_url_before_service() -> None:
    called = False

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={}, request=request)

    with pytest.raises(BrowserError, match="Браузер не подключён"):
        await render_page(
            "https://8.8.8.8/page",
            settings=_settings(browser_url=""),
            transport=httpx.MockTransport(handler),
        )

    with pytest.raises(BrowserError, match="private"):
        await render_page(
            "http://127.0.0.1/secret",
            settings=_settings(),
            transport=httpx.MockTransport(handler),
        )
    assert called is False


async def test_browser_read_skill_returns_text_errors_and_screenshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict = {}

    async def fake_render(url: str, **kwargs):
        captured["render"] = {"url": url, **kwargs}
        return {
            "url": "https://example.com/final",
            "final_url": "https://example.com/final",
            "title": "Example",
            "text": "Visible rendered text",
            "console_errors": ["pageerror: boom"],
            "truncated": True,
            "http_status": 200,
            "screenshot_base64": base64.b64encode(PNG_BYTES).decode("ascii"),
        }

    async def fake_store(context, data: bytes, filename: str, mime: str, folder=None):
        captured["store"] = {
            "data": data,
            "filename": filename,
            "mime": mime,
        }
        attachment = SimpleNamespace(id=uuid.uuid4())
        captured["attachment_id"] = str(attachment.id)
        return attachment

    monkeypatch.setattr(browser_render_service, "render_page", fake_render)
    monkeypatch.setattr("app.skills.handlers._store_generated_attachment", fake_store)

    context = SkillContext(
        session=None,
        user=None,
        conversation=None,
        settings=_settings(),
    )
    result = await browser_read_skill(
        context,
        {"url": "https://example.com/page", "max_chars": 1000, "screenshot": True},
    )

    assert captured["render"]["url"] == "https://example.com/page"
    assert captured["render"]["max_chars"] == 1000
    assert captured["render"]["screenshot"] is True
    assert result.payload is not None
    assert result.payload["url"] == "https://example.com/final"
    assert result.payload["title"] == "Example"
    assert result.payload["content"] == "Visible rendered text"
    assert result.payload["console_errors"] == ["pageerror: boom"]
    assert result.payload["truncated"] is True
    assert result.payload["screenshot"] is True
    assert result.payload["attachment_id"] == captured["attachment_id"]
    assert result.payload["filename"] == "browser-example.com.png"
    assert captured["store"]["mime"] == "image/png"
    assert captured["store"]["filename"] == "browser-example.com.png"
    assert captured["store"]["data"] == PNG_BYTES


async def test_browser_read_skill_maps_browser_error_and_bad_screenshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def failing_render(url: str, **kwargs):
        raise BrowserError("сервис браузера недоступен")

    monkeypatch.setattr(browser_render_service, "render_page", failing_render)
    context = SkillContext(session=None, user=None, conversation=None, settings=_settings())
    with pytest.raises(SkillError, match="сервис браузера недоступен"):
        await browser_read_skill(context, {"url": "https://example.com/"})

    async def bad_screenshot_render(url: str, **kwargs):
        return {
            "url": url,
            "title": "X",
            "text": "text",
            "console_errors": [],
            "truncated": False,
            "screenshot_base64": base64.b64encode(b"not png bytes").decode("ascii"),
        }

    async def fake_store(context, data: bytes, filename: str, mime: str, folder=None):
        raise AssertionError("invalid PNG must not be stored")

    monkeypatch.setattr(browser_render_service, "render_page", bad_screenshot_render)
    monkeypatch.setattr("app.skills.handlers._store_generated_attachment", fake_store)
    with pytest.raises(SkillError, match="PNG"):
        await browser_read_skill(
            context,
            {"url": "https://example.com/", "screenshot": True},
        )


def test_browser_read_catalog_schema_and_registration() -> None:
    skill = get_skill("browser_read")
    assert skill is not None
    assert skill.name == "Открыть страницу (браузер)"
    assert skill.danger == "safe"
    assert skill.tier == "base"
    assert "Playwright" in skill.description
    properties = skill.input_schema["properties"]
    assert properties["url"]["minLength"] == 1
    assert properties["url"]["maxLength"] == 2000
    assert properties["max_chars"]["minimum"] == 500
    assert properties["max_chars"]["maximum"] == 20000
    assert properties["max_chars"]["default"] == 6000
    assert properties["screenshot"]["type"] == "boolean"
    assert properties["screenshot"]["default"] is False
    assert skill.input_schema["required"] == ["url"]
    assert get_handler("browser_read") is browser_read_skill


def test_browser_read_offered_only_when_browser_service_configured() -> None:
    conversation = SimpleNamespace(agent_key=None, plan_mode=False)
    ready = _resolve_skills(conversation, _settings())
    assert "browser_read" in {skill.key for skill in ready}
    not_ready = _resolve_skills(conversation, _settings(browser_url=""))
    assert "browser_read" not in {skill.key for skill in not_ready}
    assert "browser_read" in PLAN_MODE_READ_ONLY_SKILLS


def test_browser_app_validation_helpers_import_without_playwright() -> None:
    module = _load_browser_app()
    assert module.is_public_url_host("https://example.com/page") is True
    for blocked in (
        "localhost",
        "http://localhost:3000/",
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://169.254.169.254/latest/meta-data",
        "http://192.168.1.1/",
        "http://[::1]/",
        "file:///etc/passwd",
        "chrome://settings",
        "javascript:alert(1)",
    ):
        assert module.is_public_url_host(blocked) is False, blocked

    request = module.validate_render_request({"url": "https://example.com/page"})
    assert request.url == "https://example.com/page"
    assert request.timeout_seconds == 20
    assert request.max_text_chars == 6000
    assert request.want_screenshot is False
    assert request["url"] == "https://example.com/page"
    with pytest.raises(ValueError):
        module.validate_render_request({"url": "http://127.0.0.1/"})
    with pytest.raises(ValueError):
        module.validate_render_request({"url": "file:///etc/passwd"})
    with pytest.raises(ValueError):
        module.validate_render_request({"url": "https://example.com", "timeout_seconds": 61})
    with pytest.raises(ValueError):
        module.validate_render_request({"url": "https://example.com", "max_text_chars": 20001})
