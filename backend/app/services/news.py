from __future__ import annotations

import asyncio
import hashlib
import html
import ipaddress
import re
import socket
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx
from defusedxml import ElementTree as DefusedET
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.news_item import NewsItem
from app.models.news_source import NewsSource
from app.models.user import User
from app.schemas.news import (
    NewsDigest,
    NewsDigestSection,
    NewsFetchResult,
    NewsItemRead,
    NewsSourceCreate,
    NewsSourceUpdate,
)
from app.services.errors import NotFoundError, ValidationError

_MAX_BYTES = 2 * 1024 * 1024
_TIMEOUT = 15.0
_MAX_REDIRECTS = 3
_TAG_RE = re.compile(r"<[^>]+>")


def _now() -> datetime:
    return datetime.now(UTC)


def _disallowed_ip(value: str) -> bool:
    try:
        addr = ipaddress.ip_address(value)
    except ValueError:
        return True
    # Positive allow-list: also blocks shared CGNAT (100.64.0.0/10).
    return not addr.is_global


async def _ensure_safe_url(url: str) -> None:
    """Allow only http(s) URLs whose host resolves to a public address (SSRF)."""
    parts = urlsplit(url)
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host:
        raise ValidationError("news source url must be an http(s) address")
    try:
        literal = str(ipaddress.ip_address(host))
    except ValueError:
        literal = None
    if literal is not None:
        if _disallowed_ip(literal):
            raise ValidationError("news source url points to a private address")
        return
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValidationError("news source host does not resolve") from exc
    for info in infos:
        if _disallowed_ip(info[4][0]):
            raise ValidationError("news source url points to a private address")


async def _fetch_raw(url: str) -> bytes:
    """Fetch a feed with a bounded size, timeout and hop-by-hop SSRF checks."""
    current = url
    async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False) as client:
        for _ in range(_MAX_REDIRECTS + 1):
            await _ensure_safe_url(current)
            async with client.stream(
                "GET", current, headers={"User-Agent": "SynchroNews/1.0"}
            ) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        raise ValidationError("feed redirected without a location")
                    current = str(httpx.URL(current).join(location))
                    continue
                if resp.status_code >= 400:
                    raise ValidationError(f"feed returned HTTP {resp.status_code}")
                buffer = bytearray()
                async for chunk in resp.aiter_bytes():
                    buffer.extend(chunk)
                    if len(buffer) > _MAX_BYTES:
                        raise ValidationError("feed is too large")
                return bytes(buffer)
    raise ValidationError("too many redirects while fetching the feed")


def _clean_text(value: str | None, *, limit: int = 1000) -> str | None:
    if not value:
        return None
    text = html.unescape(_TAG_RE.sub(" ", value))
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return None
    return text[:limit]


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    try:
        parsed = parsedate_to_datetime(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    except (TypeError, ValueError, IndexError):
        pass
    try:
        iso = raw.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(iso)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    except ValueError:
        return None


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _child_text(element, *names: str) -> str | None:
    for child in element:
        if _localname(child.tag) in names and child.text:
            return child.text
    return None


def _atom_link(element) -> str | None:
    for child in element:
        if _localname(child.tag) == "link":
            href = child.attrib.get("href")
            if href:
                return href
            if child.text:
                return child.text
    return None


def parse_feed(raw: bytes) -> list[dict]:
    """Parse an RSS 2.0 or Atom feed into a list of {title,url,summary,published}."""
    try:
        root = DefusedET.fromstring(raw)
    except Exception as exc:  # noqa: BLE001 - defusedxml raises several types
        raise ValidationError("feed is not valid RSS/Atom XML") from exc

    entries: list[dict] = []
    if _localname(root.tag) == "feed":
        for entry in root:
            if _localname(entry.tag) != "entry":
                continue
            title = _clean_text(_child_text(entry, "title"), limit=500)
            link = _atom_link(entry)
            summary = _clean_text(_child_text(entry, "summary", "content"))
            published = _parse_date(_child_text(entry, "updated", "published"))
            if title:
                entries.append(
                    {"title": title, "url": link, "summary": summary, "published": published}
                )
        return entries

    channel = None
    for child in root:
        if _localname(child.tag) == "channel":
            channel = child
            break
    source = channel if channel is not None else root
    for item in source:
        if _localname(item.tag) not in ("item", "entry"):
            continue
        title = _clean_text(_child_text(item, "title"), limit=500)
        link = _child_text(item, "link") or _atom_link(item)
        summary = _clean_text(_child_text(item, "description", "summary"))
        published = _parse_date(_child_text(item, "pubDate", "published", "updated"))
        if title:
            entries.append(
                {"title": title, "url": link, "summary": summary, "published": published}
            )
    return entries


def _dedup_hash(title: str, url: str | None) -> str:
    material = f"{title.strip().lower()}|{(url or '').strip()}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _match_topics(source: NewsSource, title: str, summary: str | None) -> list[str]:
    topics = list(source_topics(source))
    if not topics:
        return []
    haystack = f"{title} {summary or ''}".lower()
    matched = [topic for topic in topics if topic.lower() in haystack]
    # No keyword hit: keep the source's own topics so the item still reaches the
    # right digest section instead of vanishing.
    return matched or topics


def source_topics(source: NewsSource) -> list[str]:
    return [str(topic) for topic in (source.topics or []) if str(topic).strip()]


async def get_owned_source(session: AsyncSession, user: User, source_id) -> NewsSource:
    source = await session.get(NewsSource, source_id)
    if source is None or source.user_id != user.id:
        raise NotFoundError("news source not found")
    return source


async def list_sources(session: AsyncSession, user: User) -> list[NewsSource]:
    rows = await session.scalars(
        select(NewsSource)
        .where(NewsSource.user_id == user.id)
        .order_by(NewsSource.created_at.asc())
    )
    return list(rows)


async def create_source(session: AsyncSession, user: User, payload: NewsSourceCreate) -> NewsSource:
    if payload.kind == "rss":
        if not payload.url:
            raise ValidationError("an RSS source needs a url")
        await _ensure_safe_url(payload.url)
    source = NewsSource(
        user_id=user.id,
        kind=payload.kind,
        name=payload.name.strip(),
        url=payload.url.strip() if payload.url else None,
        topics=payload.topics,
        enabled=payload.enabled,
    )
    session.add(source)
    await session.commit()
    await session.refresh(source)
    return source


async def update_source(
    session: AsyncSession, user: User, source_id, payload: NewsSourceUpdate
) -> NewsSource:
    source = await get_owned_source(session, user, source_id)
    data = payload.model_dump(exclude_unset=True)
    if "url" in data and data["url"]:
        await _ensure_safe_url(data["url"])
    for field, value in data.items():
        setattr(source, field, value)
    await session.commit()
    await session.refresh(source)
    return source


async def delete_source(session: AsyncSession, user: User, source_id) -> None:
    source = await get_owned_source(session, user, source_id)
    await session.delete(source)
    await session.commit()


async def _store_entries(
    session: AsyncSession, user: User, source: NewsSource, entries: list[dict]
) -> tuple[int, int]:
    """Insert new entries, skipping duplicates. Returns (created, duplicates)."""
    created = 0
    duplicates = 0
    for entry in entries:
        title = entry["title"]
        url = entry.get("url")
        digest = _dedup_hash(title, url)
        exists = await session.scalar(
            select(NewsItem.id).where(NewsItem.user_id == user.id, NewsItem.dedup_hash == digest)
        )
        if exists is not None:
            duplicates += 1
            continue
        item = NewsItem(
            user_id=user.id,
            source_id=source.id,
            url=url,
            title=title,
            summary=entry.get("summary"),
            published_at=entry.get("published"),
            dedup_hash=digest,
            topics=_match_topics(source, title, entry.get("summary")),
            read=False,
        )
        try:
            # SAVEPOINT: a duplicate rolls back only this insert, never the whole
            # batch or the source's last_fetched_at update.
            async with session.begin_nested():
                session.add(item)
                await session.flush()
            created += 1
        except IntegrityError:
            duplicates += 1
    return created, duplicates


async def fetch_source(session: AsyncSession, user: User, source: NewsSource) -> NewsFetchResult:
    result = NewsFetchResult()
    if source.kind != "rss" or not source.url:
        result.errors.append(f"{source.name}: only RSS sources are fetched for now")
        return result
    try:
        raw = await _fetch_raw(source.url)
        entries = parse_feed(raw)
    except ValidationError as exc:
        result.errors.append(f"{source.name}: {exc}")
        return result
    source.last_fetched_at = _now()
    created, duplicates = await _store_entries(session, user, source, entries)
    await session.commit()
    result.fetched += len(entries)
    result.created += created
    result.duplicates += duplicates
    return result


async def fetch_all(session: AsyncSession, user: User) -> NewsFetchResult:
    total = NewsFetchResult()
    sources = await list_sources(session, user)
    for source in sources:
        if not source.enabled:
            continue
        result = await fetch_source(session, user, source)
        total.fetched += result.fetched
        total.created += result.created
        total.duplicates += result.duplicates
        total.errors.extend(result.errors)
    return total


async def list_items(
    session: AsyncSession,
    user: User,
    *,
    topic: str | None = None,
    unread_only: bool = False,
    source_id=None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[NewsItem], int]:
    limit = max(1, min(limit, 200))
    conditions = [NewsItem.user_id == user.id]
    if unread_only:
        conditions.append(NewsItem.read.is_(False))
    if source_id is not None:
        conditions.append(NewsItem.source_id == source_id)
    order = (NewsItem.published_at.desc().nullslast(), NewsItem.created_at.desc())
    if topic:
        # Topic lives in a JSON list; filter before pagination so `total` and the
        # page agree (portable across SQLite/PostgreSQL).
        needle = topic.strip().lower()
        all_rows = list(await session.scalars(select(NewsItem).where(*conditions).order_by(*order)))
        filtered = [
            item for item in all_rows if any(needle == str(t).lower() for t in (item.topics or []))
        ]
        return filtered[offset : offset + limit], len(filtered)
    total = await session.scalar(select(func.count(NewsItem.id)).where(*conditions)) or 0
    rows = await session.scalars(
        select(NewsItem).where(*conditions).order_by(*order).limit(limit).offset(offset)
    )
    return list(rows), total


async def mark_read(session: AsyncSession, user: User, item_id, read: bool) -> NewsItem:
    item = await session.get(NewsItem, item_id)
    if item is None or item.user_id != user.id:
        raise NotFoundError("news item not found")
    item.read = read
    await session.commit()
    await session.refresh(item)
    return item


def item_to_read(item: NewsItem) -> NewsItemRead:
    return NewsItemRead(
        id=item.id,
        source_id=item.source_id,
        url=item.url,
        title=item.title,
        summary=item.summary,
        published_at=item.published_at,
        topics=list(item.topics) if item.topics else None,
        read=item.read,
        created_at=item.created_at,
    )


async def build_digest(
    session: AsyncSession,
    user: User,
    *,
    topics: list[str] | None = None,
    limit: int = 60,
) -> NewsDigest:
    items, _ = await list_items(session, user, unread_only=False, limit=limit)
    sections: dict[str, list[NewsItem]] = {}
    wanted = [t.strip().lower() for t in (topics or []) if t.strip()]
    for item in items:
        item_topics = [str(t) for t in (item.topics or []) if str(t).strip()]
        applicable = item_topics or []
        if wanted:
            applicable = [t for t in item_topics if t.lower() in wanted]
            if not applicable:
                continue
        if not applicable:
            sections.setdefault("", []).append(item)
        else:
            for topic in applicable:
                sections.setdefault(topic, []).append(item)
    built = [
        NewsDigestSection(topic=topic, items=[item_to_read(i) for i in group])
        for topic, group in sections.items()
    ]
    built.sort(key=lambda section: (section.topic == "", section.topic.lower()))
    total = sum(len(section.items) for section in built)
    return NewsDigest(sections=built, total=total)
