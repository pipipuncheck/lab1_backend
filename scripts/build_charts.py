"""Построение графиков для отчёта ЛР 2."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"
FIGURES.mkdir(parents=True, exist_ok=True)

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "axes.titlesize": 12,
        "axes.titleweight": "bold",
        "figure.dpi": 160,
        "savefig.bbox": "tight",
    }
)
TEAL = "#0f6b6b"
ORANGE = "#d97706"
BLUE = "#2563eb"
GREY = "#6b7280"
RED = "#b91c1c"


def _load() -> tuple[dict, dict]:
    metrics = json.loads((REPORTS / "metrics.json").read_text(encoding="utf-8"))
    benchmark = json.loads((REPORTS / "benchmark.json").read_text(encoding="utf-8"))
    return metrics, benchmark


def score_distribution(metrics: dict) -> None:
    rows = metrics["scores"]
    groups = [
        ("Есть происхождение", [r for r in rows if r["label"]]),
        ("Только шаблон", [r for r in rows if not r["label"] and r["template_only"]]),
        ("Независимые", [r for r in rows if not r["label"] and not r["template_only"]]),
    ]
    fig, ax = plt.subplots(figsize=(9.2, 4.6))
    for group_index, (label, items) in enumerate(groups):
        for split, marker, colour, offset in (
            ("tuning", "o", GREY, -0.13),
            ("evaluation", "s", BLUE, 0.13),
        ):
            selected = [item for item in items if item["split"] == split]
            x = np.full(len(selected), group_index + offset, dtype=float)
            if selected:
                x += np.linspace(-0.055, 0.055, len(selected))
                y = [item["hybrid"] if item["hybrid"] is not None else -0.03 for item in selected]
                ax.scatter(x, y, s=48, marker=marker, color=colour, alpha=0.85, label=f"{split}")
    ax.axhline(0.55, color=RED, linestyle="--", linewidth=1.4)
    ax.text(0.03, 0.575, "порог 0.55", color=RED, ha="left", fontsize=9)
    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels([item[0] for item in groups])
    ax.set_ylim(-0.08, 1.06)
    ax.set_ylabel("hybrid-сходство")
    ax.set_title("Распределение сходства по типам пар")
    handles, labels = ax.get_legend_handles_labels()
    unique = dict(zip(labels, handles))
    ax.legend(
        unique.values(),
        unique.keys(),
        loc="upper center",
        bbox_to_anchor=(0.5, -0.16),
        ncol=2,
        frameon=False,
    )
    ax.grid(axis="y", alpha=0.25)
    fig.savefig(FIGURES / "score_distribution.png")
    plt.close(fig)


def threshold_curve(metrics: dict) -> None:
    curve = metrics["methods"]["hybrid"]["curve"]
    threshold = metrics["chosen_threshold"]
    x = [item["threshold"] for item in curve]
    fig, ax = plt.subplots(figsize=(9.2, 4.6))
    ax.plot(x, [item["precision"] for item in curve], color=TEAL, label="precision")
    ax.plot(x, [item["recall"] for item in curve], color=ORANGE, label="recall")
    ax.plot(x, [item["f1"] for item in curve], color=BLUE, linewidth=2.2, label="F1")
    ax.axvline(threshold, color=RED, linestyle="--", linewidth=1.4)
    ax.text(threshold + 0.015, 0.55, f"выбран {threshold:.2f}", color=RED, fontsize=9)
    ax.set_xlabel("Порог review_required")
    ax.set_ylabel("Значение метрики")
    ax.set_title("Настройка порога на tuning-наборе (hybrid)")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1.05)
    ax.grid(alpha=0.25)
    ax.legend(frameon=False, loc="lower left")
    fig.savefig(FIGURES / "threshold_curve.png")
    plt.close(fig)


def scaling(benchmark: dict) -> None:
    pipeline = benchmark["pipeline"]
    records = [item["records"] for item in pipeline]
    median = [item["median_ms"] for item in pipeline]
    stdev = [item["stdev_ms"] for item in pipeline]
    memory = [item["median_peak_mb"] for item in pipeline]

    fig, axes = plt.subplots(1, 2, figsize=(10.2, 4.2))
    axes[0].errorbar(records, median, yerr=stdev, marker="o", color=TEAL, capsize=4)
    axes[0].set_xscale("log")
    axes[0].set_yscale("log")
    axes[0].set_xticks(records, [str(item) for item in records])
    axes[0].set_xlabel("Записей в корпусе")
    axes[0].set_ylabel("Wall time, мс (медиана)")
    axes[0].set_title("Обработка корпуса")
    axes[0].grid(alpha=0.25, which="both")

    axes[1].plot(records, memory, marker="s", color=ORANGE)
    axes[1].set_xscale("log")
    axes[1].set_xticks(records, [str(item) for item in records])
    axes[1].set_xlabel("Записей в корпусе")
    axes[1].set_ylabel("Пиковая память, МБ")
    axes[1].set_title("Пиковая память tracemalloc")
    axes[1].grid(alpha=0.25, which="both")
    for axis in axes:
        for x_value, y_value in zip(records, median if axis is axes[0] else memory):
            axis.annotate(
                f"{y_value:.0f}" if axis is axes[0] else f"{y_value:.1f}",
                (x_value, y_value),
                textcoords="offset points",
                xytext=(0, 8),
                ha="center",
                fontsize=8,
            )
    fig.savefig(FIGURES / "scaling.png")
    plt.close(fig)


def scan_vs_index(benchmark: dict) -> None:
    rows = benchmark["index_experiment"]
    records = [item["records"] for item in rows]
    full = [item["median_full_ms"] for item in rows]
    indexed = [item["median_indexed_ms"] for item in rows]
    speedup = [item["speedup"] for item in rows]
    reduction = [item["mean_candidate_reduction"] * 100 for item in rows]

    fig, axes = plt.subplots(1, 2, figsize=(10.2, 4.2))
    axes[0].plot(records, full, marker="o", color=RED, label="полный перебор")
    axes[0].plot(records, indexed, marker="s", color=TEAL, label="индекс кандидатов")
    axes[0].set_xscale("log")
    axes[0].set_yscale("log")
    axes[0].set_xticks(records, [str(item) for item in records])
    axes[0].set_xlabel("Записей в корпусе")
    axes[0].set_ylabel("Время запроса top-5, мс")
    axes[0].set_title("Полный перебор и индекс")
    axes[0].grid(alpha=0.25, which="both")
    axes[0].legend(frameon=False)

    x = np.arange(len(records))
    bars = axes[1].bar(x, speedup, width=0.46, color=BLUE, label="ускорение, ×")
    axes[1].set_xticks(x, [str(item) for item in records])
    axes[1].set_xlabel("Записей в корпусе")
    axes[1].set_ylabel("Ускорение, раз")
    axes[1].set_title("Эффект индекса")
    axes[1].set_ylim(0, max(speedup) * 1.45)
    axes[1].grid(axis="y", alpha=0.25)
    for rect, value in zip(bars, speedup):
        axes[1].text(
            rect.get_x() + rect.get_width() / 2,
            value / 2,
            f"{value:.2f}×",
            ha="center",
            va="center",
            fontsize=9,
            color="white",
            fontweight="bold",
        )
    twin = axes[1].twinx()
    twin.plot(x, reduction, marker="o", color=ORANGE, label="сокращение кандидатов, %")
    twin.set_ylabel("Сокращение кандидатов, %")
    twin.set_ylim(0, 110)
    twin.grid(False)
    for x_value, value in zip(x, reduction):
        twin.text(x_value, value + 3, f"{value:.0f}%", ha="center", fontsize=8, color=ORANGE)
    handles_left, labels_left = axes[1].get_legend_handles_labels()
    handles_right, labels_right = twin.get_legend_handles_labels()
    axes[1].legend(
        handles_left + handles_right,
        labels_left + labels_right,
        frameon=False,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.17),
        ncol=2,
    )
    fig.savefig(FIGURES / "scan_vs_index.png")
    plt.close(fig)


def architecture() -> None:
    fig, ax = plt.subplots(figsize=(10.0, 4.8))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 5)
    ax.axis("off")

    def box(x, y, w, h, title, text, colour):
        patch = FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.04,rounding_size=0.12",
            linewidth=1.2,
            edgecolor=colour,
            facecolor=f"{colour}18",
        )
        ax.add_patch(patch)
        ax.text(x + w / 2, y + h - 0.22, title, ha="center", va="top", fontweight="bold", fontsize=10)
        ax.text(x + w / 2, y + h / 2 - 0.12, text, ha="center", va="center", fontsize=8.5)

    box(0.15, 2.8, 2.0, 1.5, "CLI / будущий API", "тонкие адаптеры,\nбез доменной логики", GREY)
    box(2.7, 2.8, 2.25, 1.5, "SimilarityService", "top-k, фильтр assignment,\nself-match, кеш", TEAL)
    box(5.55, 2.8, 2.05, 1.5, "SimilarityEngine", "token 3-граммы,\nAST-нормализация", BLUE)
    box(8.15, 2.8, 1.7, 1.5, "Repository", "in-memory,\nJSONL-загрузка", ORANGE)
    box(2.7, 0.7, 2.25, 1.35, "TokenIndex", "версии, postings,\nинкрементальные правки", BLUE)
    box(5.55, 0.7, 2.05, 1.35, "ComparisonCache", "LRU + версия индекса,\nключ: hash + config", ORANGE)
    box(0.15, 0.7, 2.0, 1.35, "Корпус", "33 сдачи,\n44 пары", GREY)

    def arrow(start, end):
        ax.annotate(
            "",
            xy=end,
            xytext=start,
            arrowprops={"arrowstyle": "-|>", "color": "#374151", "linewidth": 1.2},
        )

    arrow((2.15, 3.55), (2.7, 3.55))
    arrow((4.95, 3.55), (5.55, 3.55))
    arrow((7.6, 3.55), (8.15, 3.55))
    arrow((3.82, 2.8), (3.82, 2.05))
    arrow((4.95, 3.3), (5.55, 1.6))
    arrow((2.15, 1.37), (2.7, 1.37))
    fig.savefig(FIGURES / "architecture.png")
    plt.close(fig)


def main() -> None:
    metrics, benchmark = _load()
    score_distribution(metrics)
    threshold_curve(metrics)
    scaling(benchmark)
    scan_vs_index(benchmark)
    architecture()
    print(json.dumps({"figures": sorted(path.name for path in FIGURES.glob("*.png"))}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
