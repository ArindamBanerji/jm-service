"""Generate fictional CDK dealer decisions; no scorer or API is used.

Seeds are the first 64 bits of SHA-256(dealer + experiment + seed + replicate),
with components separated by vertical bars. All clocks are simulated UTC.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from experiments.cdk import appointment_contract
from experiments.cdk.appointment_contract import FACTORS, SERVICES, repair_type_value

VERSION = "1.1.0"
DEALERS = ("honda_dallas", "bmw_scottsdale", "rural_chevy", "ford_midsize", "new_toyota")
PREFIX = ("HD", "BS", "RC", "FM", "NT")
SERVICE = SERVICES
SURFACES: dict[str, dict[str, Any]] = {
    "aiva": {"factors": FACTORS, "actions": ("offer_morning", "offer_afternoon", "offer_next_day"), "categories": SERVICE},
    "crm": {"factors": ("inquiry_source", "lead_age", "prior_contacts", "response_recency", "inventory_match", "buying_horizon"), "actions": ("call", "message", "defer"), "categories": ("internet", "phone", "walk_in")},
    "parts": {"factors": ("available_stock", "trailing_demand", "seasonal_index", "supplier_lead_time", "job_scope"), "actions": ("reduce_stock", "hold_stock", "increase_stock"), "categories": ("routine", "brakes", "seasonal", "special_order")},
    "pricing": {"factors": ("days_since_last_visit", "mileage", "condition", "market_comparable", "recon_estimate"), "actions": ("low_band", "middle_band", "high_band"), "categories": ("sedan", "suv", "truck", "luxury")},
    "upsell": {"factors": ("service_due", "days_since_last_visit", "work_scope", "prior_acceptance", "visit_budget"), "actions": ("offer_standalone", "offer_bundle", "defer_upsell"), "categories": SERVICE},
    "dispatch": {"factors": ("certification_match", "job_complexity", "bay_availability", "queue_load", "planned_scope"), "actions": ("eligible_specialist", "generalist", "reschedule"), "categories": SERVICE},
    "recall": {"factors": ("remedy_availability", "contactability", "prior_attempts", "days_open"), "actions": ("phone_followup", "text_followup", "email_followup"), "categories": ("airbag", "powertrain", "electrical")},
}
EX_SURFACES = {1: ("aiva",), 2: ("parts",), 3: ("pricing",), 4: ("crm",), 5: ("upsell", "dispatch", "parts"), 6: ("aiva",), 7: ("recall",), 8: ("aiva",)}
COUNTS = {1: (1000, 1000, 1000, 1000, 1000), 2: (500, 500, 500, 500, 500), 3: (240, 160, 100, 180, 180), 4: (600, 220, 90, 360, 300), 5: (150, 120, 50, 240, 140), 6: (500, 500, 180, 500, 500), 7: (360, 260, 100, 260, 220), 8: (600, 500, 180, 500, 500)}
START = datetime(2026, 1, 15, tzinfo=timezone.utc)


def seed_for(dealer: str, experiment: int, seed: int, replicate: int = 0) -> int:
    payload = f"{dealer}|EX-{experiment}|{seed}|{replicate}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")


def stamp(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def draw_category(rng: random.Random, dealer: str, surface: str) -> str:
    choices = SURFACES[surface]["categories"]
    if dealer == "rural_chevy" and surface in ("aiva", "upsell", "dispatch"):
        choices = choices[:2]
    if dealer == "bmw_scottsdale":
        if surface in ("aiva", "upsell", "dispatch"):
            return rng.choices(choices, weights=[1, 2, 3, 2, 4, 6, 2])[0]
        if surface == "pricing":
            return rng.choices(choices, weights=[1, 2, 1, 7])[0]
    return rng.choice(choices)


def factors_for(rng: random.Random, surface: str, category: str, when: datetime) -> list[float]:
    values = [round(rng.random(), 4) for _ in SURFACES[surface]["factors"]]
    if surface == "aiva":
        values[0] = round((when.hour - 8) / 10, 4)
        values[2] = repair_type_value(category)
    elif surface == "crm":
        values[0] = round(("internet", "phone", "walk_in").index(category) / 2, 4)
    elif surface == "parts":
        values[2] = round((1 + math.sin(2 * math.pi * (when.month - 1) / 12)) / 2, 4)
    return values


def eligible(surface: str, values: list[float]) -> list[str]:
    actions = list(SURFACES[surface]["actions"])
    if surface == "aiva":
        if values[4] > 0.88:
            actions.remove("offer_morning")
    elif surface == "crm":
        if values[3] > 0.9:
            actions.remove("call")
    elif surface == "parts":
        if values[0] < 0.15:
            actions.remove("reduce_stock")
    elif surface == "upsell":
        if values[4] < 0.2:
            actions.remove("offer_bundle")
    elif surface == "dispatch":
        if values[0] < 0.4:
            actions.remove("eligible_specialist")
        if values[2] < 0.15:
            actions.remove("generalist")
    elif surface == "recall":
        if values[1] < 0.2:
            actions.remove("phone_followup")
        if values[1] < 0.1:
            actions.remove("text_followup")
    return actions


def evaluate(rng: random.Random, surface: str, values: list[float], actions: list[str], holiday: int = 0) -> dict[str, Any]:
    outcomes: dict[str, dict[str, Any]] = {}
    for index, action in enumerate(actions):
        noise = rng.random()
        if surface == "aiva":
            preference = (0.4 if values[0] < 0.5 else 0.75)
            probability = max(0.1, min(0.97, 0.88 - 0.12 * values[4] + 0.08 * values[5] - 0.12 * abs(index / 2 - preference) - 0.17 * holiday))
            showed = noise < probability
            outcomes[action] = {"showed": showed, "value": round((1.0 if showed else 0.0) - 0.03 * index, 4)}
        elif surface == "crm":
            probability = max(0.01, 0.12 + 0.13 * values[4] - 0.06 * values[1] + (0.04 if action == "call" else 0.01 if action == "message" else -0.06))
            converted = noise < probability
            outcomes[action] = {"converted": converted, "deferred": action == "defer", "unsuccessful": not converted, "value": float(converted)}
        elif surface == "parts":
            demand = round(3 + 15 * values[1] * (0.6 + values[2]))
            ordered = max(0, round(3 + 12 * values[0] + (-6 if action == "reduce_stock" else 6 if action == "increase_stock" else 0)))
            filled = min(demand, ordered)
            outcomes[action] = {"stockout": filled < demand, "dead_stock": max(0, ordered - demand), "fill_rate": round(filled / max(1, demand), 4), "material_match": filled == demand, "value": round(filled / max(1, demand) - 0.02 * max(0, ordered - demand), 4)}
        elif surface == "pricing":
            market = 12000 + 35000 * values[3]
            net = round(market * (0.9 + 0.08 * values[2] - 0.07 * values[4]), 2)
            ask = market * (0.88 + index * 0.09)
            sold = noise < (0.9 - 0.13 * index)
            days = round(12 + 25 * index + 15 * values[0] + 8 * noise)
            outcomes[action] = {"net_sale_value": net if sold else None, "days_to_sale": days if sold else None, "unsold": not sold, "appraisal_value": round(ask, 2), "value": round(-abs(ask - net) / market - (0.1 if not sold else 0), 4)}
        elif surface == "upsell":
            match = noise < (0.5 + 0.22 * values[0] + (0.07 if action == "offer_bundle" else -0.15 if action == "defer_upsell" else 0))
            outcomes[action] = {"scope_match": match, "value": float(match)}
        elif surface == "dispatch":
            match = noise < (0.53 + 0.28 * values[0] if action == "eligible_specialist" else 0.58 if action == "generalist" else 0.3)
            outcomes[action] = {"assignment_match": match, "value": float(match)}
        elif surface == "recall":
            booked = noise < (0.27 + 0.15 * values[1] + (0.06 if action == "phone_followup" else 0))
            completed = booked and rng.random() < (0.6 + 0.2 * values[0])
            outcomes[action] = {"booked": booked, "remedy_completed_60d": completed, "value": float(completed)}
    correct = max(actions, key=lambda name: outcomes[name]["value"])
    return {"correct_action": correct, "outcome_by_action": outcomes}


def build_case(rng: random.Random, dealer: str, prefix: str, experiment: int, number: int, surface: str, *, link: str | None = None) -> dict[str, Any]:
    # Calendar positions are independent of case count; multiple cases may share a day.
    day = (number * 37 + rng.randrange(20)) % 365
    when = START + timedelta(days=day, hours=rng.randrange(8, 18), minutes=rng.choice((0, 15, 30, 45)))
    category = draw_category(rng, dealer, surface)
    values = factors_for(rng, surface, category, when)
    actions = eligible(surface, values)
    holiday = int(experiment == 8 and (day in range(315, 338) or day in range(345, 365)))
    delay = 60 if surface == "recall" else 90 if surface == "parts" else 30 if surface == "crm" else 45 if surface == "pricing" else 1
    case_id = f"{prefix}-EX{experiment}-{number:04d}" + (f"-{surface.upper()}" if experiment == 5 else "")
    result: dict[str, Any] = {
        "case_id": case_id, "occurrence_time": stamp(when), "maturity_time": stamp(when + timedelta(days=delay)),
        "category": category, "factors": values, "allowed_actions": actions,
        "environment": {"day_of_week": when.weekday(), "month": when.month, "advisor_count": 2 if dealer == "rural_chevy" else 4 if dealer == "honda_dallas" else 3, "holiday_period": holiday},
        "evaluation": evaluate(rng, surface, values, actions, holiday),
        "evidence": {"cancelled": rng.random() < 0.035, "missing": rng.random() < 0.06},
    }
    if experiment == 3:
        result["matched_vehicle_id"] = f"{prefix}-VEH-{(number - 1) // 3:04d}"
        result["appraiser_id"] = (number - 1) % 3 + 1
    if experiment == 5 and link is not None:
        result["repair_order_id"] = link
        result["cross_space_case_ids"] = [f"{prefix}-EX5-{number:04d}-{name.upper()}" for name in EX_SURFACES[5] if name != surface]
    if experiment == 6:
        result["transfer_role"] = "target" if dealer == "new_toyota" else "mismatched_source" if dealer == "rural_chevy" and number % 4 == 0 else "source"
    return result


def schema() -> dict[str, Any]:
    result: dict[str, Any] = {"version": VERSION, "factor_units": "finite normalized [0,1]", "nominal_encodings": {"repair_order_type": {service: repair_type_value(service) for service in SERVICE}, "inquiry_source": {"internet": 0.0, "phone": 0.5, "walk_in": 1.0}}, "holiday_mapping": {"ordinary": 0, "first_break_day_offsets": [315, 337], "second_break_day_offsets": [345, 364], "category": "service type remains unchanged; environment.holiday_period marks breaks"}, "surfaces": {}}
    fields = {"aiva": ("showed", "value"), "crm": ("converted", "deferred", "unsuccessful", "value"), "parts": ("stockout", "dead_stock", "fill_rate", "material_match", "value"), "pricing": ("net_sale_value", "days_to_sale", "unsold", "appraisal_value", "value"), "upsell": ("scope_match", "value"), "dispatch": ("assignment_match", "value"), "recall": ("booked", "remedy_completed_60d", "value")}
    for name, definition in SURFACES.items():
        result["surfaces"][name] = {"factors": [{"name": factor, "type": "number", "min": 0, "max": 1} for factor in definition["factors"]], "actions": list(definition["actions"]), "categories": list(definition["categories"]), "outcome_fields": list(fields[name])}
    return result


def write_json(path: Path, payload: Any) -> str:
    data = (json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def generate(seed: int, out: Path, replicate: int = 0) -> dict[str, Any]:
    revision = "sha256:" + hashlib.sha256(Path(__file__).read_bytes() + Path(appointment_contract.__file__).read_bytes()).hexdigest()
    manifest: dict[str, Any] = {"generator_version": VERSION, "code_revision": revision, "cli_arguments": {"seed": seed, "out": str(out), "replicate": replicate}, "generation_timestamp": stamp(START), "seed_derivation": "first 64 bits SHA-256 of dealer|EX-n|seed|replicate", "file_hashes": {}, "counts": {}}
    manifest["file_hashes"]["schema.json"] = write_json(out / "schema.json", schema())
    for dealer, prefix in zip(DEALERS, PREFIX):
        manifest["counts"][dealer] = {}
        for experiment in range(1, 9):
            rng = random.Random(seed_for(dealer, experiment, seed, replicate))
            surfaces = EX_SURFACES[experiment]
            count = COUNTS[experiment][DEALERS.index(dealer)]
            cases: list[dict[str, Any]] = []
            for number in range(1, count + 1):
                link = f"{prefix}-RO-{number:04d}" if experiment == 5 else None
                for surface in surfaces:
                    case = build_case(rng, dealer, prefix, experiment, number, surface, link=link)
                    if experiment == 5 and surface != surfaces[0]:
                        case["occurrence_time"] = cases[-1]["occurrence_time"]
                        event_time = datetime.fromisoformat(case["occurrence_time"].replace("Z", "+00:00"))
                        case["maturity_time"] = stamp(event_time + timedelta(days=90 if surface == "parts" else 1))
                        case["environment"]["day_of_week"] = event_time.weekday()
                        case["environment"]["month"] = event_time.month
                        if surface == "parts":
                            case["factors"][2] = round((1 + math.sin(2 * math.pi * (event_time.month - 1) / 12)) / 2, 4)
                            case["evaluation"] = evaluate(rng, surface, case["factors"], case["allowed_actions"])
                    if experiment == 3 and (number - 1) % 3 and cases:
                        matched = cases[-((number - 1) % 3)]
                        case["category"] = matched["category"]
                        case["factors"] = matched["factors"][:]
                        case["evaluation"] = evaluate(rng, surface, case["factors"], case["allowed_actions"])
                    cases.append(case)
            first = SURFACES[surfaces[0]]
            payload = {"experiment": f"EX-{experiment}", "dealer": dealer, "surface": surfaces[0] if len(surfaces) == 1 else "fixed_ops", "surfaces": list(surfaces), "factors": list(first["factors"]) if len(surfaces) == 1 else {name: list(SURFACES[name]["factors"]) for name in surfaces}, "actions": list(first["actions"]) if len(surfaces) == 1 else {name: list(SURFACES[name]["actions"]) for name in surfaces}, "categories": list(first["categories"]) if len(surfaces) == 1 else {name: list(SURFACES[name]["categories"]) for name in surfaces}, "cases": cases}
            if experiment == 5:
                for case in cases:
                    case["surface"] = case["case_id"].rsplit("-", 1)[-1].lower()
            relative = f"{dealer}/EX-{experiment}.json"
            manifest["file_hashes"][relative] = write_json(out / relative, payload)
            manifest["counts"][dealer][f"EX-{experiment}"] = len(cases)
    write_json(out / "manifest.json", manifest)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=21)
    parser.add_argument("--out", type=Path, default=Path("fixtures/cdk"))
    parser.add_argument("--replicate", type=int, default=0)
    args = parser.parse_args()
    generate(args.seed, args.out, args.replicate)


if __name__ == "__main__":
    main()
