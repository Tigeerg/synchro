"""Server-side chart rendering (SVG) for the assistant.

The model supplies only a compact data spec (title, labels, series); the server
draws a clean SVG the same way, instead of asking the model to emit a huge
hand-authored SVG (which is what used to hit the output-token limit). Mirrors
the "let the tool do the drawing" approach of code-executing agents.
"""

from __future__ import annotations

from html import escape

CHART_COLORS = ("#4aa3c7", "#d98cae", "#6cb98a", "#d9a441", "#9a8bd6")

_WIDTH = 900
_HEIGHT = 520
_LEFT = 74
_RIGHT = 28
_TOP = 64
_BOTTOM = 78


def _fmt(value: float) -> str:
    """Compact axis label (1.2k / 3.4M / plain)."""
    magnitude = abs(value)
    for threshold, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if magnitude >= threshold:
            scaled = value / threshold
            text = f"{scaled:.1f}".rstrip("0").rstrip(".")
            return f"{text}{suffix}"
    if magnitude >= 100:
        return f"{value:.0f}"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _escape(text: str) -> str:
    return escape(text, quote=True)


def render_chart_svg(
    *,
    title: str,
    chart_type: str,
    labels: list[str],
    series: list[dict],
    y_label: str | None = None,
    x_label: str | None = None,
) -> str:
    """Render a line or bar chart as a standalone SVG string."""
    values_all = [float(value) for item in series for value in item["values"]]
    vmin = min(0.0, min(values_all))
    vmax = max(values_all)
    if vmax == vmin:
        vmax = vmin + 1.0
    span = vmax - vmin

    plot_w = _WIDTH - _LEFT - _RIGHT
    plot_h = _HEIGHT - _TOP - _BOTTOM
    base_y = _TOP + plot_h - (0 - vmin) / span * plot_h

    def x_at(index: int) -> float:
        if len(labels) <= 1:
            return _LEFT + plot_w / 2
        return _LEFT + index / (len(labels) - 1) * plot_w

    def y_at(value: float) -> float:
        return _TOP + plot_h - (value - vmin) / span * plot_h

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_WIDTH} {_HEIGHT}" '
        f'width="{_WIDTH}" height="{_HEIGHT}" role="img" '
        f'aria-label="{_escape(title)}">',
        f'<rect width="{_WIDTH}" height="{_HEIGHT}" fill="#0f1720"/>',
        f'<text x="{_LEFT}" y="34" fill="#eaf0f7" font-family="Inter, Segoe UI, sans-serif" '
        f'font-size="20" font-weight="600">{_escape(title)}</text>',
    ]

    # Horizontal grid + y labels.
    for step in range(6):
        value = vmin + span * step / 5
        y = y_at(value)
        parts.append(
            f'<line x1="{_LEFT}" y1="{y:.1f}" x2="{_LEFT + plot_w}" y2="{y:.1f}" '
            f'stroke="#2b3540" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{_LEFT - 10}" y="{y + 4:.1f}" fill="#a5b2bf" '
            f'font-family="Inter, Segoe UI, sans-serif" font-size="12" '
            f'text-anchor="end">{_fmt(value)}</text>'
        )

    # Axes.
    parts.append(
        f'<line x1="{_LEFT}" y1="{base_y:.1f}" x2="{_LEFT + plot_w}" y2="{base_y:.1f}" '
        f'stroke="#5b6b7a" stroke-width="1.4"/>'
    )
    parts.append(
        f'<line x1="{_LEFT}" y1="{_TOP}" x2="{_LEFT}" y2="{_TOP + plot_h}" '
        f'stroke="#5b6b7a" stroke-width="1.4"/>'
    )

    # X labels (thin out when crowded).
    stride = max(1, len(labels) // 14)
    for index, label in enumerate(labels):
        if index % stride != 0 and index != len(labels) - 1:
            continue
        x = x_at(index) if chart_type == "line" else _LEFT + (index + 0.5) / len(labels) * plot_w
        parts.append(
            f'<text x="{x:.1f}" y="{_TOP + plot_h + 24}" fill="#a5b2bf" '
            f'font-family="Inter, Segoe UI, sans-serif" font-size="12" '
            f'text-anchor="middle">{_escape(str(label))}</text>'
        )

    if x_label:
        parts.append(
            f'<text x="{_LEFT + plot_w / 2}" y="{_TOP + plot_h + 56}" fill="#a5b2bf" '
            f'font-family="Inter, Segoe UI, sans-serif" font-size="12" '
            f'text-anchor="middle">{_escape(x_label)}</text>'
        )
    if y_label:
        parts.append(
            f'<text x="18" y="{_TOP + plot_h / 2}" fill="#a5b2bf" '
            f'font-family="Inter, Segoe UI, sans-serif" font-size="12" '
            f'text-anchor="middle" transform="rotate(-90 18 {_TOP + plot_h / 2})">'
            f"{_escape(y_label)}</text>"
        )

    if chart_type == "bar":
        group_w = plot_w / len(labels)
        bar_w = max(2.0, group_w * 0.7 / len(series))
        for series_index, item in enumerate(series):
            color = CHART_COLORS[series_index % len(CHART_COLORS)]
            for index, value in enumerate(item["values"]):
                x = _LEFT + index * group_w + group_w * 0.15 + series_index * bar_w
                y = y_at(float(value))
                height = max(0.0, base_y - y)
                parts.append(
                    f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" '
                    f'height="{height:.1f}" fill="{color}" rx="1.5"/>'
                )
    else:
        for series_index, item in enumerate(series):
            color = CHART_COLORS[series_index % len(CHART_COLORS)]
            points = " ".join(
                f"{x_at(index):.1f},{y_at(float(value)):.1f}"
                for index, value in enumerate(item["values"])
            )
            parts.append(
                f'<polyline points="{points}" fill="none" stroke="{color}" '
                f'stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round"/>'
            )
            if len(labels) <= 24:
                for index, value in enumerate(item["values"]):
                    parts.append(
                        f'<circle cx="{x_at(index):.1f}" cy="{y_at(float(value)):.1f}" '
                        f'r="3" fill="{color}"/>'
                    )

    # Legend.
    legend_x = _LEFT
    legend_y = _TOP - 18
    for series_index, item in enumerate(series):
        color = CHART_COLORS[series_index % len(CHART_COLORS)]
        parts.append(
            f'<rect x="{legend_x}" y="{legend_y - 9}" width="12" height="12" '
            f'fill="{color}" rx="2"/>'
        )
        parts.append(
            f'<text x="{legend_x + 18}" y="{legend_y + 1}" fill="#dfe6ee" '
            f'font-family="Inter, Segoe UI, sans-serif" font-size="13">'
            f"{_escape(str(item.get('name') or 'Ряд'))}</text>"
        )
        legend_x += 28 + 8 * len(str(item.get("name") or "Ряд"))

    parts.append("</svg>")
    return "".join(parts)
