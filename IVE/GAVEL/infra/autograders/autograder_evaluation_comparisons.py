import json
import random
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import seaborn as sns
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QSizePolicy

from GAVEL.app.dtos.gradescope import GradescopeSubmission, GradescopeSubmitter, GradescopeTestScore
from GAVEL.app.dtos.proxy_grade_mapping import ProxyGradeMapping
from GAVEL.app.usecases.proxy_grade.compute_proxy_grade import compute_proxy_grade


def load_submission_results(folder: Path) -> dict[str, dict]:
    results = {}

    for json_file in folder.glob("submission_*.json"):
        with open(json_file, encoding="utf-8") as f:
            data = json.load(f)

        submission_id = json_file.stem.removeprefix("submission_")

        row = {}
        total = 0.0

        for test in data.get("tests", []):
            criterion = test["number"]
            score = test["score"]

            row[criterion] = score
            total += score

        row["total"] = total

        results[submission_id] = row

    return results


def compare_evaluations(
    reference_folder: Path,
    candidate_folder: Path,
    reference_name: str = "reference",
    candidate_name: str = "candidate",
    simulate_changes: bool = False,
    mapping: ProxyGradeMapping | None = None,
) -> pd.DataFrame:

    if mapping:
        reference_scores = load_proxy_submission_results(
            reference_folder,
            mapping,
        )

        candidate_scores = load_proxy_submission_results(
            candidate_folder,
            mapping,
        )
    else:
        reference_scores = load_submission_results(reference_folder)

        candidate_scores = load_submission_results(candidate_folder)
    if simulate_changes:
        reference_scores = perturb_scores(
            reference_scores,
            probability=0.25,
        )
        candidate_scores = perturb_scores(
            reference_scores,
            probability=0.15,
        )

    submission_ids = sorted(set(reference_scores) | set(candidate_scores))

    criteria = set()

    for scores in reference_scores.values():
        criteria.update(key for key in scores.keys() if key != "total")

    for scores in candidate_scores.values():
        criteria.update(key for key in scores.keys() if key != "total")

    criteria = sorted(criteria)

    rows = []

    for submission_id in submission_ids:
        reference = reference_scores.get(
            submission_id,
            {},
        )

        candidate = candidate_scores.get(
            submission_id,
            {},
        )

        row = {
            "submission": submission_id,
            f"{reference_name}_total": reference.get(
                "total",
                0,
            ),
            f"{candidate_name}_total": candidate.get(
                "total",
                0,
            ),
        }

        row["difference"] = row[f"{reference_name}_total"] - row[f"{candidate_name}_total"]

        row["abs_difference"] = abs(row["difference"])

        for criterion in criteria:
            ref_score = reference.get(
                criterion,
                0,
            )

            cand_score = candidate.get(
                criterion,
                0,
            )

            row[f"{criterion}_{reference_name}"] = ref_score

            row[f"{criterion}_{candidate_name}"] = cand_score

            row[f"{criterion}_delta"] = cand_score - ref_score

        rows.append(row)

    return pd.DataFrame(rows)


def load_proxy_submission_results(
    folder: Path,
    mapping: ProxyGradeMapping,
) -> dict[str, dict[str, float]]:
    results = {}

    for file in folder.glob("*.json"):
        submission_id = file.stem.removeprefix("submission_")

        with open(file, encoding="utf-8") as f:
            evaluation = json.load(f)
        gs = GradescopeSubmitter("1", "2", "3")

        submission = GradescopeSubmission(
            tests=[
                GradescopeTestScore(
                    name=test["name"],
                    score=test["score"],
                    max_score=test["max_score"],
                    output=test.get("output"),
                    number=test.get("number"),
                )
                for test in evaluation["tests"]
            ],
            submission_key="1",
            submitter=gs,
            created_at=datetime.now(),
        )

        proxy_result = compute_proxy_grade(
            submission,
            mapping,
        )

        criterion_scores = {}

        for criterion, score in zip(
            mapping.criteria,
            proxy_result.criterion_scores,
            strict=True,
        ):
            criterion_scores[criterion.name] = score

        criterion_scores["total"] = proxy_result.total_score

        results[submission_id] = criterion_scores

    return results


class MatplotlibWidget(FigureCanvas):
    def __init__(self) -> None:
        self.figure = Figure()

        super().__init__(self.figure)

        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )

        self._dragging = False
        self._last_pos = None
        self._original_xlim = None
        self._original_ylim = None
        self.updateGeometry()

    def get_axis(self):
        self.figure.clear()

        return self.figure.add_subplot(111)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._last_pos = event.pos()

        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._dragging = False
        self._last_pos = None

        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        if not self._dragging or self._last_pos is None or not self.figure.axes:
            return super().mouseMoveEvent(event)

        dx = event.pos().x() - self._last_pos.x()
        dy = event.pos().y() - self._last_pos.y()

        ax = self.figure.axes[0]

        xmin, xmax = ax.get_xlim()
        ymin, ymax = ax.get_ylim()

        x_span = xmax - xmin
        y_span = ymax - ymin

        pan_x = -(dx / self.width()) * x_span
        pan_y = (dy / self.height()) * y_span

        ax.set_xlim(
            xmin + pan_x,
            xmax + pan_x,
        )

        ax.set_ylim(
            ymin + pan_y,
            ymax + pan_y,
        )

        self._last_pos = event.pos()

        self.draw_idle()

    def wheelEvent(self, event):
        if not self.figure.axes:
            return

        ax = self.figure.axes[0]

        zoom = 0.9 if event.angleDelta().y() > 0 else 1.1

        xmin, xmax = ax.get_xlim()
        ymin, ymax = ax.get_ylim()

        xcenter = (xmin + xmax) / 2
        ycenter = (ymin + ymax) / 2

        width = (xmax - xmin) * zoom
        height = (ymax - ymin) * zoom

        ax.set_xlim(
            xcenter - width / 2,
            xcenter + width / 2,
        )

        ax.set_ylim(
            ycenter - height / 2,
            ycenter + height / 2,
        )

        self.draw()

    def store_home_view(self) -> None:
        if not self.figure.axes:
            return

        ax = self.figure.axes[0]

        self._original_xlim = ax.get_xlim()
        self._original_ylim = ax.get_ylim()

    def mouseDoubleClickEvent(self, event):
        if self._original_xlim is None or self._original_ylim is None or not self.figure.axes:
            return

        ax = self.figure.axes[0]

        ax.set_xlim(self._original_xlim)
        ax.set_ylim(self._original_ylim)

        self.draw_idle()


def plot_score_distribution(
    ax,
    df: pd.DataFrame,
    reference_name: str,
    candidate_name: str,
    show_individual_scores: bool,
) -> None:
    ref_col = f"{reference_name}_total"
    cand_col = f"{candidate_name}_total"

    sns.boxplot(
        data=df[[ref_col, cand_col]],
        ax=ax,
    )
    if show_individual_scores:
        sns.stripplot(
            data=df[[ref_col, cand_col]],
            ax=ax,
            color="black",
            alpha=0.3,
            jitter=True,
            size=3,
        )

    ax.set_title("Autograder Score Distribution")


def plot_scatter_comparison(
    ax,
    df: pd.DataFrame,
    reference_name: str,
    candidate_name: str,
    agreement_threshold: float = 1.0,
) -> None:
    ref_col = f"{reference_name}_total"
    cand_col = f"{candidate_name}_total"

    ax.scatter(
        df[ref_col],
        df[cand_col],
        c=df["difference"],
        cmap="viridis",
    )

    maximum = max(
        df[ref_col].max(),
        df[cand_col].max(),
    )

    x = np.arange(
        0,
        maximum + 2,
    )

    ax.fill_between(
        x,
        x - agreement_threshold,
        x + agreement_threshold,
        alpha=0.15,
        color="green",
        label=f"±{agreement_threshold} point(s)",
    )

    ax.plot(
        [0, maximum],
        [0, maximum],
        "r--",
        label="Perfect agreement",
    )

    r = np.corrcoef(
        df[ref_col],
        df[cand_col],
    )[0, 1]

    ax.text(
        maximum * 0.05,
        maximum * 0.95,
        f"Correlation: {r:.3f}",
    )

    top = df.nlargest(
        5,
        "abs_difference",
    )

    for _, row in top.iterrows():
        annotation = ax.annotate(
            row["submission"],
            (
                row[ref_col],
                row[cand_col],
            ),
            arrowprops={
                "arrowstyle": "->",
                "color": "red",
            },
            size=8,
        )
        annotation.set_picker(5)

    ax.set_xlabel(f"{reference_name} Score")
    ax.set_ylabel(f"{candidate_name} Score")
    ax.set_title("Autograder Comparison")
    ax.legend()

    ax.figure.tight_layout()


def plot_difference_histogram(
    ax,
    df: pd.DataFrame,
    agreement_threshold: float = 1.0,
) -> None:
    counts, bins, patches = ax.hist(
        df["difference"],
        bins=20,
        edgecolor="black",
    )

    for patch, left_edge in zip(
        patches,
        bins[:-1],
        strict=False,
    ):
        patch.set_facecolor("crimson" if left_edge < 0 else "steelblue")

    mean_diff = df["difference"].mean()
    std_diff = df["difference"].std()

    ax.text(
        0.98,
        0.95,
        (f"Total Submissions = {len(df)}\nMean = {mean_diff:.2f}\nStd = {std_diff:.2f}"),
        transform=ax.transAxes,
        ha="right",
        va="top",
        bbox={
            "facecolor": "white",
            "alpha": 0.8,
        },
    )

    ax.axvspan(
        -agreement_threshold,
        agreement_threshold,
        alpha=0.15,
        color="green",
        label="Acceptable Range",
    )

    sns.histplot(
        df["difference"],
        bins=20,
        kde=True,
        ax=ax,
    )

    ax.axvline(
        0,
        color="red",
        linestyle="--",
    )

    within_threshold = (np.abs(df["difference"]) <= agreement_threshold).mean() * 100

    ax.set_xlabel("Score Difference")
    ax.set_ylabel("Count")

    ax.set_title(
        f"Distribution of Grading Differences\n{within_threshold:.1f}% within ±{agreement_threshold} point(s)"
    )

    ax.legend()
    ax.figure.tight_layout()


def plot_bland_altman(
    ax,
    df: pd.DataFrame,
    reference_name: str,
    candidate_name: str,
) -> None:
    ref_col = f"{reference_name}_total"
    cand_col = f"{candidate_name}_total"

    mean_score = (df[ref_col] + df[cand_col]) / 2

    difference = df[ref_col] - df[cand_col]

    mean_diff = difference.mean()
    std_diff = difference.std()

    upper_loa = mean_diff + 1.96 * std_diff
    lower_loa = mean_diff - 1.96 * std_diff

    abs_diff = np.abs(difference)

    ax.axhspan(
        lower_loa,
        upper_loa,
        alpha=0.15,
        color="green",
        label="95% Agreement Region",
    )

    scatter = ax.scatter(
        mean_score,
        difference,
        c=abs_diff,
        cmap="coolwarm",
        s=90,
        edgecolors="black",
        alpha=0.8,
    )

    ax.axhline(
        mean_diff,
        color="red",
        linestyle="--",
        linewidth=2,
        label=f"Bias = {mean_diff:.2f}",
    )

    ax.axhline(
        upper_loa,
        color="orange",
        linestyle=":",
        linewidth=2,
        label=f"+1.96 SD = {upper_loa:.2f}",
    )

    ax.axhline(
        lower_loa,
        color="orange",
        linestyle=":",
        linewidth=2,
        label=f"-1.96 SD = {lower_loa:.2f}",
    )

    coeffs = np.polyfit(
        mean_score,
        difference,
        1,
    )

    trend_x = np.linspace(
        mean_score.min(),
        mean_score.max(),
        100,
    )

    trend_y = np.polyval(
        coeffs,
        trend_x,
    )

    ax.plot(
        trend_x,
        trend_y,
        color="black",
        linewidth=2,
        alpha=0.75,
        label="Trend",
    )

    outlier_mask = (difference > upper_loa) | (difference < lower_loa)

    ax.scatter(
        mean_score[outlier_mask],
        difference[outlier_mask],
        s=150,
        color="red",
        edgecolors="black",
        zorder=5,
        label="Outlier",
    )

    for idx in np.where(outlier_mask)[0]:
        annotation = ax.annotate(
            df.iloc[idx]["submission"],
            (
                mean_score.iloc[idx],
                difference.iloc[idx],
            ),
            xytext=(5, 5),
            textcoords="offset points",
            fontsize=8,
            bbox={
                "boxstyle": "round,pad=0.2",
                "fc": "white",
                "alpha": 0.7,
            },
        )

        annotation.set_picker(True)

    agreement_pct = (~outlier_mask).sum() / len(df) * 100

    stats_text = (
        f"N = {len(df)}\n"
        f"Bias = {mean_diff:.2f}\n"
        f"SD = {std_diff:.2f}\n"
        f"Within LoA = {agreement_pct:.1f}%"
    )

    ax.text(
        0.02,
        0.98,
        stats_text,
        transform=ax.transAxes,
        fontsize=10,
        verticalalignment="top",
        bbox={
            "boxstyle": "round",
            "facecolor": "white",
            "alpha": 0.9,
        },
    )

    cbar = ax.figure.colorbar(
        scatter,
        ax=ax,
    )

    cbar.set_label("Absolute Difference")

    ax.set_xlabel("Average Score")
    ax.set_ylabel(f"{reference_name} - {candidate_name}")
    ax.set_title(f"Bland-Altman: {reference_name} vs {candidate_name}")

    ax.grid(
        alpha=0.3,
        linestyle="--",
    )

    ax.legend()
    ax.figure.tight_layout()


def plot_criterion_heatmap(
    ax,
    df: pd.DataFrame,
) -> None:
    delta_columns = [col for col in df.columns if col.endswith("_delta")]

    heatmap_df = df.set_index("submission")[delta_columns]

    heatmap_df.columns = [col.removesuffix("_delta") for col in heatmap_df.columns]

    sns.heatmap(
        heatmap_df,
        ax=ax,
        cmap="RdYlGn",
        center=0,
        fmt=".2f",
        cbar=False,
        square=False,
        linecolor="black",
        linewidth=0.5,
    )

    ax.set_xticks(np.arange(len(heatmap_df.columns)) + 0.5)

    ax.set_xticklabels(
        heatmap_df.columns,
        rotation=70,
        ha="center",
        fontsize=6,
    )

    ax.set_title("Per-Criterion Differences")
    ax.set_xlabel("Criterion")
    ax.set_ylabel("Submission")


def perturb_scores(
    results: dict[str, dict],
    probability: float = 0.05,
) -> dict[str, dict]:
    """
    Randomly increase or decrease criterion scores.

    Most criteria stay unchanged.
    A small percentage are modified to simulate
    autograder revisions.
    """

    modified = {}

    for submission_id, scores in results.items():
        row = scores.copy()

        for criterion, score in row.items():
            if criterion == "total":
                continue

            if random.random() >= probability:
                continue

            delta = random.choice(
                [
                    -1.0,
                    -0.5,
                    0.0,
                    0.5,
                    1.0,
                ]
            )

            row[criterion] = max(
                0.0,
                score + delta,
            )

        row["total"] = sum(value for key, value in row.items() if key != "total")

        modified[submission_id] = row

    return modified
