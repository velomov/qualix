"""Render PNG charts: a component's daily evolution and the dashboard's test overview."""

import io
from typing import List, Optional, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches
import matplotlib.pyplot as plt
import matplotlib.ticker

# Validated categorical slots (light surface, all-pairs): blue, orange, aqua; violet for pass rate.
SURFACE = "#fcfcfb"
TEXT_PRIMARY = "#0b0b0b"
TEXT_SECONDARY = "#52514e"
GRID = "#e4e3df"
PASS_RATE = ("Pass rate", "#6250d6", "o")
COVERAGE = (
    ("lines", "Line", "#2a78d6", "o"),
    ("branches", "Branch", "#eb6834", "s"),
    ("functions", "Function", "#1baf7a", "^"),
)


def _series(values: Sequence[Optional[float]]) -> List[float]:
    # None -> NaN breaks the line: a day without data is a gap, never interpolated.
    return [float("nan") if value is None else value for value in values]


def _end_labels(ax, x: List[int], series: List[tuple]) -> None:
    """Label each series' last available value, nudged apart so labels never overlap."""
    ends = []
    for values, name in series:
        last = max((i for i, value in enumerate(values) if value == value), default=None)
        if last is not None:
            ends.append([values[last], values[last], last, name])
    ends.sort(key=lambda item: item[0])
    min_gap = 7.0  # percentage points between label baselines
    for previous, current in zip(ends, ends[1:]):
        if current[1] - previous[1] < min_gap:
            current[1] = previous[1] + min_gap
    for value, position, last, name in ends:
        text = f"{name} {value:.1f}%" if name else f"{value:.1f}%"
        ax.annotate(
            text,
            xy=(x[last], min(position, 104)),
            xytext=(9, 0),
            textcoords="offset points",
            va="center",
            fontsize=8.5,
            color=TEXT_PRIMARY,
        )


def _empty_days(ax, x: List[int], series: List[List[float]], snapshots: List[dict]) -> None:
    """Say why a day has no point instead of leaving an unexplained hole."""
    runs: List[List] = []  # consecutive empty days with the same reason -> one label
    for i in x:
        if all(values[i] != values[i] for values in series):
            label = "blocked" if snapshots[i]["status"] == "BLOCKED" else "no data"
            if runs and runs[-1][1] == i - 1 and runs[-1][2] == label:
                runs[-1][1] = i
            else:
                runs.append([i, i, label])
    for start, end, label in runs:
        ax.text(
            (start + end) / 2,
            4,
            label,
            ha="center",
            va="bottom",
            fontsize=8,
            color=TEXT_SECONDARY,
            style="italic",
        )


def _markers(values: List[float]) -> List[int]:
    """Every point on short histories; otherwise only isolated points (a line can't show them)."""
    if len(values) <= 12:
        return list(range(len(values)))
    present = [value == value for value in values]
    return [
        i
        for i, ok in enumerate(present)
        if ok and not (i > 0 and present[i - 1]) and not (i + 1 < len(present) and present[i + 1])
    ]


def _style(ax, title: str, days: List[str]) -> None:
    ax.set_facecolor(SURFACE)
    ax.set_title(title, loc="left", fontsize=10.5, color=TEXT_PRIMARY, pad=26)
    ax.set_ylim(0, 105)
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.set_yticklabels(["0%", "25%", "50%", "75%", "100%"])
    ax.grid(axis="y", color=GRID, linewidth=1, linestyle="-")
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT_SECONDARY, labelsize=8.5, length=0)
    step = max(1, -(-len(days) // 8))  # at most ~8 date labels
    ax.set_xticks(range(0, len(days), step))
    ax.set_xticklabels([day[5:] for day in days[::step]])  # MM-DD
    ax.set_xlim(-0.5, len(days) - 0.5 + 1.2 + 0.22 * len(days))  # room for end labels


def evolution_png(component: str, days: List[str], snapshots: List[dict]) -> bytes:
    """PNG bytes for the component's history; deterministic for identical input."""
    x = list(range(len(days)))
    fig, (tests_ax, cov_ax) = plt.subplots(1, 2, figsize=(10, 3.2), dpi=110, facecolor=SURFACE)

    label, color, marker = PASS_RATE
    rate = _series([value["pass_rate"] for value in snapshots])
    tests_ax.plot(
        x,
        rate,
        color=color,
        linewidth=2,
        marker=marker,
        markersize=6,
        markeredgecolor=SURFACE,
        markeredgewidth=1.5,
        markevery=_markers(rate),
    )
    _style(tests_ax, "Test pass rate", days)
    _end_labels(tests_ax, x, [(rate, "")])
    _empty_days(tests_ax, x, [rate], snapshots)

    plotted = []
    for order, (key, name, color, marker) in enumerate(COVERAGE):
        values = _series([value[key] for value in snapshots])
        # Line coverage (the headline metric) is drawn on top where series overlap.
        cov_ax.plot(
            x,
            values,
            color=color,
            linewidth=2,
            marker=marker,
            markersize=6,
            markeredgecolor=SURFACE,
            markeredgewidth=1.5,
            label=name,
            markevery=_markers(values),
            zorder=3 + len(COVERAGE) - order,
        )
        plotted.append((values, name))
    _style(cov_ax, "Coverage", days)
    _end_labels(cov_ax, x, plotted)
    _empty_days(cov_ax, x, [values for values, _ in plotted], snapshots)
    legend = cov_ax.legend(
        loc="lower left",
        bbox_to_anchor=(0, 1.08),
        ncol=3,
        frameon=False,
        fontsize=8.5,
        handlelength=1.6,
        borderaxespad=0,
    )
    for text in legend.get_texts():
        text.set_color(TEXT_SECONDARY)

    fig.tight_layout(w_pad=3)
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", facecolor=SURFACE, metadata={"Software": None})
    plt.close(fig)
    return buffer.getvalue()


# Status job (fixed status palette, never themed): each outcome also carries its name, count and
# share in the legend, so the colour never carries meaning alone.
OUTCOMES = (  # stacking order, bottom -> top: problems sit on the baseline where they read best
    ("failed", "Failed", "#d03b3b"),
    ("error", "Error", "#fab219"),
    ("skipped", "Skipped", "#a3a29c"),
    ("passed", "Passed", "#0ca30c"),
)
# Component overall status (render.RANK keys), same order rule as OUTCOMES.
STATUSES = (
    ("FAILED", "Failed", "#d03b3b"),
    ("BLOCKED", "Blocked", "#ec835a"),
    ("PARTIAL", "Partial", "#fab219"),
    ("NOT RUN", "Not run", "#a3a29c"),
    ("PASSED", "Passed", "#0ca30c"),
)


def _ring(ax, latest: dict, series: tuple, title: str, center: str) -> None:
    total = latest["total"]
    present = [(key, name, color) for key, name, color in series if latest[key]]
    ax.pie(
        [latest[key] for key, _, _ in present],
        colors=[color for _, _, color in present],
        startangle=90,
        counterclock=False,
        wedgeprops={"width": 0.28, "edgecolor": SURFACE, "linewidth": 2},
    )
    passed = series[-1][0]
    rate = latest[passed] / total * 100
    ax.text(
        0,
        0.08,
        f"{rate:.2f}%",
        ha="center",
        va="center",
        fontsize=17,
        fontweight="bold",
        color=TEXT_PRIMARY,
    )
    ax.text(0, -0.2, center, ha="center", va="center", fontsize=9, color=TEXT_SECONDARY)
    ax.set_title(title, loc="left", fontsize=10.5, color=TEXT_PRIMARY, pad=10)
    handles = [
        matplotlib.patches.Patch(
            color=color, label=(f"{name}  {latest[key]}  ({latest[key] / total * 100:.1f}%)")
        )
        for key, name, color in reversed(series)
    ]
    legend = ax.legend(
        handles=handles,
        loc="center left",
        bbox_to_anchor=(1.0, 0.5),
        frameon=False,
        fontsize=8.5,
        handlelength=1.2,
    )
    for text in legend.get_texts():
        text.set_color(TEXT_PRIMARY)
    ax.set_aspect("equal")


def _trend(ax, days: List[str], totals: List[dict], series: tuple, title: str) -> None:
    x = list(range(len(days)))
    layers = [[value[key] for value in totals] for key, _, _ in series]
    colors = [color for _, _, color in series]
    if len(days) == 1:  # an area needs two points; a single day is a stacked column
        bottom = 0
        for values, color in zip(layers, colors):
            ax.bar(x, values, bottom=bottom, color=color, width=0.4, edgecolor=SURFACE, linewidth=2)
            bottom += values[0]
    else:
        ax.stackplot(x, *layers, colors=colors, edgecolor=SURFACE, linewidth=1.5)
    ax.set_facecolor(SURFACE)
    ax.set_title(title, loc="left", fontsize=10.5, color=TEXT_PRIMARY, pad=10)
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT_SECONDARY, labelsize=8.5, length=0)
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True, nbins=5))
    peak = max((value["total"] for value in totals), default=0)
    ax.set_ylim(0, max(1, peak) * 1.08)
    step = max(1, -(-len(days) // 8))  # at most ~8 date labels
    ax.set_xticks(range(0, len(days), step))
    ax.set_xticklabels([day[5:] for day in days[::step]])  # MM-DD
    if len(days) == 1:
        ax.set_xlim(-0.5, 0.5)
    else:
        ax.set_xlim(0, len(days) - 1)


def _ring_and_trend(latest, days, totals, series, ring_title, center, trend_title) -> bytes:
    fig, (ring_ax, trend_ax) = plt.subplots(
        1,
        2,
        figsize=(10, 3.2),
        dpi=110,
        facecolor=SURFACE,
        gridspec_kw={"width_ratios": [1, 1.6]},
    )
    _ring(ring_ax, latest, series, ring_title, center)
    _trend(trend_ax, days, totals, series, trend_title)
    fig.tight_layout(w_pad=3)
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", facecolor=SURFACE, metadata={"Software": None})
    plt.close(fig)
    return buffer.getvalue()


def dashboard_png(latest: dict, days: List[str], totals: List[dict]) -> bytes:
    """Allure-style overview: ring of the latest execution and the stacked daily trend.

    ``latest`` and each item of ``totals`` hold summed ``passed``/``failed``/``error``/``skipped``
    and ``total`` counts across all components; ``latest["total"]`` must be positive.
    """
    return _ring_and_trend(
        latest,
        days,
        totals,
        OUTCOMES,
        f"Last execution \u00b7 {latest['total']} tests",
        "passed",
        "Trend \u00b7 tests of all components",
    )


def status_png(latest: dict, days: List[str], totals: List[dict]) -> bytes:
    """Components per overall status: ring of the latest status and the stacked daily trend.

    ``latest`` and each item of ``totals`` map every ``STATUSES`` key to a component count, plus
    ``total``; ``latest["total"]`` must be positive.
    """
    return _ring_and_trend(
        latest,
        days,
        totals,
        STATUSES,
        f"Component status \u00b7 {latest['total']} components",
        "components passed",
        "Trend \u00b7 component status",
    )
