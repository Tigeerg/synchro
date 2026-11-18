"""P1.1: document viewer endpoints are rate limited per client."""

from __future__ import annotations

import httpx

from app.core.rate_limit import InMemoryRateLimiter


async def test_project_file_download_rate_limited(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    original = app.state.doc_rate_limiter
    app.state.doc_rate_limiter = InMemoryRateLimiter(max_attempts=2, window_seconds=300)
    try:
        project = await client.post(
            "/api/v1/projects", json={"name": "Rate limit"}, headers=owner["headers"]
        )
        project_id = project.json()["id"]
        uploaded = await client.post(
            f"/api/v1/projects/{project_id}/files",
            files={"file": ("a.txt", b"hello", "text/plain")},
            headers=owner["headers"],
        )
        assert uploaded.status_code in (200, 201), uploaded.text
        file_id = uploaded.json()["id"]

        first = await client.get(
            f"/api/v1/projects/{project_id}/files/{file_id}", headers=owner["headers"]
        )
        second = await client.get(
            f"/api/v1/projects/{project_id}/files/{file_id}", headers=owner["headers"]
        )
        third = await client.get(
            f"/api/v1/projects/{project_id}/files/{file_id}", headers=owner["headers"]
        )
        assert first.status_code == 200
        assert second.status_code == 200
        assert third.status_code == 429
    finally:
        app.state.doc_rate_limiter = original
