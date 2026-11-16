from __future__ import annotations

import httpx

from app.services import news as news_service

RSS_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test feed</title>
    <item>
      <title>First story</title>
      <link>https://example.com/a</link>
      <description>Hello &amp; welcome</description>
      <pubDate>Mon, 16 Nov 2026 09:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Second story</title>
      <link>https://example.com/b</link>
      <description>Another one</description>
    </item>
  </channel>
</rss>
"""

ATOM_SAMPLE = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Atom feed</title>
  <entry>
    <title>Atom story</title>
    <link href="https://example.org/x"/>
    <summary>Atom summary</summary>
    <updated>2026-11-16T10:00:00Z</updated>
  </entry>
</feed>
"""


def test_parse_feed_rss_and_atom() -> None:
    rss = news_service.parse_feed(RSS_SAMPLE)
    assert [entry["title"] for entry in rss] == ["First story", "Second story"]
    assert rss[0]["url"] == "https://example.com/a"
    assert rss[0]["summary"] == "Hello & welcome"
    assert rss[0]["published"] is not None

    atom = news_service.parse_feed(ATOM_SAMPLE)
    assert len(atom) == 1
    assert atom[0]["title"] == "Atom story"
    assert atom[0]["url"] == "https://example.org/x"


async def test_news_sources_fetch_dedup_digest(
    client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    async def fake_safe(url: str) -> None:  # noqa: ANN001
        return None

    async def fake_fetch(url: str) -> bytes:  # noqa: ANN001
        return RSS_SAMPLE

    monkeypatch.setattr(news_service, "_ensure_safe_url", fake_safe)
    monkeypatch.setattr(news_service, "_fetch_raw", fake_fetch)

    created = await client.post(
        "/api/v1/news/sources",
        json={"name": "Test", "url": "https://example.com/feed", "topics": ["tech"]},
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["id"]

    first = await client.post("/api/v1/news/fetch", headers=owner["headers"])
    assert first.status_code == 200
    assert first.json()["created"] == 2
    assert first.json()["duplicates"] == 0

    # The same entries again must be deduplicated, not stored twice.
    second = await client.post("/api/v1/news/fetch", headers=owner["headers"])
    assert second.json()["created"] == 0
    assert second.json()["duplicates"] == 2

    items = await client.get("/api/v1/news/items", headers=owner["headers"])
    assert items.status_code == 200
    assert items.json()["total"] == 2
    first_item = items.json()["items"][0]
    assert first_item["topics"] == ["tech"]

    digest = await client.get("/api/v1/news/digest", headers=owner["headers"])
    assert digest.status_code == 200
    sections = digest.json()["sections"]
    assert sections[0]["topic"] == "tech"
    assert len(sections[0]["items"]) == 2

    read = await client.patch(
        f"/api/v1/news/items/{first_item['id']}",
        json={"read": True},
        headers=owner["headers"],
    )
    assert read.status_code == 200
    assert read.json()["read"] is True

    removed = await client.delete(f"/api/v1/news/sources/{source_id}", headers=owner["headers"])
    assert removed.status_code == 204


async def test_news_source_requires_url(
    client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    async def fake_safe(url: str) -> None:  # noqa: ANN001
        return None

    monkeypatch.setattr(news_service, "_ensure_safe_url", fake_safe)
    bad = await client.post(
        "/api/v1/news/sources",
        json={"name": "No url", "kind": "rss"},
        headers=owner["headers"],
    )
    assert bad.status_code == 422
