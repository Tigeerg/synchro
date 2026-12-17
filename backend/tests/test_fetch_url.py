"""Readable fetch_url: charset detection, HTML extraction, paging, SSRF-safe mocks."""

from __future__ import annotations

import httpx
import pytest

from app.services import url_fetch as url_fetch_service
from app.services.errors import ValidationError
from app.services.url_fetch import (
    _ensure_safe_url,
    decode_bytes,
    detect_charset,
    extract_readable_html,
    fetch_url,
    paginate_text,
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
