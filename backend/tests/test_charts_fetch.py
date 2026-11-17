from __future__ import annotations

from app.services.errors import ValidationError
from app.services.url_fetch import _ensure_safe_url
from app.skills.charts import render_chart_svg
from app.skills.handlers import _sanitize_svg


def test_render_line_chart() -> None:
    svg = render_chart_svg(
        title="Население мира",
        chart_type="line",
        labels=["2005", "2010", "2015", "2020", "2025"],
        series=[{"name": "Мужчины", "values": [3.1, 3.4, 3.7, 3.9, 4.1]}],
        y_label="млрд",
    )
    assert svg.startswith("<svg")
    assert "Население мира" in svg
    assert "Мужчины" in svg
    assert "<polyline" in svg
    assert "2020" in svg
    assert "<script" not in svg


def test_render_bar_chart_multiple_series() -> None:
    svg = render_chart_svg(
        title="Сравнение",
        chart_type="bar",
        labels=["A", "B"],
        series=[
            {"name": "2020", "values": [10, 20]},
            {"name": "2025", "values": [12, 25]},
        ],
    )
    assert svg.count("<rect") >= 4
    assert "2020" in svg and "2025" in svg


def test_sanitize_svg_strips_html_comments() -> None:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        '<!-- gridlines --><rect x="0" y="0" width="10" height="10"/></svg>'
    )
    cleaned = _sanitize_svg(svg)
    assert "<!--" not in cleaned
    assert "<rect" in cleaned


async def test_fetch_url_rejects_private_and_non_http() -> None:
    for url in (
        "http://127.0.0.1/admin",
        "http://localhost:8000/",
        "file:///etc/passwd",
        "ftp://example.com/x",
        "http://user:pass@example.com/",
    ):
        try:
            await _ensure_safe_url(url)
        except ValidationError:
            continue
        raise AssertionError(f"expected rejection for {url}")
