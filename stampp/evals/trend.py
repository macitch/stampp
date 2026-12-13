"""The Markdown table and SVG chart made from the results history. Nothing else feeds them."""

from collections.abc import Callable
from dataclasses import dataclass
from xml.sax.saxutils import escape

from stampp.evals.history import HistoryEntry

_HEADER = (
    "| Date (UTC) | Commit | Model | Prompt | Split | Runs | Verdict accuracy | "
    "False-approve rate | Cost per case | p95 latency | Gate |"
)


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def markdown_report(entries: list[HistoryEntry]) -> str:
    lines = ["# Eval results", "", "Made by `stampp eval report` from `history.jsonl`.", ""]
    if not entries:
        return "\n".join([*lines, "No runs yet.", ""])
    lines += ["![Trend of the development split](report.svg)", "", _HEADER]
    lines.append("|" + "---|" * (_HEADER.count("|") - 1))
    for entry in entries:
        summary = entry.summary
        cells = [
            f"{entry.date:%Y-%m-%d %H:%M}",
            entry.commit[:7] + ("+" if entry.dirty else " "),
            entry.model_id,
            entry.prompt_version,
            entry.split,
            f"{summary.runs}",
            _percent(summary.verdict_accuracy),
            _percent(summary.false_approve_rate),
            f"${summary.cost_per_case_usd:.4f}",
            f"{summary.latency_p95_ms / 1000:.1f} s",
            "pass" if entry.passed else "FAIL",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "A `+` after a commit means there were uncommitted changes.", ""]
    return "\n".join(lines)


@dataclass(frozen=True)
class _Panel:
    title: str
    value: Callable[[HistoryEntry], float | None]
    label: Callable[[float], str]
    top: float | None = None  # fixed upper limit; None follows the data


_PANELS = (
    _Panel("Verdict accuracy", lambda e: e.summary.verdict_accuracy, _percent, top=1.0),
    _Panel("False-approve rate", lambda e: e.summary.false_approve_rate, _percent),
    _Panel("Cost per case", lambda e: float(e.summary.cost_per_case_usd), lambda v: f"${v:.4f}"),
    _Panel("p95 latency", lambda e: e.summary.latency_p95_ms / 1000, lambda v: f"{v:.1f} s"),
)
_WIDTH, _HEIGHT = 360, 180  # one panel
_LEFT, _RIGHT, _UP, _DOWN = 56, 16, 34, 26  # margins inside a panel


def _text(x: float, y: float, content: str, *, anchor: str = "start", bold: bool = False) -> str:
    weight = ' font-weight="bold"' if bold else ""
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}"{weight}>{escape(content)}</text>'


def _draw(panel: _Panel, entries: list[HistoryEntry], x: int, y: int) -> list[str]:
    """One measure over time. Each panel has its own scale, starting at zero."""
    values = [panel.value(entry) for entry in entries]
    measured = [value for value in values if value is not None]
    top = panel.top or max(measured, default=0) * 1.15 or 1.0
    left, right = x + _LEFT, x + _WIDTH - _RIGHT
    upper, lower = y + _UP, y + _HEIGHT - _DOWN

    def at(index: int, value: float) -> tuple[float, float]:
        step = (right - left) / max(len(values) - 1, 1)
        across = left + step * index if len(values) > 1 else (left + right) / 2
        return across, lower - (lower - upper) * value / top

    parts = [_text(x + _LEFT, y + 20, panel.title, bold=True)]
    for value, height in ((top, upper), (0.0, lower)):
        parts.append(f'<line x1="{left}" y1="{height}" x2="{right}" y2="{height}" stroke="#ddd"/>')
        parts.append(_text(left - 6, height + 4, panel.label(value), anchor="end"))
    points = [at(i, value) for i, value in enumerate(values) if value is not None]
    if points:
        path = " ".join(f"{px:.1f},{py:.1f}" for px, py in points)
        parts.append(f'<polyline points="{path}" fill="none" stroke="#2563eb" stroke-width="2"/>')
        parts += [
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3" fill="#2563eb"/>' for px, py in points
        ]
        last = measured[-1]
        px, py = points[-1]
        parts.append(_text(px, py - 8, panel.label(last), anchor="end", bold=True))
    if entries:
        parts.append(_text(left, lower + 18, f"{entries[0].date:%Y-%m-%d}"))
        parts.append(_text(right, lower + 18, f"{entries[-1].date:%Y-%m-%d}", anchor="end"))
    else:
        parts.append(_text((left + right) / 2, (upper + lower) / 2, "no runs yet", anchor="middle"))
    return parts


def svg_chart(entries: list[HistoryEntry]) -> str:
    """Development-split runs only: the held-out cases are not for watching."""
    trend = [entry for entry in entries if entry.split == "dev"]
    width, height = 2 * _WIDTH, 2 * _HEIGHT
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" font-family="sans-serif" font-size="11" fill="#222">',
        f'<rect width="{width}" height="{height}" fill="#fff"/>',  # readable on a dark page
    ]
    for index, panel in enumerate(_PANELS):
        parts += _draw(panel, trend, (index % 2) * _WIDTH, (index // 2) * _HEIGHT)
    return "\n".join([*parts, "</svg>", ""])
