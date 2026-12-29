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

import httpcore
import httpx

from app.services.errors import ValidationError

_MAX_BYTES = 3_000_000
_PDF_MAX_BYTES = 8_000_000
_PDF_MAX_PAGES = 200
_TIMEOUT = 15.0
_MAX_REDIRECTS = 3
_ALLOWED_PREFIXES = ("text/", "application/json", "application/xml", "application/xhtml")
_PDF_TYPES = frozenset({"application/pdf"})
_OCTET_TYPES = frozenset({"application/octet-stream", "binary/octet-stream"})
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


async def resolve_public_host(url: str) -> tuple[str, str, int]:
    """Validate a URL and resolve its host once to a pinned public IP.

    Returns ``(hostname, pinned_ip, port)``. Only http/https, no credentials,
    and only the default port (80 for http, 443 for https) are permitted. Every
    resolved address must be global; the first one is pinned for the TCP
    connection so a second DNS answer cannot rebind it to a private address.
    """
    parts = urlsplit(url)
    scheme = (parts.scheme or "").lower()
    host = parts.hostname
    if scheme not in ("http", "https") or not host:
        raise ValidationError("url must be an http(s) address")
    if parts.username or parts.password:
        raise ValidationError("url must not contain credentials")
    default_port = 443 if scheme == "https" else 80
    try:
        explicit_port = parts.port
    except ValueError as exc:
        raise ValidationError("url port is not allowed; only 80 and 443 are permitted") from exc
    if explicit_port is not None and explicit_port != default_port:
        raise ValidationError("url port is not allowed; only 80 and 443 are permitted")
    port = default_port

    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if _disallowed_ip(str(literal)):
            raise ValidationError("url points to a private address")
        return host, str(literal), port

    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValidationError("url host does not resolve") from exc
    if not infos:
        raise ValidationError("url host does not resolve")
    addresses: list[str] = []
    for info in infos:
        address = str(info[4][0])
        if _disallowed_ip(address):
            raise ValidationError("url points to a private address")
        addresses.append(address)
    if not addresses:
        raise ValidationError("url host does not resolve")
    # Prefer IPv4: this host has no working IPv6 route, so pinning an IPv6
    # answer (dual-stack ru.wikipedia.org etc.) makes the page hang/fail.
    ipv4 = [address for address in addresses if ":" not in address]
    pinned_ip = (ipv4 or addresses)[0]
    return host, pinned_ip, port


async def _ensure_safe_url(url: str) -> None:
    await resolve_public_host(url)


class PinnedNetworkBackend(httpcore.AnyIOBackend):
    """TCP network backend that connects to a pre-validated IP only.

    httpcore still sees the original hostname in the request URL, so the Host
    header, TLS SNI and certificate verification all use the domain name; only
    the TCP socket target is replaced with the pinned IP (no second DNS lookup).
    """

    def __init__(self, hostname: str, pinned_ip: str) -> None:
        self.hostname = hostname.rstrip(".").lower()
        self.pinned_ip = pinned_ip

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore backend protocol
        local_address: str | None = None,
        socket_options=None,
    ):
        # The transport serves exactly one validated hop, so every TCP connect
        # goes to the pinned IP even if the URL host is IDNA-normalized by httpx.
        return await super().connect_tcp(
            self.pinned_ip,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


class PinnedHTTPTransport(httpx.AsyncHTTPTransport):
    """httpx async transport wired to a PinnedNetworkBackend."""

    def __init__(self, hostname: str, pinned_ip: str) -> None:
        super().__init__(trust_env=False)
        ssl_context = self._pool._ssl_context  # noqa: SLF001 - httpcore has no public hook
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl_context,
            max_connections=10,
            max_keepalive_connections=10,
            keepalive_expiry=5.0,
            http1=True,
            http2=False,
            network_backend=PinnedNetworkBackend(hostname, pinned_ip),
        )


def _pinned_transport(hostname: str, pinned_ip: str) -> httpx.AsyncBaseTransport:
    return PinnedHTTPTransport(hostname, pinned_ip)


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


_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_FETCH_HEADERS = {
    # A browser-like UA avoids blanket 403s from sites that reject unknown bots;
    # we still identify the client honestly in the compatible token.
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 "
        "SynchroFetch/1.0 (+https://synchroai.ru)"
    ),
    "Accept": "text/html, application/xhtml+xml, application/json, application/xml, text/*, */*",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
}
_FETCH_ATTEMPTS = 2
_FETCH_RETRY_DELAY_SECONDS = 0.25
_TRANSIENT_STATUS_RE = re.compile(r"HTTP (?:429|5\d\d)\b")


def _extract_pdf_text(data: bytes) -> str:
    """Extract readable text from a fetched PDF without writing it to disk."""
    from io import BytesIO

    from pypdf import PdfReader

    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:  # noqa: BLE001 - encrypted PDF is a clear error
                raise ValidationError("PDF защищён паролем") from exc
        pages = list(reader.pages)[:_PDF_MAX_PAGES]
        chunks = [page.extract_text() or "" for page in pages]
    except ValidationError:
        raise
    except Exception as exc:  # noqa: BLE001 - malformed PDFs must not crash fetch
        raise ValidationError("не удалось извлечь текст из PDF") from exc
    text = "\n".join(chunk for chunk in chunks if chunk.strip())
    if not text.strip():
        raise ValidationError("в PDF нет извлекаемого текста")
    return text


def _retryable_fetch_error(exc: ValidationError) -> bool:
    """429/5xx responses are worth one retry; 4xx/private/type errors are not."""
    return bool(_TRANSIENT_STATUS_RE.search(str(exc)))


async def _fetch_once(
    client: httpx.AsyncClient,
    current: str,
    hostname: str,
    *,
    offset: int,
    max_chars: int,
) -> tuple[str, dict | str]:
    async with client.stream(
        "GET",
        current,
        headers=_FETCH_HEADERS,
        extensions={"sni_hostname": hostname},
    ) as response:
        if response.status_code in _REDIRECT_STATUSES:
            location = response.headers.get("location")
            if not location:
                raise ValidationError("redirect without a location")
            return "redirect", str(httpx.URL(current).join(location))
        if response.status_code >= 400:
            raise ValidationError(f"remote server returned HTTP {response.status_code}")
        raw_content_type = response.headers.get("content-type") or ""
        base_type = raw_content_type.split(";", 1)[0].strip().lower()
        is_pdf = base_type in _PDF_TYPES
        maybe_pdf = is_pdf or base_type in _OCTET_TYPES
        if base_type and not maybe_pdf and not base_type.startswith(_ALLOWED_PREFIXES):
            raise ValidationError(f"unsupported content type: {base_type}")
        max_bytes = _PDF_MAX_BYTES if maybe_pdf else _MAX_BYTES
        buffer = bytearray()
        async for chunk in response.aiter_bytes():
            buffer.extend(chunk)
            if len(buffer) > max_bytes:
                raise ValidationError("response is too large")
        data = bytes(buffer)
        if not is_pdf and base_type in _OCTET_TYPES:
            if data.lstrip()[:5] == b"%PDF-":
                is_pdf = True
            else:
                raise ValidationError(f"unsupported content type: {base_type}")
        content_type = "application/pdf" if is_pdf else (base_type or "text/plain")
        if is_pdf:
            title, full_text = "", _extract_pdf_text(data)
        else:
            decoded = decode_bytes(data, raw_content_type)
            if content_type in _HTML_TYPES or content_type.startswith("application/xhtml"):
                title, full_text = extract_readable_html(decoded)
            else:
                title, full_text = "", decoded
        text, truncated, next_offset = paginate_text(full_text, offset=offset, max_chars=max_chars)
        final_url = str(response.url) if response.url else current
        return "result", {
            "url": final_url,
            "title": title,
            "content_type": content_type,
            "text": text,
            "offset": offset,
            "truncated": truncated,
            "next_offset": next_offset,
        }


async def fetch_url(
    url: str,
    *,
    max_chars: int = 6000,
    offset: int = 0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict:
    """Fetch a public URL and return a structured, paginated readable result.

    Each hop resolves and validates the target once, then (unless an explicit
    test transport was supplied) uses a fresh pinned transport connected to the
    validated IP with the original hostname kept for Host/SNI.
    """
    if offset < 0:
        raise ValidationError("offset must be >= 0")
    if max_chars < 1:
        raise ValidationError("max_chars must be >= 1")
    current = url
    external_client: httpx.AsyncClient | None = None
    if transport is not None:
        external_client = httpx.AsyncClient(
            timeout=_TIMEOUT,
            follow_redirects=False,
            transport=transport,
        )
    try:
        for _ in range(_MAX_REDIRECTS + 1):
            hostname, pinned_ip, _port = await resolve_public_host(current)
            kind = ""
            payload: dict | str = ""
            for attempt in range(_FETCH_ATTEMPTS):
                try:
                    if external_client is not None:
                        kind, payload = await _fetch_once(
                            external_client,
                            current,
                            hostname,
                            offset=offset,
                            max_chars=max_chars,
                        )
                    else:
                        hop_transport = _pinned_transport(hostname, pinned_ip)
                        async with httpx.AsyncClient(
                            timeout=_TIMEOUT,
                            follow_redirects=False,
                            transport=hop_transport,
                        ) as client:
                            kind, payload = await _fetch_once(
                                client,
                                current,
                                hostname,
                                offset=offset,
                                max_chars=max_chars,
                            )
                    break
                except ValidationError as exc:
                    if attempt + 1 < _FETCH_ATTEMPTS and _retryable_fetch_error(exc):
                        await asyncio.sleep(_FETCH_RETRY_DELAY_SECONDS)
                        continue
                    raise
                except (httpx.HTTPError, OSError) as exc:
                    # Transient timeouts/connection resets: one retry, then a
                    # clear model-facing error instead of a generic tool crash.
                    if attempt + 1 < _FETCH_ATTEMPTS:
                        await asyncio.sleep(_FETCH_RETRY_DELAY_SECONDS)
                        continue
                    raise ValidationError(
                        "не удалось загрузить страницу: сайт не ответил или недоступен"
                    ) from exc
            if kind == "redirect":
                current = str(payload)
                continue
            assert isinstance(payload, dict)
            return payload
    finally:
        if external_client is not None:
            await external_client.aclose()
    raise ValidationError("too many redirects")


async def fetch_text(url: str, *, max_chars: int = 3500) -> tuple[str, bool]:
    """Backward-compatible wrapper returning ``(text, truncated)``."""
    result = await fetch_url(url, max_chars=max_chars, offset=0)
    return result["text"], bool(result["truncated"])
