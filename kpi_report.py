"""Banking KPI report generator.

Reads a JSON input file (default: data/input.json) containing current and
optional previous period balances, computes the KPIs defined in the spec,
and prints a structured report.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class Period:
    total_loans: Optional[float] = None
    total_deposits: Optional[float] = None
    npa: Optional[float] = None
    casa: Optional[float] = None

    @classmethod
    def from_dict(cls, d: dict | None) -> "Period":
        d = d or {}
        return cls(
            total_loans=d.get("total_loans"),
            total_deposits=d.get("total_deposits"),
            npa=d.get("npa"),
            casa=d.get("casa"),
        )


def pct(numerator: Optional[float], denominator: Optional[float]) -> Optional[float]:
    if numerator is None or denominator in (None, 0):
        return None
    return (numerator / denominator) * 100.0


def growth(curr: Optional[float], prev: Optional[float]) -> Optional[float]:
    if curr is None or prev in (None, 0):
        return None
    return ((curr - prev) / prev) * 100.0


def fmt(value: Optional[float], suffix: str = "%") -> str:
    return f"{value:.2f}{suffix}" if value is not None else "N/A (data not provided)"


def classify_npa(ratio: Optional[float]) -> str:
    if ratio is None:
        return "unknown"
    if ratio < 2:
        return "low"
    if ratio < 5:
        return "moderate"
    return "elevated"


def classify_cd(ratio: Optional[float]) -> str:
    if ratio is None:
        return "unknown"
    if ratio < 65:
        return "under-lent"
    if ratio <= 80:
        return "healthy"
    if ratio <= 90:
        return "stretched"
    return "over-lent"


def classify_casa(ratio: Optional[float]) -> str:
    if ratio is None:
        return "unknown"
    if ratio >= 40:
        return "strong"
    if ratio >= 30:
        return "adequate"
    return "weak"


def trend_label(delta: Optional[float], good_direction: str) -> str:
    if delta is None:
        return "no comparable prior period"
    direction = "up" if delta > 0 else ("down" if delta < 0 else "flat")
    positive = (
        (good_direction == "up" and delta > 0)
        or (good_direction == "down" and delta < 0)
    )
    sentiment = "positive" if positive else ("negative" if delta != 0 else "neutral")
    return f"{direction} {abs(delta):.2f}% ({sentiment})"


def build_report(data: dict) -> str:
    bank = data.get("bank_name", "Bank")
    period = data.get("period", "Current period")
    prev_period = data.get("previous_period", "Previous period")
    currency = data.get("currency", "")

    curr = Period.from_dict(data.get("current"))
    prev = Period.from_dict(data.get("previous"))

    npa_ratio = pct(curr.npa, curr.total_loans)
    cd_ratio = pct(curr.total_loans, curr.total_deposits)
    casa_ratio = pct(curr.casa, curr.total_deposits)
    loan_growth = growth(curr.total_loans, prev.total_loans)
    deposit_growth = growth(curr.total_deposits, prev.total_deposits)
    npa_growth = growth(curr.npa, prev.npa)
    casa_growth = growth(curr.casa, prev.casa)
    prev_npa_ratio = pct(prev.npa, prev.total_loans)
    prev_cd_ratio = pct(prev.total_loans, prev.total_deposits)
    prev_casa_ratio = pct(prev.casa, prev.total_deposits)

    # ---- Trend analysis ----
    trends: list[str] = []
    if loan_growth is not None:
        trends.append(f"Loan book: {trend_label(loan_growth, 'up')} vs {prev_period}.")
    if deposit_growth is not None:
        trends.append(
            f"Deposit base: {trend_label(deposit_growth, 'up')} vs {prev_period}."
        )
    if loan_growth is not None and deposit_growth is not None:
        gap = loan_growth - deposit_growth
        if abs(gap) >= 1:
            faster = "loans" if gap > 0 else "deposits"
            trends.append(
                f"{faster.capitalize()} outpacing the other side of the balance sheet "
                f"by {abs(gap):.2f} ppt — funding-mix watch item."
            )
    if npa_growth is not None:
        trends.append(f"NPA stock: {trend_label(npa_growth, 'down')} vs {prev_period}.")
    if prev_npa_ratio is not None and npa_ratio is not None:
        delta = npa_ratio - prev_npa_ratio
        trends.append(
            f"NPA ratio moved from {prev_npa_ratio:.2f}% to {npa_ratio:.2f}% "
            f"({delta:+.2f} ppt) — {'deterioration' if delta > 0 else 'improvement'} in asset quality."
        )
    if prev_cd_ratio is not None and cd_ratio is not None:
        trends.append(
            f"CD ratio shifted from {prev_cd_ratio:.2f}% to {cd_ratio:.2f}% "
            f"({cd_ratio - prev_cd_ratio:+.2f} ppt)."
        )
    if prev_casa_ratio is not None and casa_ratio is not None:
        trends.append(
            f"CASA ratio moved from {prev_casa_ratio:.2f}% to {casa_ratio:.2f}% "
            f"({casa_ratio - prev_casa_ratio:+.2f} ppt) — impacts cost of funds."
        )
    if not trends:
        trends.append("Insufficient prior-period data to establish trends.")

    # ---- Anomalies ----
    anomalies: list[str] = []
    if npa_ratio is not None and npa_ratio >= 5:
        anomalies.append(
            f"Elevated NPA ratio at {npa_ratio:.2f}% — above the 5% prudential watch threshold."
        )
    if cd_ratio is not None and cd_ratio > 90:
        anomalies.append(
            f"CD ratio at {cd_ratio:.2f}% signals aggressive lending vs deposit base; liquidity risk."
        )
    if cd_ratio is not None and cd_ratio < 60:
        anomalies.append(
            f"CD ratio at {cd_ratio:.2f}% indicates under-deployment of deposits; yield drag."
        )
    if casa_ratio is not None and casa_ratio < 30:
        anomalies.append(
            f"CASA ratio at {casa_ratio:.2f}% is below the 30% comfort band — cost-of-funds pressure."
        )
    if npa_growth is not None and npa_growth >= 15:
        anomalies.append(
            f"NPA stock spiked {npa_growth:.2f}% QoQ — investigate slippage drivers."
        )
    if (
        loan_growth is not None
        and deposit_growth is not None
        and loan_growth - deposit_growth >= 5
    ):
        anomalies.append(
            "Loan growth materially outpacing deposit growth — monitor LCR and incremental CD ratio."
        )
    if not anomalies:
        anomalies.append("No material anomalies detected against standard thresholds.")

    # ---- Risk scoring ----
    risk_score = 0
    if npa_ratio is not None:
        risk_score += 2 if npa_ratio >= 5 else (1 if npa_ratio >= 3 else 0)
    if cd_ratio is not None:
        risk_score += 2 if cd_ratio > 90 else (1 if cd_ratio > 80 else 0)
    if casa_ratio is not None:
        risk_score += 1 if casa_ratio < 30 else 0
    if npa_growth is not None and npa_growth >= 15:
        risk_score += 1
    risk_level = "High" if risk_score >= 4 else ("Medium" if risk_score >= 2 else "Low")

    # ---- Business insights ----
    insight_parts: list[str] = []
    insight_parts.append(
        f"For {bank} in {period}, the balance sheet profile shows "
        f"{classify_npa(npa_ratio)} asset-quality stress, a {classify_cd(cd_ratio)} "
        f"credit-deposit posture, and {classify_casa(casa_ratio)} low-cost deposit franchise."
    )
    if loan_growth is not None and deposit_growth is not None:
        if loan_growth > deposit_growth:
            insight_parts.append(
                "Credit expansion is running ahead of deposit mobilisation, which will "
                "pressure the incremental CD ratio and may force reliance on wholesale funding."
            )
        elif deposit_growth > loan_growth:
            insight_parts.append(
                "Deposit accretion is outpacing credit growth, creating liquidity headroom "
                "but weighing on net interest margin if surplus funds sit in low-yield assets."
            )
    insight_parts.append(f"Overall risk level: {risk_level}.")
    insights = " ".join(insight_parts)

    # ---- Recommendations ----
    recs: list[str] = []
    if npa_ratio is not None and npa_ratio >= 3:
        recs.append(
            "Tighten underwriting in stressed sectors and accelerate recovery / "
            "resolution on the top-20 NPA accounts to arrest slippage."
        )
    if cd_ratio is not None and cd_ratio > 85:
        recs.append(
            "Launch a targeted deposit mobilisation campaign (retail TD + CASA) to "
            "bring the CD ratio back into the 75–80% comfort band."
        )
    if cd_ratio is not None and cd_ratio < 65:
        recs.append(
            "Redeploy surplus liquidity into higher-yielding retail and SME advances "
            "to improve NIM without materially altering the risk profile."
        )
    if casa_ratio is not None and casa_ratio < 35:
        recs.append(
            "Invest in CASA acquisition (salary accounts, digital onboarding, merchant "
            "current accounts) to reduce cost of funds."
        )
    if (
        loan_growth is not None
        and deposit_growth is not None
        and loan_growth - deposit_growth >= 3
    ):
        recs.append(
            "Rebalance growth: moderate credit sanctions or raise bulk deposits / CDs "
            "to restore funding symmetry."
        )
    if len(recs) < 2:
        recs.append(
            "Maintain current asset-liability posture; continue quarterly KPI "
            "monitoring against peer benchmarks."
        )
    recs = recs[:3]

    # ---- Assemble report ----
    lines: list[str] = []
    header = f"Banking KPI Report — {bank} ({period}"
    if prev.total_loans or prev.total_deposits or prev.npa or prev.casa:
        header += f" vs {prev_period}"
    header += ")"
    if currency:
        header += f"  [amounts in {currency}]"
    lines.append(header)
    lines.append("=" * len(header))

    lines.append("")
    lines.append("1. KPI Summary:")
    lines.append(f"   - NPA Ratio: {fmt(npa_ratio)}")
    lines.append(f"   - Loan Growth: {fmt(loan_growth)}")
    lines.append(f"   - Deposit Growth: {fmt(deposit_growth)}")
    lines.append(f"   - CD Ratio: {fmt(cd_ratio)}")
    lines.append(f"   - CASA Ratio: {fmt(casa_ratio)}")

    lines.append("")
    lines.append("2. Trend Analysis:")
    for t in trends:
        lines.append(f"   - {t}")

    lines.append("")
    lines.append("3. Key Anomalies:")
    for a in anomalies:
        lines.append(f"   - {a}")

    lines.append("")
    lines.append("4. Business Insights:")
    lines.append(f"   {insights}")

    lines.append("")
    lines.append("5. Recommendations:")
    for r in recs:
        lines.append(f"   - {r}")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a banking KPI report.")
    parser.add_argument(
        "input",
        nargs="?",
        default="data/input.json",
        help="Path to JSON input file (default: data/input.json)",
    )
    args = parser.parse_args(argv)

    path = Path(args.input)
    if not path.exists():
        print(f"Input file not found: {path}", file=sys.stderr)
        return 1

    data = json.loads(path.read_text())
    print(build_report(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
