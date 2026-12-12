"""Generate fictional enterprise initiatives with an enterprise-specific decision oracle."""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import NamedTuple, TypedDict

DATA_DIR = Path(__file__).resolve().parent / "data"
FACTORS = (
    "strategic_alignment",
    "projected_roi",
    "resource_availability",
    "technical_risk",
    "dependency_complexity",
    "sponsor_engagement",
)
CODES = {"NovaTech": "NT", "GreenScale": "GS", "FieldForce": "FF"}
DOMINANT = {
    "NovaTech": "technical_risk",
    "GreenScale": "sponsor_engagement",
    "FieldForce": "resource_availability",
}
MIX = {
    "NovaTech": {
        "tech_modernization": 50,
        "compliance": 25,
        "field_ops": 25,
        "vendor_eval": 20,
    },
    "GreenScale": {
        "compliance": 50,
        "tech_modernization": 25,
        "field_ops": 20,
        "vendor_eval": 20,
    },
    "FieldForce": {
        "field_ops": 50,
        "tech_modernization": 25,
        "compliance": 20,
        "vendor_eval": 20,
    },
}

# Each category has its own centroids, from most ready to least ready.
# Unmodified axes supply secondary evidence. The enterprise's primary axis spans
# the full readiness range and has 2.5 times the squared-distance weight.
PROFILES = {
    "tech_modernization": {
        "approve": (0.58, 0.58, 0.57, 0.43, 0.44, 0.55),
        "defer": (0.54, 0.50, 0.44, 0.47, 0.54, 0.49),
        "redirect": (0.47, 0.54, 0.52, 0.55, 0.57, 0.53),
        "kill": (0.42, 0.42, 0.43, 0.58, 0.55, 0.44),
    },
    "compliance": {
        "prioritize": (0.59, 0.53, 0.55, 0.45, 0.45, 0.58),
        "escalate": (0.56, 0.51, 0.47, 0.57, 0.56, 0.53),
        "restructure": (0.48, 0.54, 0.49, 0.53, 0.58, 0.48),
        "defer": (0.42, 0.45, 0.46, 0.48, 0.45, 0.42),
    },
    "field_ops": {
        "dispatch": (0.56, 0.55, 0.59, 0.45, 0.41, 0.55),
        "escalate": (0.55, 0.54, 0.52, 0.57, 0.57, 0.52),
        "reassign": (0.50, 0.52, 0.45, 0.47, 0.53, 0.49),
        "defer": (0.43, 0.45, 0.42, 0.55, 0.57, 0.46),
    },
    "vendor_eval": {
        "select": (0.57, 0.59, 0.56, 0.42, 0.45, 0.56),
        "shortlist": (0.53, 0.54, 0.50, 0.49, 0.48, 0.52),
        "renegotiate": (0.51, 0.45, 0.48, 0.53, 0.56, 0.51),
        "reject": (0.42, 0.42, 0.44, 0.58, 0.57, 0.44),
    },
}


class Initiative(TypedDict):
    id: str
    enterprise: str
    category: str
    label: str
    factors: dict[str, float]
    difficulty: str
    oracle_action: str
    text: str


def factor_sample(count: int, rng: random.Random) -> list[dict[str, float]]:
    """Mix shared delivery readiness with independent variation, identically for every enterprise."""
    rows: list[dict[str, float]] = [{} for _ in range(count)]
    readiness = [rng.random() for _ in rows]
    for name in FACTORS:
        # Projects often share several favorable conditions, but individual axes can disagree.
        direction = -1 if name in ("technical_risk", "dependency_complexity") else 1
        order = sorted(
            range(count),
            key=lambda i: direction * readiness[i] + rng.uniform(-0.20, 0.20),
        )
        for rank, i in enumerate(order):
            rows[i][name] = round((rank + rng.random()) / count, 5)
    return rows


class Evidence(NamedTuple):
    dominant_share: float
    opposing_share: float
    opposing_axes: int


def decide(
    enterprise: str, category: str, factors: dict[str, float]
) -> tuple[str, Evidence]:
    """Compare weighted squared distances and measure conflict with the runner-up."""
    primary = DOMINANT[enterprise]
    distances = {}
    for level, (action, center) in zip(
        (0.90, 0.64, 0.36, 0.10), PROFILES[category].items(), strict=True
    ):
        terms = []
        for name, coordinate in zip(FACTORS, center, strict=True):
            if name == primary:
                coordinate = 1 - level if name == "technical_risk" else level
            weight = 2.5 if name == primary else 1.0
            terms.append(weight * (factors[name] - coordinate) ** 2)
        distances[action] = terms
    winner, runner = sorted(distances, key=lambda a: sum(distances[a]))[:2]
    # Each signed difference is one factor's vote between the closest two actions.
    votes = [b - a for a, b in zip(distances[winner], distances[runner], strict=True)]
    support = sum(abs(v) for v in votes)
    if not support:
        return winner, Evidence(0.0, 0.5, 0)
    return winner, Evidence(
        max(votes) / support,
        -sum(min(v, 0) for v in votes) / support,
        sum(v < 0 for v in votes),
    )


# The named NovaTech projects are used by the propagation graph. Every graph
# label is taken from the same initiative that supplies its factors and oracle.
PORTFOLIO = {
    "tech_modernization": (
        ("SAP S/4HANA migration", "retire an aging production-planning system"),
        ("Cloud infrastructure rollout", "provision the new hosting environment"),
        ("Master data migration", "reconcile item records before cutover"),
        ("API gateway rollout", "publish a common interface for operational systems"),
        ("Network segmentation", "separate production traffic from office systems"),
        (
            "Identity platform upgrade",
            "consolidate sign-in across internal applications",
        ),
    ),
    "field_ops": (
        (
            "Dispatch routing integration",
            "send daily assignments to crews through the API",
        ),
        (
            "Crew scheduling integration",
            "synchronize shift availability through the API",
        ),
        ("Spare parts allocation", "reserve materials for upcoming visits"),
        ("Work order intake", "route incoming work to the right depot"),
        ("Mobile inspection rollout", "capture inspection findings at the job site"),
    ),
    "compliance": (
        (
            "Audit evidence reconciliation",
            "trace migrated records back to source approvals",
        ),
        (
            "Environmental permit review",
            "reconcile monitoring logs with permit conditions",
        ),
        (
            "Regulatory reporting update",
            "document exceptions before the filing deadline",
        ),
        ("Access certification", "resolve dormant privileges before the annual audit"),
        ("Waste manifest review", "match shipping manifests to disposal certificates"),
    ),
    "vendor_eval": (
        (
            "Cloud services renewal",
            "validate capacity commitments under the hosting agreement",
        ),
        ("Maintenance supplier review", "compare response times for equipment repairs"),
        ("Telemetry provider selection", "assess coverage for remote monitoring sites"),
        ("Fleet contract review", "compare renewal terms across vehicle classes"),
        ("Data licensing review", "check usage rights before the next renewal"),
    ),
}
SITES = (
    "Pune",
    "Austin",
    "Lyon",
    "Monterrey",
    "Bristol",
    "Penang",
    "Denver",
    "Dublin",
    "Osaka",
)
DESCRIPTORS = {
    "strategic_alignment": ("peripheral to", "partly aligned with", "central to"),
    "projected_roi": ("modest", "moderate", "substantial"),
    "resource_availability": (
        "a staffing shortfall",
        "partial team coverage",
        "a fully staffed team",
    ),
    "technical_risk": (
        "little integration risk",
        "some integration uncertainty",
        "significant implementation risk",
    ),
    "dependency_complexity": (
        "one upstream handoff",
        "several upstream handoffs",
        "a chain of cross-team prerequisites",
    ),
    "sponsor_engagement": ("quarterly", "monthly", "weekly"),
}


def describe(
    enterprise: str, category: str, index: int, factors: dict[str, float]
) -> tuple[str, str]:
    projects = PORTFOLIO[category]
    project, purpose = projects[index % len(projects)]
    site = SITES[(index // len(projects) + index % len(projects)) % len(SITES)]
    label = project if index < len(projects) else f"{project} ({site})"
    alignment, roi, team, risk, dependencies, cadence = (
        DESCRIPTORS[name][min(int(3 * factors[name]), 2)] for name in FACTORS
    )
    delivery = f"The delivery plan has {team}, {risk} and {dependencies}."
    business = (
        f"The sponsor reviews progress {cadence} on a proposal {alignment} "
        f"the enterprise strategy, with {roi} expected returns."
    )
    if index % 3 == 0:
        text = f"{project} would help {enterprise} {purpose} in {site}. {delivery} {business}"
    elif index % 3 == 1:
        text = (
            f"At its {site} site, {enterprise} is assessing a project to {purpose}. "
            f"{project} is {alignment} the enterprise strategy and projects {roi} returns. "
            f"The sponsor's {cadence} review covers {team}, {risk} and {dependencies}."
        )
    else:
        text = (
            f"The {site} team at {enterprise} proposed {project} to {purpose}. "
            f"With {team} and {dependencies}, the plan carries {risk}. "
            f"The sponsor meets {cadence} to review {roi} projected returns on work {alignment} the strategy."
        )
    return label, text


def assign_difficulty(rows: list[Initiative], evidence: list[Evidence]) -> None:
    """Calibrate difficulty across the portfolio using signed winner/runner-up evidence."""
    # Clear agreement or one large supporting vote makes an easy decision.
    order = sorted(
        range(len(rows)),
        key=lambda i: (evidence[i].opposing_axes == 0, evidence[i].dominant_share),
        reverse=True,
    )
    easy_count = round(0.40 * len(rows))
    hard_count = round(0.25 * len(rows))
    for i in order[:easy_count]:
        rows[i]["difficulty"] = "easy"
    # At least two opposing axes plus a supporting axis give a multi-way conflict.
    contested = sorted(
        order[easy_count:],
        key=lambda i: (evidence[i].opposing_axes >= 2, evidence[i].opposing_share),
        reverse=True,
    )
    for i in contested[:hard_count]:
        rows[i]["difficulty"] = "hard"


def generate(seed: int = 42) -> list[Initiative]:
    rng = random.Random(seed)
    rows: list[Initiative] = []
    evidence: list[Evidence] = []
    for enterprise, counts in MIX.items():
        sequence = 0
        for category, count in counts.items():
            for index, factors in enumerate(factor_sample(count, rng)):
                sequence += 1
                action, comparison = decide(enterprise, category, factors)
                label, text = describe(enterprise, category, index, factors)
                rows.append(
                    Initiative(
                        id=f"TRM-{CODES[enterprise]}-{sequence:04d}",
                        enterprise=enterprise,
                        category=category,
                        factors=factors,
                        label=label,
                        difficulty="medium",
                        oracle_action=action,
                        text=text,
                    )
                )
                evidence.append(comparison)
    assign_difficulty(rows, evidence)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--out", type=Path, default=DATA_DIR / "synthetic_initiatives_350.json"
    )
    args = parser.parse_args()
    rows = generate(args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"Wrote {len(rows)} initiatives to {args.out}")


if __name__ == "__main__":
    main()
