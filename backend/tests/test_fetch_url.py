"""Readable fetch_url: charset detection, HTML extraction, paging, SSRF-safe mocks."""

from __future__ import annotations

import httpx
import pytest

from app.services import url_fetch as url_fetch_service
from app.services.errors import ValidationError
from app.services.url_fetch import (
    PinnedNetworkBackend,
    _ensure_safe_url,
    decode_bytes,
    detect_charset,
    extract_readable_html,
    fetch_url,
    paginate_text,
    resolve_public_host,
)
from app.skills.handlers import SkillContext, SkillError
from app.skills.handlers import fetch_url as fetch_url_skill
from app.skills.registry import get_skill

_CONTEXT = SkillContext(session=None, user=None, conversation=None)


def test_extract_html_prefers_article_and_strips_noise() -> None:
    page = """
    <html>
      <head>
        <title>  Заголовок   страницы </title>
        <style>.hidden { display: none; }</style>
        <script>alert('boom')</script>
      </head>
      <body>
        <header>Шапка сайта</header>
        <nav><a href="/">Меню</a></nav>
        <div>Лишний текст до статьи</div>
        <main>
          <article>
            <h1>Полезная статья</h1>
            <p>Первый    абзац   статьи.</p>
            <p>Второй абзац статьи.</p>
            <noscript>Нужен JavaScript</noscript>
            <template>Шаблон</template>
            <svg><text>Картинка</text></svg>
          </article>
          <aside>Боковая колонка</aside>
        </main>
        <div>Лишний текст после статьи</div>
        <footer>Подвал сайта</footer>
      </body>
    </html>
    """
    title, text = extract_readable_html(page)
    assert title == "Заголовок страницы"
    assert text == "Полезная статья\nПервый абзац статьи.\nВторой абзац статьи."
    for noise in ("alert", "display", "Меню", "Шапка", "Боковая", "Подвал", "Лишний"):
        assert noise not in text


def test_extract_html_falls_back_to_body_without_article() -> None:
    page = (
        "<html><head><title>Новость</title></head><body>"
        "<nav>Навигация</nav>"
        "<div><h1>Заголовок</h1><p>Текст   новости</p><p>Вторая строка</p></div>"
        "<footer>Копирайт</footer></body></html>"
    )
    title, text = extract_readable_html(page)
    assert title == "Новость"
    assert text == "Заголовок\nТекст новости\nВторая строка"
    assert "Навигация" not in text and "Копирайт" not in text


def test_decoding_header_meta_koi8_and_fallback() -> None:
    page = (
        '<html><head><meta charset="windows-1251"><title>Привет</title></head>'
        "<body><p>Тест кодировки</p></body></html>"
    )
    cp1251 = page.encode("cp1251")
    assert "Тест кодировки" in decode_bytes(cp1251, "text/html")
    assert detect_charset(cp1251, "text/html") == "cp1251"

    koi8 = "Привет мир".encode("koi8-r")
    assert decode_bytes(koi8, "text/plain; charset=koi8-r") == "Привет мир"

    header_only = "Заголовок".encode("cp1251")
    assert decode_bytes(header_only, 'text/html; charset="windows-1251"') == "Заголовок"
    # Unknown charset falls through to UTF-8 with replacement, never raises.
    assert "\ufffd" in decode_bytes(b"\xff\xfe", "text/plain; charset=no-such-charset")


def test_pagination_slices_and_joins_full_text() -> None:
    full = "".join(f"{index:03d}" for index in range(100))
    first, truncated, next_offset = paginate_text(full, offset=0, max_chars=90)
    assert truncated is True
    assert next_offset == 90
    parts = [first]
    offset = next_offset
    while offset is not None:
        chunk, truncated, next_offset = paginate_text(full, offset=offset, max_chars=90)
        parts.append(chunk)
        offset = next_offset
    assert "".join(parts) == full
    assert truncated is False
    assert paginate_text(full, offset=len(full) + 10, max_chars=50) == ("", False, None)
    with pytest.raises(ValidationError):
        paginate_text(full, offset=-1, max_chars=50)


async def test_fetch_url_html_charset_and_paging_with_mock_transport() -> None:
    html = (
        '<html><head><meta charset="windows-1251"><title>Страница</title></head>'
        "<body><nav>Меню</nav><article><h1>Заголовок</h1>"
        "<p>Первая часть текста.</p><p>Вторая часть текста.</p>"
        "<p>Третья часть текста.</p></article><footer>Подвал</footer></body></html>"
    )
    body = html.encode("cp1251")

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=windows-1251"},
            content=body,
            request=request,
        )

    transport = httpx.MockTransport(handler)
    full_result = await fetch_url("https://8.8.8.8/page", max_chars=100_000, transport=transport)
    assert full_result["url"] == "https://8.8.8.8/page"
    assert full_result["title"] == "Страница"
    assert full_result["content_type"] == "text/html"
    assert full_result["text"] == (
        "Заголовок\nПервая часть текста.\nВторая часть текста.\nТретья часть текста."
    )
    assert full_result["offset"] == 0
    assert full_result["truncated"] is False
    assert full_result["next_offset"] is None

    first = await fetch_url("https://8.8.8.8/page", max_chars=30, transport=transport)
    assert first["truncated"] is True
    assert first["next_offset"] is not None
    second = await fetch_url(
        "https://8.8.8.8/page",
        max_chars=30,
        offset=first["next_offset"],
        transport=transport,
    )
    assert second["offset"] == first["next_offset"]
    assert (
        first["text"] + second["text"]
        == full_result["text"][: len(first["text"]) + len(second["text"])]
    )


async def test_fetch_url_plain_json_is_unchanged_and_binary_rejected() -> None:
    async def json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "application/json; charset=utf-8"},
            content=b'{"a": 1}',
            request=request,
        )

    result = await fetch_url(
        "https://8.8.8.8/api", max_chars=6000, transport=httpx.MockTransport(json_handler)
    )
    assert result["title"] == ""
    assert result["content_type"] == "application/json"
    assert result["text"] == '{"a": 1}'

    async def binary_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "image/png"},
            content=b"\x89PNG",
            request=request,
        )

    with pytest.raises(ValidationError, match="unsupported content type: image/png"):
        await fetch_url("https://8.8.8.8/img.png", transport=httpx.MockTransport(binary_handler))


async def test_fetch_url_extracts_text_from_pdf(monkeypatch) -> None:  # noqa: ANN001
    async def pdf_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "application/pdf"},
            content=b"%PDF-1.7 fake",
            request=request,
        )

    monkeypatch.setattr(
        url_fetch_service, "_extract_pdf_text", lambda data: "Datasheet text page 1\nPage 2"
    )
    result = await fetch_url(
        "https://8.8.8.8/spec.pdf",
        max_chars=13,
        transport=httpx.MockTransport(pdf_handler),
    )
    assert result["content_type"] == "application/pdf"
    assert result["text"] == "Datasheet tex"
    assert result["truncated"] is True
    assert result["next_offset"] == 13


async def test_fetch_url_rejects_empty_pdf(monkeypatch) -> None:  # noqa: ANN001
    async def pdf_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "application/pdf"},
            content=b"%PDF-1.7 fake",
            request=request,
        )

    monkeypatch.setattr(
        url_fetch_service,
        "_extract_pdf_text",
        lambda data: (_ for _ in ()).throw(ValidationError("в PDF нет извлекаемого текста")),
    )
    with pytest.raises(ValidationError, match="в PDF нет извлекаемого текста"):
        await fetch_url("https://8.8.8.8/empty.pdf", transport=httpx.MockTransport(pdf_handler))


async def test_fetch_url_sniffs_pdf_behind_octet_stream(monkeypatch) -> None:  # noqa: ANN001
    async def octet_handler(request: httpx.Request) -> httpx.Response:
        content = b"%PDF-1.7 text" if request.url.path == "/doc.pdf" else b"\x00\x01binary"
        return httpx.Response(
            200,
            headers={"content-type": "application/octet-stream"},
            content=content,
            request=request,
        )

    monkeypatch.setattr(url_fetch_service, "_extract_pdf_text", lambda data: "Sniffed PDF text")
    result = await fetch_url(
        "https://8.8.8.8/doc.pdf", transport=httpx.MockTransport(octet_handler)
    )
    assert result["content_type"] == "application/pdf"
    assert result["text"] == "Sniffed PDF text"
    with pytest.raises(ValidationError, match="unsupported content type: application/octet-stream"):
        await fetch_url("https://8.8.8.8/blob.bin", transport=httpx.MockTransport(octet_handler))


async def test_fetch_url_redirects_stay_safe_and_bounded() -> None:
    seen: list[str] = []

    async def redirect_handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/final"}, request=request)
        return httpx.Response(
            200,
            headers={"content-type": "text/plain; charset=utf-8"},
            content=b"landed",
            request=request,
        )

    result = await fetch_url(
        "https://8.8.8.8/start", transport=httpx.MockTransport(redirect_handler)
    )
    assert result["url"] == "https://8.8.8.8/final"
    assert result["text"] == "landed"
    assert seen == ["https://8.8.8.8/start", "https://8.8.8.8/final"]

    seen.clear()

    async def to_private(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            302,
            headers={"location": "http://127.0.0.1/secret"},
            request=request,
        )

    with pytest.raises(ValidationError, match="private"):
        await fetch_url("https://8.8.8.8/start", transport=httpx.MockTransport(to_private))
    assert seen == ["https://8.8.8.8/start"]

    async def loop_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://8.8.8.8/again"}, request=request)

    with pytest.raises(ValidationError, match="too many redirects"):
        await fetch_url("https://8.8.8.8/start", transport=httpx.MockTransport(loop_handler))


async def test_fetch_url_rejects_private_and_non_http() -> None:
    for url in (
        "http://127.0.0.1/admin",
        "http://localhost:8000/",
        "file:///etc/passwd",
        "ftp://example.com/x",
        "http://user:pass@example.com/",
    ):
        with pytest.raises(ValidationError):
            await _ensure_safe_url(url)


async def test_resolve_public_host_ports_and_pinning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ip = "93.184.216.34"
    assert await resolve_public_host(f"http://{ip}/x") == (ip, ip, 80)
    assert await resolve_public_host(f"https://{ip}/x") == (ip, ip, 443)
    assert await resolve_public_host(f"http://{ip}:80/x") == (ip, ip, 80)
    assert await resolve_public_host(f"https://{ip}:443/x") == (ip, ip, 443)
    for url in (
        f"http://{ip}:8080/",
        f"https://{ip}:8443/",
        f"https://{ip}:22/",
        f"http://{ip}:443/",
    ):
        with pytest.raises(
            ValidationError,
            match="url port is not allowed; only 80 and 443 are permitted",
        ):
            await resolve_public_host(url)

    responses = [
        [(2, 1, 6, "", ("93.184.216.34", 0))],
        [(2, 1, 6, "", ("10.0.0.1", 0))],
    ]
    calls: list[tuple] = []

    class _FakeLoop:
        async def getaddrinfo(self, host, port, *, type):
            calls.append((host, port, type))
            return responses.pop(0) if len(responses) > 1 else responses[0]

    monkeypatch.setattr("app.services.url_fetch.asyncio.get_running_loop", lambda: _FakeLoop())
    assert await resolve_public_host("https://example.com/page") == (
        "example.com",
        "93.184.216.34",
        443,
    )
    assert calls == [("example.com", None, 1)]

    mixed = [(2, 1, 6, "", ("93.184.216.34", 0)), (2, 1, 6, "", ("10.0.0.1", 0))]

    class _MixedLoop:
        async def getaddrinfo(self, host, port, *, type):
            return mixed

    monkeypatch.setattr("app.services.url_fetch.asyncio.get_running_loop", lambda: _MixedLoop())
    with pytest.raises(ValidationError, match="private"):
        await resolve_public_host("https://example.com/")


async def test_pinned_network_backend_connects_to_pinned_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, int]] = []

    async def fake_connect(
        self,
        host,
        port,
        timeout=None,  # noqa: ASYNC109 - mirrors httpcore backend signature
        local_address=None,
        socket_options=None,
    ):
        seen.append((host, port))
        raise RuntimeError("stop")

    monkeypatch.setattr("httpcore.AnyIOBackend.connect_tcp", fake_connect)
    backend = PinnedNetworkBackend("example.com", "93.184.216.34")
    with pytest.raises(RuntimeError, match="stop"):
        await backend.connect_tcp("example.com", 443)
    assert seen == [("93.184.216.34", 443)]


async def test_fetch_url_uses_pinned_transport_keeps_host_sni_and_no_second_dns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved: list[str] = []

    async def fake_resolve(url: str) -> tuple[str, str, int]:
        resolved.append(url)
        if len(resolved) > 1:
            raise AssertionError("second DNS resolution for the same hop")
        return "example.com", "93.184.216.34", 443

    transports: list[tuple[str, str]] = []
    requests_seen: list[httpx.Request] = []

    def fake_pinned_transport(hostname: str, pinned_ip: str) -> httpx.AsyncBaseTransport:
        transports.append((hostname, pinned_ip))

        async def handler(request: httpx.Request) -> httpx.Response:
            requests_seen.append(request)
            return httpx.Response(
                200,
                headers={"content-type": "text/plain; charset=utf-8"},
                content=b"pinned ok",
                request=request,
            )

        return httpx.MockTransport(handler)

    monkeypatch.setattr(url_fetch_service, "resolve_public_host", fake_resolve)
    monkeypatch.setattr(url_fetch_service, "_pinned_transport", fake_pinned_transport)
    result = await fetch_url("https://example.com/page")
    assert result["text"] == "pinned ok"
    assert transports == [("example.com", "93.184.216.34")]
    assert resolved == ["https://example.com/page"]
    assert len(requests_seen) == 1
    request = requests_seen[0]
    assert request.headers["host"] == "example.com"
    assert request.extensions.get("sni_hostname") == "example.com"
    assert str(request.url) == "https://example.com/page"


async def test_fetch_url_rechecks_each_redirect_hop_for_port_and_privacy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            302,
            headers={"location": "http://8.8.8.8:8080/next"},
            request=request,
        )

    with pytest.raises(ValidationError, match="port is not allowed"):
        await fetch_url("https://8.8.8.8/start", transport=httpx.MockTransport(handler))
    assert seen == ["https://8.8.8.8/start"]

    seen.clear()

    async def public_to_private(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            302,
            headers={"location": "https://rebind.example/next"},
            request=request,
        )

    resolve_urls: list[str] = []

    async def fake_resolve(url: str) -> tuple[str, str, int]:
        resolve_urls.append(url)
        if len(resolve_urls) == 1:
            return "8.8.8.8", "8.8.8.8", 443
        raise ValidationError("url points to a private address")

    monkeypatch.setattr(url_fetch_service, "resolve_public_host", fake_resolve)
    with pytest.raises(ValidationError, match="private"):
        await fetch_url(
            "https://8.8.8.8/start",
            transport=httpx.MockTransport(public_to_private),
        )
    assert seen == ["https://8.8.8.8/start"]
    assert resolve_urls == ["https://8.8.8.8/start", "https://rebind.example/next"]


async def test_fetch_url_skill_maps_payload_and_validates_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []

    async def fake_fetch(url: str, *, max_chars: int = 6000, offset: int = 0, **kwargs):
        calls.append({"url": url, "max_chars": max_chars, "offset": offset})
        return {
            "url": "https://example.org/final",
            "title": "Заголовок",
            "content_type": "text/html",
            "text": "Начало текста",
            "offset": offset,
            "truncated": True,
            "next_offset": offset + 13,
        }

    monkeypatch.setattr(url_fetch_service, "fetch_url", fake_fetch)
    result = await fetch_url_skill(
        _CONTEXT, {"url": "https://example.org/", "max_chars": 1200, "offset": 40}
    )
    assert calls == [{"url": "https://example.org/", "max_chars": 1200, "offset": 40}]
    assert result.payload == {
        "url": "https://example.org/final",
        "title": "Заголовок",
        "content_type": "text/html",
        "content": "Начало текста",
        "offset": 40,
        "truncated": True,
        "next_offset": 53,
    }
    assert "offset=53" in result.summary

    async def failing_fetch(url: str, **kwargs):
        raise ValidationError("unsupported content type: application/pdf")

    monkeypatch.setattr(url_fetch_service, "fetch_url", failing_fetch)
    with pytest.raises(SkillError, match="unsupported content type"):
        await fetch_url_skill(_CONTEXT, {"url": "https://example.org/file.pdf"})

    with pytest.raises(SkillError):
        await fetch_url_skill(_CONTEXT, {"url": "https://example.org/", "max_chars": 100})
    with pytest.raises(SkillError):
        await fetch_url_skill(_CONTEXT, {"url": "https://example.org/", "offset": -1})


async def test_fetch_url_retries_transient_error_but_not_404() -> None:
    attempts: list[int] = []

    async def transient(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        if len(attempts) == 1:
            return httpx.Response(503, request=request)
        return httpx.Response(
            200,
            headers={"content-type": "text/plain; charset=utf-8"},
            content=b"after retry",
            request=request,
        )

    result = await fetch_url(
        "https://8.8.8.8/retry",
        transport=httpx.MockTransport(transient),
    )
    assert result["text"] == "after retry"
    assert len(attempts) == 2

    not_found: list[int] = []

    async def missing(request: httpx.Request) -> httpx.Response:
        not_found.append(1)
        return httpx.Response(404, request=request)

    with pytest.raises(ValidationError, match="HTTP 404"):
        await fetch_url("https://8.8.8.8/missing", transport=httpx.MockTransport(missing))
    assert len(not_found) == 1


async def test_fetch_url_skill_falls_back_to_browser_on_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import Settings
    from app.services import browser_render
    from tests.conftest import TEST_SECRET

    async def forbidden(url: str, **kwargs):
        raise ValidationError("remote server returned HTTP 403")

    async def fake_render(url: str, **kwargs):
        return {
            "url": url,
            "final_url": url,
            "title": "Rendered",
            "text": "Текст после браузера",
            "truncated": False,
        }

    monkeypatch.setattr(url_fetch_service, "fetch_url", forbidden)
    monkeypatch.setattr(browser_render, "render_page", fake_render)
    context = SkillContext(
        session=None,
        user=None,
        conversation=None,
        settings=Settings(
            environment="test",
            jwt_secret=TEST_SECRET,
            browser_url="http://browser:8100",
        ),
    )
    result = await fetch_url_skill(context, {"url": "https://example.org/blocked"})
    assert result.payload is not None
    assert result.payload["content"] == "Текст после браузера"
    assert result.payload["fallback"] == "browser"
    assert "резервный браузер" in result.summary

    # Second pages/offsets do not trigger a slow browser re-render.
    with pytest.raises(SkillError, match="HTTP 403"):
        await fetch_url_skill(context, {"url": "https://example.org/blocked", "offset": 6000})


def test_fetch_url_catalog_schema_and_description() -> None:
    skill = get_skill("fetch_url")
    assert skill is not None
    properties = skill.input_schema["properties"]
    assert properties["max_chars"]["minimum"] == 500
    assert properties["max_chars"]["maximum"] == 20000
    assert properties["max_chars"]["default"] == 6000
    assert properties["offset"]["minimum"] == 0
    assert "offset" in skill.description
    assert "SSRF" in skill.description
