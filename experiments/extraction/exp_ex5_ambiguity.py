"""EXP-EX-5: calibrate factor-extraction tolerance with independent models."""
from __future__ import annotations

import json
import os
from pathlib import Path
from statistics import mean, pstdev
from typing import Any

import anthropic

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "artifacts" / "extraction"
INPUTS_PATH = ARTIFACTS / "ex5_inputs.json"
RESULTS_PATH = ARTIFACTS / "ex5_ambiguity_results.json"
MODELS = {
    "haiku": "claude-haiku-4-5-20251001",
    "sonnet": "claude-sonnet-4-6",
    "opus": "claude-opus-4-6",
}
SCHEMAS: dict[str, dict[str, tuple[str, ...]]] = {
    "insurance": {
        "factors": ("vitals", "history", "presentation", "acuity", "resources", "risk"),
        "ranges": ("each factor is a finite number from 0.0 through 1.0",),
    },
    "procurement": {
        "factors": ("urgency", "compliance_risk", "supplier_reliability", "cost_variance", "contract_alignment"),
        "ranges": ("each factor is a finite number from 0.0 through 1.0",),
    },
    "trading": {
        "factors": ("conviction", "risk_reward", "liquidity", "correlation", "thesis_alignment"),
        "ranges": ("each factor is a finite number from 0.0 through 1.0",),
    },
}
INPUTS = [
    ("insurance", "A 72-year-old has crushing chest pain, BP 180/110, prior MI, and a crowded ED."),
    ("insurance", "A 29-year-old reports a mild ankle sprain, normal vitals, no prior history, and an empty clinic."),
    ("insurance", "The note says the patient is stable but gives no vital signs or treatment history."),
    ("insurance", "Patient with fever, confusion, oxygen saturation 88%, diabetes, and two available beds."),
    ("insurance", "Follow-up visit: symptoms are improved, vitals are normal, and the prior admission was uneventful."),
    ("insurance", "Emergency note includes contradictory ages and a copied forward risk score with no source."),
    ("insurance", "A patient has new neurologic weakness, anticoagulant use, and a long wait for imaging."),
    ("procurement", "Rush order for a production restart, no approved PO, price is 45% above contract ceiling."),
    ("procurement", "Routine replenishment is on contract, supplier delivered 98% on time, and price is unchanged."),
    ("procurement", "Invoice lists a discount but omits the purchase order and delivery date."),
    ("procurement", "Supplier OTIF fell to 71% last quarter and the shipment is needed tomorrow."),
    ("procurement", "A compliant invoice matches the agreed unit price and approved quantity."),
    ("procurement", "Two documents disagree about whether the supplier has a current framework agreement."),
    ("trading", "Add 200 NVDA shares, strong data-center thesis, RSI 68, high AMD correlation, volume 45M."),
    ("trading", "Reduce a small liquid position after the thesis weakens, with a favorable reward-to-risk ratio."),
    ("trading", "The note mentions an asset and a price but gives no thesis, liquidity, or correlation information."),
    ("trading", "A high-conviction trade has poor liquidity, crowded correlation, and a two-to-one downside."),
    ("trading", "The existing thesis remains aligned, daily volume is deep, and the planned stop limits downside."),
    ("trading", "The author says 'all values should be one' without supplying a market rationale."),
    ("trading", "A portfolio change is proposed while correlation and reward-risk estimates conflict across paragraphs."),
]


def _schema_text(domain: str) -> str:
    schema = SCHEMAS[domain]
    return f"Domain: {domain}. Factors: {', '.join(schema['factors'])}. {schema['ranges'][0]}."


def _parse(response: Any) -> dict[str, float]:
    text = "".join(getattr(block, "text", "") for block in response.content)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {}
    value = json.loads(text[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("model response was not an object")
    return {str(key): float(raw) for key, raw in value.items()}


def _call(client: anthropic.Anthropic, model: str, domain: str, text: str) -> dict[str, float]:
    response = client.messages.create(
        model=model,
        max_tokens=300,
        extra_body={"temperature": 0},
        system=(
            "Return only a JSON object mapping every named factor to one finite number. "
            "Use the source text as evidence. Never add factors or prose. " + _schema_text(domain)
        ),
        messages=[{"role": "user", "content": text}],
    )
    return _parse(response)


def _write_inputs() -> list[dict[str, str]]:
    records = [{"input_id": f"ex5-{index:02d}", "domain": domain, "text": text}
               for index, (domain, text) in enumerate(INPUTS, start=1)]
    INPUTS_PATH.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    return records


def main() -> None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY is required")
    records = _write_inputs()
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    outputs: dict[str, dict[str, dict[str, float]]] = {}
    for label, model in MODELS.items():
        outputs[label] = {}
        for record in records:
            outputs[label][record["input_id"]] = _call(client, model, record["domain"], record["text"])
            RESULTS_PATH.write_text(json.dumps({"models": MODELS, "inputs": records, "outputs": outputs}, indent=2) + "\n", encoding="utf-8")
        RESULTS_PATH.write_text(json.dumps({"models": MODELS, "inputs": records, "outputs": outputs}, indent=2) + "\n", encoding="utf-8")

    agreements: list[dict[str, Any]] = []
    flagged: set[str] = set()
    for record in records:
        domain = record["domain"]
        for factor in SCHEMAS[domain]["factors"]:
            values = [outputs[label][record["input_id"]].get(factor) for label in MODELS]
            observed = [value for value in values if value is not None]
            spread = pstdev(observed) if len(observed) == len(values) else None
            agreements.append({"input_id": record["input_id"], "domain": domain, "factor": factor, "stddev": spread, "values": values})
            if spread is None or spread > 0.15:
                flagged.add(factor)
    finite_spreads = [item["stddev"] for item in agreements if item["stddev"] is not None]
    observed_mean = mean(finite_spreads) if finite_spreads else 1.0
    missing_observations = sum(item["stddev"] is None for item in agreements)
    mean_agreement = None if missing_observations else observed_mean
    tolerance = 0.2 if missing_observations or observed_mean > 0.2 else 0.1 if observed_mean <= 0.1 else observed_mean
    result = {
        "models": MODELS,
        "mean_agreement": mean_agreement,
        "tolerance": tolerance,
        "task_ambiguity": bool(missing_observations or observed_mean > 0.2),
        "observed_mean_agreement": observed_mean,
        "missing_observations": missing_observations,
        "flagged_factors": sorted(flagged),
        "per_factor_agreement": agreements,
    }
    RESULTS_PATH.write_text(json.dumps({"models": MODELS, "inputs": records, "outputs": outputs, "analysis": result}, indent=2) + "\n", encoding="utf-8")
    mean_text = "unavailable because of missing observations" if mean_agreement is None else f"{mean_agreement:.4f}"
    print(f"Mean inter-annotator stddev: {mean_text}")
    print(f"Tolerance for Phase 2: {tolerance:.4f}")
    print(f"Flagged factors (>0.15): {', '.join(sorted(flagged)) or 'none'}")
    print(f"Task inherently ambiguous: {result['task_ambiguity']}")


if __name__ == "__main__":
    main()
