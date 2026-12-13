"""Paired, visit-level NHAMCS experiment using the hosted ASGI application."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
from fastapi.testclient import TestClient
from jm_hosted.config import Settings
from jm_hosted.main import create_app

import nhamcs_eval_v1 as historical
import nhamcs_parser_v3 as parser

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "nhamcs_data/ed2021"
ACTIONS = historical.ACTIONS


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def intake(rows: list[dict[str, Any]], source: Path) -> dict[str, dict[str, float]]:
    wanted = {r["id"]: r for r in rows}
    if len(wanted) != len(rows):
        raise ValueError("Duplicate visit identifier")
    result = {}
    matched = 0
    with source.open(encoding="ascii") as stream:
        for i, line in enumerate(stream, 1):
            key = f"NHAMCS-{i:05d}"
            if key not in wanted:
                continue
            matched += 1
            esi = parser.safe_int(line, parser.COL_IMMEDR)
            if wanted[key]["esi_level"] != esi or parser.disposition_to_action(line) != wanted[key]["physician_action"]:
                raise ValueError(f"Source mismatch at {key}")
            if esi in (1, 2, 3, 4, 5):
                result[key] = {"urgency": (5 - esi) / 4, "stability": parser.extract_factors(line)["vitals_stability"]}
    if matched != len(rows):
        raise ValueError("Unmatched visit")
    return result


def choose(train: list[dict[str, Any]], readings: dict[str, dict[str, float]]) -> str:
    """Choose the measurement with greater between-disposition variance on training visits."""
    def separation(field: str) -> float:
        means = [np.mean([readings[r["id"]][field] for r in train if r["physician_action"] == a]) for a in ACTIONS]
        return float(np.var(means))
    return max(("urgency", "stability"), key=separation)


def run_arm(train: list[dict[str, Any]], test: list[dict[str, Any]], readings: dict[str, dict[str, float]],
            prior: list[float], mode: str, field: str) -> dict[str, str]:
    app = create_app(in_memory=True, settings=Settings(database_url="", jm_env="development", entity_mutation_limit=10000))
    with TestClient(app, headers={"X-API-Key": "demo-owner-a"}) as client:
        def call(method: str, path: str, body: Any, **kw: Any) -> Any:
            response = client.request(method, "/v1" + path, json=body, **kw)
            if response.is_error:
                raise ValueError(f"{method} {path} returned {response.status_code}: {response.text}")
            return response.json()
        space = call("POST", "/spaces", {"name": "eval", "categories": ["intake"], "actions": ACTIONS,
            "factors": ["reading"], "prior": prior, "oracle_policy": "reported"})["id"]
        base = f"/spaces/{space}"
        epoch = call("POST", base + "/epochs", {"categories": ["intake"], "actions": ACTIONS,
                    "factors": ["reading"], "expressions": {}, "prior": prior})
        call("POST", base + f"/epochs/{epoch['id']}/activate", {"expected_epoch": None})
        if mode != "raw":
            spec: dict[str, Any] = {"path": f"state.{field}", "kind": "number", "minimum": 0, "maximum": 1}
            if mode.startswith("linked"):
                spec["linked_entity"] = {"relationship": "intake", "direction": "out"}
            call("PUT", base + "/entity-config", {"fields": {"reading": [spec]}, "mappings": [
                {"category": "intake", "entity_type": "project", "factors": {"reading": "reading"}}]})
        predictions = {}
        for i, row in enumerate(train + test):
            visit = row["id"]
            state = readings[visit]
            body: dict[str, Any] = {"reference": {"reference_id": visit}, "category": "intake"}
            if mode == "raw":
                body["factors"] = {"reading": state[field]}
            else:
                linked = mode.startswith("linked")
                body["entity_id"] = call("POST", "/entities", {"space_id": space, "entity_type": "project",
                                        "state": {} if linked else state})["id"]
                if linked:
                    peer = call("POST", "/entities", {"space_id": space, "entity_type": "system", "state": state})["id"]
                    call("POST", f"/entities/{body['entity_id']}/links", {"target_entity_id": peer, "link_type": "intake"})
            scored = call("POST", base + "/score", body, headers={"Idempotency-Key": str(uuid4())})
            if i < len(train):
                final = call("POST", base + "/verify", {"receipt_id": scored["receipt_id"], "evidence_id": "outcome",
                    "executed_action": row["physician_action"], "observed_at": datetime.now(timezone.utc).isoformat()})
                if final["resolved_action"] != row["physician_action"]:
                    raise ValueError("Training verification mismatch")
            else:
                predictions[visit] = scored["action"]
        return predictions


def metrics(truth: dict[str, str], predictions: dict[str, str]) -> dict[str, Any]:
    support = Counter(truth.values())
    correct = Counter(a for k, a in truth.items() if predictions[k] == a)
    return {"correct": sum(correct.values()), "total": len(truth), "support": dict(support),
        "recall": {a: correct[a] / support[a] if support[a] else None for a in ACTIONS},
        "prediction_counts": dict(Counter(predictions.values()))}


def write_artifacts(output: Path, manifest: dict[str, Any], results: dict[str, Any]) -> None:
    def checksum(value: Any) -> str:
        return digest(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())
    manifest["hashes"].update({
        "policy": checksum([manifest["policy"], manifest["routing"], manifest["normalization"],
                            ACTIONS, [s["prior"] for s in results["seeds"]]]),
        "splits": checksum(manifest["splits"]), "results": checksum(results),
        "jm_v2_nhamcs.py": digest(Path(__file__).read_bytes()),
    })
    output.mkdir(parents=True, exist_ok=True)
    for name, payload in (("manifest", manifest), ("results", results)):
        (output / f"{name}.json").write_text(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def evaluate(data: Path, output: Path, seeds: list[int]) -> None:
    rows = json.loads(data.read_text())
    readings = intake(rows, SOURCE)
    with redirect_stdout(io.StringIO()):
        original = historical.experiment_a_train_test(rows)
    results: dict[str, Any] = {"historical": original, "seeds": []}
    splits = []
    paired: dict[str, list[int]] = defaultdict(list)
    for seed in seeds:
        train, test = historical.stratified_split(rows, seed=seed)
        train, test = ([r for r in part if r["id"] in readings] for part in (train, test))
        splits.append({"seed": seed, "train": [r["id"] for r in train], "held_out": [r["id"] for r in test]})
        truth = {r["id"]: r["physician_action"] for r in test}
        prior = [float(np.mean([readings[r["id"]]["urgency"] for r in train if r["physician_action"] == a])) for a in ACTIONS]
        selected = choose(train, readings)
        predictions = {mode: run_arm(train, test, readings, prior, mode, field) for mode, field in
                       (("raw", "urgency"), ("identity", "urgency"), ("linked_identity", "urgency"), ("linked_selected", selected))}
        if predictions["raw"] != predictions["identity"] or predictions["raw"] != predictions["linked_identity"]:
            raise RuntimeError("Held-out representation parity failed")
        predictions["majority_discharge"] = dict.fromkeys(truth, "discharge")
        for visit, actual in truth.items():
            paired[visit].append(int(predictions["linked_selected"][visit] == actual) - int(predictions["raw"][visit] == actual))
        results["seeds"].append({"seed": seed, "selected": selected, "prior": prior,
            "metrics": {arm: metrics(truth, pred) for arm, pred in predictions.items()}, "predictions": predictions})
        print(f"Completed seed {seed}", flush=True)
    groups = list(paired.values())
    sums, sizes = np.array([sum(g) for g in groups]), np.array([len(g) for g in groups])
    draw = np.random.default_rng(42).integers(len(groups), size=(2000, len(groups)))
    results["selected_minus_raw"] = {"difference": sums.sum() / sizes.sum(), "visits": len(groups),
        "bootstrap_95": np.quantile(sums[draw].sum(axis=1) / sizes[draw].sum(axis=1), [.025, .975]).tolist()}
    manifest = {"cohort_size": len(rows), "joined": len(rows), "observed_triage": len(readings),
        "join": "NHAMCS- plus one-based ed2021 physical row padded to five digits, within visit only",
        "normalization": "urgency=(5-IMMEDR)/4 for IMMEDR 1..5. Stability uses parser_v3 five intake vital normalization.",
        "routing": "Single intake category. Historical split strata use diagnosis for comparability.",
        "policy": "Reported physician disposition on training receipts only. Candidate with largest training between-class mean variance.",
        "splits": splits, "hashes": {p.name: digest(p.read_bytes()) for p in
            (data, SOURCE, Path(__file__), ROOT / "nhamcs_eval_v1.py", ROOT / "nhamcs_parser_v3.py")}}
    write_artifacts(output, manifest, results)


if __name__ == "__main__":
    logging.disable(logging.INFO)
    args = argparse.ArgumentParser()
    args.add_argument("--data", type=Path, default=ROOT / "nhamcs_clinical_1000.json")
    args.add_argument("--output", type=Path, default=ROOT / "artifacts/jm_v2/nhamcs")
    args.add_argument("--seeds", default="0,1,2,3,4")
    options = args.parse_args()
    evaluate(options.data, options.output, [int(s) for s in options.seeds.split(",")])
