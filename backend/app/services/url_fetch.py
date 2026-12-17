"""SSRF-safe URL fetch for the assistant with readable HTML extraction and paging.

The model can pull JSON/XML/text/HTML data without a browser: only http(s),
public IPs, bounded redirects, size and timeout. No auth headers, no cookies,
no credentials in the URL. HTML is converted to readable text (title + main
content, scripts/styles/navigation removed) with charset detection from the
Content-Type header or `<meta charset>` (UTF-8/windows-1251/koi8-r and other
stdlib codecs).
"""

from __future__ import annotations

import asyncio
import codecs
import html as html_stdlib
import ipaddress
import re
import socket
from urllib.parse import urlsplit

import httpx

from app.services.errors import ValidationError

_MAX_BYTES = 3_000_000
_TIMEOUT = 15.0
_MAX_REDIRECTS = 3
_ALLOWED_PREFIXES = ("text/", "application/json", "application/xml", "application/xhtml")
_HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_MIN_MAIN_CHARS = 20
_META_CHARSET_RE = re.compile(
    rb"<meta[^>]+charset\s*=\s*[\"']?\s*([A-Za-z0-9._:-]+)", re.IGNORECASE
)
_XML_ENCODING_RE = re.compile(
    rb"<\?xml[^>]+encoding\s*=\s*[\"']\s*([A-Za-z0-9._:-]+)", re.IGNORECASE
)
_HEADER_CHARSET_RE = re.compile(r"charset\s*=\s*[\"']?\s*([A-Za-z0-9._:-]+)", re.IGNORECASE)

_BLOCK_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "ul",
    }
)


def _disallowed_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return True
    # `is_global` is the positive allow-list: it excludes private/loopback/
    # link-local/reserved/multicast AND shared CGNAT space (100.64.0.0/10) that a
    # blacklist of `is_private` alone misses.
    return not address.is_global


async def _ensure_safe_url(url: str) -> None:
    parts = urlsplit(url)
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host:
        raise ValidationError("url must be an http(s) address")
    if parts.username or parts.password:
        raise ValidationError("url must not contain credentials")
    try:
        literal = str(ipaddress.ip_address(host))
    except ValueError:
        literal = None
    if literal is not None:
        if _disallowed_ip(literal):
            raise ValidationError("url points to a private address")
        return
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValidationError("url host does not resolve") from exc
    for info in infos:
        if _disallowed_ip(info[4][0]):
            raise ValidationError("url points to a private address")


# --- decoding -------------------------------------------------------------------


def _valid_codec(name: str | None) -> str | None:
    if not name:
        return None
    candidate = name.strip().strip("\"'").strip().lower()
    if not candidate:
        return None
    try:
        return codecs.lookup(candidate).name
    except LookupError:
        return None


def detect_charset(data: bytes, content_type: str = "") -> str:
    """Pick a decode charset: Content-Type -> meta/XML declaration -> UTF-8."""
    header_match = _HEADER_CHARSET_RE.search(content_type or "")
    if header_match:
        codec = _valid_codec(header_match.group(1))
        if codec:
            return codec
    head = data[:16_384]
    for pattern in (_META_CHARSET_RE, _XML_ENCODING_RE):
        match = pattern.search(head)
        if match:
            raw_name = match.group(1).decode("ascii", errors="ignore")
            codec = _valid_codec(raw_name)
            if codec:
                return codec
    if data.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    return "utf-8"


def decode_bytes(data: bytes, content_type: str = "") -> str:
    """Decode response bytes using header/meta charset with replacement."""
    charset = detect_charset(data, content_type)
    try:
        return data.decode(charset, errors="replace")
    except (LookupError, UnicodeDecodeError):
        return data.decode("utf-8", errors="replace")


# --- readable HTML --------------------------------------------------------------


def _remove_preserving_tail(element) -> bool:
    parent = element.getparent()
    if parent is None:
        return False
    tail = element.tail
    if tail:
        previous = element.getprevious()
        if previous is not None:
            previous.tail = (previous.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail
    parent.remove(element)
    return True


def _strip_tags(root, tags: frozenset[str]) -> None:
    """Remove elements matching ``tags`` while preserving their trailing text."""
    for element in list(root.iter()):
        if not isinstance(element.tag, str):
            continue
        if element.tag.lower() not in tags:
            continue
        ancestor = element.getparent()
        under_removed = False
        while ancestor is not None:
            if (
                ancestor is not root
                and isinstance(ancestor.tag, str)
                and ancestor.tag.lower() in tags
            ):
                under_removed = True
                break
            ancestor = ancestor.getparent()
        if not under_removed:
            _remove_preserving_tail(element)


def _strip_by_role(root, roles: frozenset[str]) -> None:
    for element in list(root.iter()):
        if not isinstance(element.tag, str):
            continue
        if (element.get("role") or "").strip().lower() not in roles:
            continue
        _remove_preserving_tail(element)


def _strip_outer_headers(root) -> None:
    for element in list(root.iter()):
        if not isinstance(element.tag, str) or element.tag.lower() != "header":
            continue
        ancestor = element.getparent()
        inside_main = False
        while ancestor is not None:
            if isinstance(ancestor.tag, str) and ancestor.tag.lower() in {"article", "main"}:
                inside_main = True
                break
            ancestor = ancestor.getparent()
        if not inside_main:
            _remove_preserving_tail(element)


def _element_text(root) -> str:
    parts: list[str] = []

    def visit(element) -> None:
        tag = element.tag.lower() if isinstance(element.tag, str) else ""
        if tag in _BLOCK_TAGS:
            parts.append("\n")
        if element.text:
            parts.append(element.text)
        for child in element:
            if isinstance(child.tag, str):
                visit(child)
            if child.tail:
                parts.append(child.tail)
        if tag in _BLOCK_TAGS:
            parts.append("\n")

    visit(root)
    raw = "".join(parts).replace("\xa0", " ")
    lines: list[str] = []
    for line in raw.splitlines():
        cleaned = re.sub(r"[ \t\r\f\v]+", " ", line).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def _extract_title(document) -> str:
    title_element = document.find(".//title")
    if title_element is None:
        return ""
    return " ".join("".join(title_element.itertext()).split())


def _collapse_plain_html(html_text: str) -> str:
    text = re.sub(r"<[^>]+>", "\n", html_text or "")
    text = html_stdlib.unescape(text)
    lines: list[str] = []
    for line in text.splitlines():
        cleaned = re.sub(r"\s+", " ", line).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def extract_readable_html(html_text: str) -> tuple[str, str]:
    """Return ``(title, readable_text)`` with scripts/styles/nav/footer removed."""
    from lxml import etree
    from lxml import html as lxml_html

    parser = etree.HTMLParser(recover=True, no_network=True)
    try:
        document = lxml_html.fromstring(html_text or "", parser=parser)
    except Exception:  # noqa: BLE001 - extremely broken markup falls back safely
        return "", _collapse_plain_html(html_text)

    title = _extract_title(document)
    _strip_tags(
        document,
        frozenset({"script", "style", "noscript", "template", "svg"}),
    )
    _strip_outer_headers(document)
    _strip_tags(document, frozenset({"nav", "footer", "aside"}))
    _strip_by_role(document, frozenset({"navigation", "contentinfo", "complementary"}))

    candidates: list[tuple[int, object]] = []
    for element in document.iter():
        if not isinstance(element.tag, str):
            continue
        if element.tag.lower() not in {"article", "main"}:
            continue
        candidates.append((len(_element_text(element)), element))
    best_len = 0
    best_element = None
    for length, element in candidates:
        if length > best_len:
            best_len = length
            best_element = element
    if best_element is not None and best_len >= _MIN_MAIN_CHARS:
        root = best_element
    else:
        body = document.find(".//body")
        root = body if body is not None else document
    return title, _element_text(root)


# --- paging and fetching --------------------------------------------------------


def paginate_text(
    text: str, *, offset: int = 0, max_chars: int = 6000
) -> tuple[str, bool, int | None]:
    """Slice ``text`` into a page; returns (chunk, truncated, next_offset)."""
    if offset < 0:
        raise ValidationError("offset must be >= 0")
    if max_chars < 1:
        raise ValidationError("max_chars must be >= 1")
    total = len(text)
    start = min(offset, total)
    chunk = text[start : start + max_chars]
    end = start + len(chunk)
    next_offset = end if end < total else None
    return chunk, next_offset is not None, next_offset


async def fetch_url(
    url: str,
    *,
    max_chars: int = 6000,
    offset: int = 0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict:
    """Fetch a public URL and return a structured, paginated readable result."""
    if offset < 0:
        raise ValidationError("offset must be >= 0")
    if max_chars < 1:
        raise ValidationError("max_chars must be >= 1")
    current = url
    async with httpx.AsyncClient(
        timeout=_TIMEOUT,
        follow_redirects=False,
        transport=transport,
    ) as client:
        for _ in range(_MAX_REDIRECTS + 1):
            await _ensure_safe_url(current)
            async with client.stream(
                "GET",
                current,
                headers={
                    "User-Agent": "SynchroFetch/1.0",
                    "Accept": "text/html, application/xhtml+xml, application/json, "
                    "application/xml, text/*, */*",
                },
            ) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location")
                    if not location:
                        raise ValidationError("redirect without a location")
                    current = str(httpx.URL(current).join(location))
                    continue
                if response.status_code >= 400:
                    raise ValidationError(f"remote server returned HTTP {response.status_code}")
                raw_content_type = response.headers.get("content-type") or ""
                base_type = raw_content_type.split(";", 1)[0].strip().lower()
                if base_type and not base_type.startswith(_ALLOWED_PREFIXES):
                    raise ValidationError(f"unsupported content type: {base_type}")
                buffer = bytearray()
                async for chunk in response.aiter_bytes():
                    buffer.extend(chunk)
                    if len(buffer) > _MAX_BYTES:
                        raise ValidationError("response is too large")
                data = bytes(buffer)
                decoded = decode_bytes(data, raw_content_type)
                content_type = base_type or "text/plain"
                if content_type in _HTML_TYPES or content_type.startswith("application/xhtml"):
                    title, full_text = extract_readable_html(decoded)
                else:
                    title, full_text = "", decoded
                text, truncated, next_offset = paginate_text(
                    full_text, offset=offset, max_chars=max_chars
                )
                final_url = str(response.url) if response.url else current
                return {
                    "url": final_url,
                    "title": title,
                    "content_type": content_type,
                    "text": text,
                    "offset": offset,
                    "truncated": truncated,
                    "next_offset": next_offset,
                }
    raise ValidationError("too many redirects")


async def fetch_text(url: str, *, max_chars: int = 3500) -> tuple[str, bool]:
    """Backward-compatible wrapper returning ``(text, truncated)``."""
    result = await fetch_url(url, max_chars=max_chars, offset=0)
    return result["text"], bool(result["truncated"])
