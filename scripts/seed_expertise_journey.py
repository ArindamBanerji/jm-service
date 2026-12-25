"""Seed the versioned, synthetic Expertise-in-Use journey through hosted HTTP routes.

Run python -m scripts.seed_expertise_journey for local preflight. Writes require
--apply --target URL --tenant ID --journal PATH. Use a dedicated empty Pro+
tenant. Configure JM_API_KEY and a registered v1 Ed25519 demo oracle key via
JM_JOURNEY_SIGNING_KEY (raw hex). Keep the journal in a private directory.
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import NAMESPACE_URL, uuid5

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from filelock import FileLock
from jm_sdk.models import Score
from fixtures.expertise_journey.truth_generator import determine_truth, generate_factors

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures/expertise_journey/v1.json"
EXPORT = ROOT / "artifacts/expertise_journey/summary.json"
Json = dict[str, Any]


@dataclass
class JourneySummary:
    version: str
    spaces: dict[str, Json]

    def export(self, path: Path = EXPORT) -> None:
        write_json(path, {
            "version": self.version,
            "evidence": "SYNTHETIC",
            "method": "Cumulative agreement on signed final outcomes in verification order. "
                      "Fixture noise varies over time. Compare learned and cold accuracy on the same pairs in JEV.",
            "spaces": self.spaces,
        })


def write_json(path: Path, obj: Json) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            json.dump(obj, tmp, indent=2, allow_nan=False)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class Conflict(RuntimeError):
    """A conflicting remote write cannot be established as an identical replay."""


@dataclass
class JourneyClient:
    http: httpx.Client
    tenant: str
    signer: Ed25519PrivateKey | None = None
    sleep: Callable[[float], None] = time.sleep

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(6):
            response = self.http.request(method, path, **kwargs)
            if response.status_code == 409:
                raise Conflict(f"Conflicting state at {path}; journal retained")
            if response.status_code != 429:
                return response
            detail = response.json()
            if attempt == 5 or detail.get("error") != "rate_limited":
                break
            self.sleep(max(1, int(response.headers["Retry-After"])))
        response.raise_for_status()
        return response

    def data(self, method: str, path: str, **kwargs: Any) -> Json:
        return self.request(method, path, **kwargs).raise_for_status().json()


def space_config(fixture: Json, name: str) -> Json:
    return {"name": name, "categories": fixture["categories"], "actions": fixture["actions"],
            "factors": fixture["factors"], "oracle_policy": fixture["oracle_policy"],
            "evidence_policy": "attested_only",
            "prior": sum(([0.2] * len(fixture["factors"]), [0.8] * len(fixture["factors"])), [])
            * len(fixture["categories"])}


def category_schedule(fixture: Json, phase: str) -> list[tuple[str, int, bool]] | None:
    """Build the explicit category/verification schedule from the fixture."""
    spec = fixture["spaces"][phase]
    counts = spec.get("category_counts")
    verified = spec.get("verified_by_category")
    if not isinstance(counts, dict) or not isinstance(verified, dict):
        return None
    schedule: list[tuple[str, int, bool]] = []
    for category in fixture["categories"]:
        total = int(counts.get(category, 0))
        final_count = int(verified.get(category, 0))
        if final_count < 0 or final_count > total:
            raise Conflict(f"Invalid verification count for {phase}/{category}")
        schedule.extend((category, ordinal, ordinal < final_count) for ordinal in range(total))
    if len(schedule) != int(spec["scores"]):
        raise Conflict(f"Category schedule for {phase} does not match its score count")
    if sum(item[2] for item in schedule) != int(spec["finals"]):
        raise Conflict(f"Category schedule for {phase} does not match its final count")
    return schedule


def remote_count(client: JourneyClient, sid: str) -> int:
    probe = client.request("GET", f"/v1/spaces/{sid}/decisions?limit=1")
    if probe.status_code == 404:
        probe = client.request("GET", f"/v1/spaces/{sid}/dashboard/recent-decisions?limit=1")
    present = bool(probe.raise_for_status().json()["items"])
    count = int(client.data("GET", f"/v1/spaces/{sid}/jev")["scored"])
    if present != bool(count):
        raise Conflict("Remote decision presence and JEV count disagree")
    return count


def inspect_target(client: JourneyClient, fixture: Json, state: Json) -> dict[str, Json]:
    usage = client.data("GET", "/v1/usage?details=true")
    if usage["tenant_id"] != client.tenant or usage["key_role"] != "owner":
        raise Conflict("Expected the specified demo tenant and its owner credential")
    if usage["plan"] not in ("pro", "business", "enterprise"):
        raise Conflict("The two-space Entity Memory journey requires Pro or above")
    page = client.data("GET", "/v1/spaces?limit=100")
    existing = {s["config"]["name"]: s for s in page["items"]}
    owned = state.get("spaces", {})
    if page["next_cursor"] or set(existing) - set(owned):
        raise Conflict("Unowned space on the target. Use a dedicated demo tenant.")
    issued = 0
    for name, rec in owned.items():
        space = existing.get(name)
        if rec.get("id") and (not space or space["id"] != rec["id"]):
            raise Conflict("Journal and remote space IDs differ")
        if not space:
            continue
        config = space["config"]
        if (any(config.get(k) != v for k, v in space_config(fixture, name).items())
                or config != rec.get("config", config)):
            raise Conflict("Owned space configuration changed")
        count = remote_count(client, space["id"])
        if count not in {rec["next"], rec["next"] + int(bool(rec.get("pending")))}:
            raise Conflict("Remote decisions do not match the seed journal")
        issued += count
    remaining = sum(s["scores"] for s in fixture["spaces"].values()) - issued
    if usage["quota"] is not None and remaining > usage["quota"] - usage["scored"]:
        raise Conflict("Insufficient remaining monthly decisions")
    if usage["spaces_limit"] is not None and usage["spaces_limit"] < len(fixture["spaces"]):
        raise Conflict("Insufficient space allowance")
    if usage["entities_limit"] is not None and usage["entities_limit"] < len(fixture["subjects"]):
        raise Conflict("Insufficient per-space entity allowance")
    return existing


def booking(fixture: Json, phase: str, index: int, verified: int) -> Json:
    spec = fixture["spaces"][phase]
    schedule = category_schedule(fixture, phase)
    subjects = fixture["subjects"]
    subject = subjects[verified % len(subjects)]
    if schedule is not None:
        category, ordinal, verify = schedule[index]
        factors = generate_factors(category, str(subject["id"]), ordinal)
        truth = determine_truth(category, str(subject["id"]), factors,
                                fixture["category_rules"], fixture.get("entity_overrides"))
        reference = f"journey-{phase}-{index:03}"
        payload = dict(reference={"reference_id": reference}, category=category,
                       factors=dict(zip(fixture["factors"], factors, strict=True)),
                       entity_id=subject["id"])
        return dict(score=payload, verify=verify, truth=truth, quality=subject["quality"],
                    key=str(uuid5(NAMESPACE_URL, fixture["version"] + "/" + reference)))

    # Spread unresolved bookings throughout the stream. Group each class by
    # its own ordinal so numeric periodicity cannot starve a category/subject.
    held = ((index + 1) * (spec["scores"] - spec["finals"]) // spec["scores"]
            > index * (spec["scores"] - spec["finals"]) // spec["scores"])
    active = fixture["active_categories"]
    cats = fixture["categories"][active:] if held else fixture["categories"][:active]
    ordinal = index - verified if held else verified
    high = (ordinal // active + ordinal % active) % 2
    value = 0.8 if high else 0.2
    truth_config = fixture["truth"]
    period = (truth_config["early_noise_every"]
              if verified < truth_config["switch_after"] else truth_config["later_noise_every"])
    # Synthetic oracle is fixed before scoring; disagreement is possible.
    action = fixture["actions"][high ^ int((verified + verified // active) % period == 0)]
    reference = f"journey-{phase}-{index:03}"
    payload = dict(reference={"reference_id": reference}, category=cats[ordinal % len(cats)],
                   factors=dict.fromkeys(fixture["factors"], value), entity_id=subject["id"])
    return dict(score=payload, verify=not held, truth=action, quality=subject["quality"],
                key=str(uuid5(NAMESPACE_URL, fixture["version"] + "/" + reference)))


def observation(client: JourneyClient, fixture: Json, sid: str, pending: Json, receipt: Score) -> Json:
    if client.signer is None:
        raise ValueError("Missing registered demo oracle signing key")
    at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    ref = pending["score"]["reference"]["reference_id"]
    body = dict(receipt_id=str(receipt.receipt_id), evidence_id=ref, observed_at=at,
                executed_action=pending["truth"], outcome_quality=pending["quality"])
    envelope = dict(key_id="v1", state="success", successful_action=pending["truth"])
    claims = dict(body, **envelope, protocol="jm-evidence-v1", tenant_id=client.tenant,
                  space_id=sid, reference_id=ref, oracle_policy=fixture["oracle_policy"], outcome_schema="quality_v1")
    encoded = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("ascii")
    return dict(body, signed_evidence=dict(envelope, signature=client.signer.sign(encoded).hex()))


def seed_space(client: JourneyClient, fixture: Json, phase: str, rec: Json, save: Callable[[], None]) -> Json:
    spec = fixture["spaces"][phase]
    base = "/v1/spaces/" + rec["id"]
    while rec["next"] < spec["scores"]:
        if not rec.get("pending"):
            rec["pending"] = booking(fixture, phase, rec["next"], len(rec["trajectory"]))
            save()
        p = rec["pending"]
        receipt = Score.model_validate(client.data("POST", base + "/score", json=p["score"],
                                                   headers={"Idempotency-Key": p["key"]}))
        if receipt.entity_count and receipt.entity_offset:
            rec["example"] = receipt.model_dump(include={"action", "category", "confidence", "revision",
                                                          "entity_offset", "entity_count", "entity_stats"})
        if p["verify"]:
            if "body" not in p:
                p["body"] = observation(client, fixture, rec["id"], p, receipt)
                save()
            if p["body"]["receipt_id"] != str(receipt.receipt_id):
                raise Conflict("Score replay returned a different receipt")
            v = client.data("POST", base + "/verify", json=p["body"])
            if v["verdict"] not in ("CONFIRM", "OVERRIDE") or v["evidence_source"] != "attested":
                raise Conflict("Expected a signed final verification")
            hits = (rec["trajectory"][-1] if rec["trajectory"] else 0) + (v["verdict"] == "CONFIRM")
            rec["trajectory"].append(hits)
        rec["next"] += 1
        rec.pop("pending")
        save()

    gates = client.data("GET", base + "/gate")["categories"]
    jev = client.data("GET", base + "/jev")
    entities = client.data("GET", base + "/entity-memory")["entities"]
    counts = {e["entity_id"]: e["count"] for e in entities}
    verified = sum(g["verified"] for g in gates)
    open_count = sum(g["status"] == "OPEN" for g in gates)
    if ((jev["scored"], jev["paired"], verified, open_count) !=
            (spec["scores"], spec["finals"], spec["finals"], spec["open"])
            or sum(counts.values()) != verified or sum(g["attested_count"] for g in gates) != verified):
        raise Conflict(f"{phase}: measured {jev['scored']} scored, {verified} finals, {open_count} open: {gates}")
    if phase == "mature" and (counts != {s["id"]: 50 for s in fixture["subjects"]}
                              or not rec.get("example") or rec["trajectory"][-1] == verified):
        raise Conflict("Mature quality counts, misses or receipt provenance missing")
    return dict(scored=jev["scored"], verified=verified, gates=gates, jev=jev,
                subject_counts=counts, receipt=rec.get("example"),
                accuracy_history=[dict(verified=i, confirmed=n, accuracy=n/i)
                                  for i, n in enumerate(rec["trajectory"], 1)])


def seed_journey(client: JourneyClient, fixture: Json, journal: Path) -> JourneySummary:
    if client.signer is None:
        raise ValueError("A registered demo oracle is required for writes")
    journal.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(journal) + ".lock", timeout=0):
        identity = dict(target=str(client.http.base_url), tenant=client.tenant, fixture=fixture)
        state = json.loads(journal.read_bytes()) if journal.exists() else dict(identity=identity, spaces={})
        if state["identity"] != identity:
            raise Conflict("Journal target, tenant or fixture differs")
        existing = inspect_target(client, fixture, state)
        def save() -> None:
            write_json(journal, state)
        summaries = {}
        for phase, spec in fixture["spaces"].items():
            name = spec["name"]
            rec = state["spaces"].setdefault(name, dict(next=0, trajectory=[]))
            if "id" not in rec:
                save()  # write creation intent before the idempotent space POST
                space = existing.get(name) or client.data("POST", "/v1/spaces", json=space_config(fixture, name))
                if remote_count(client, space["id"]):
                    raise Conflict("New space already contains decisions")
                rec.update(id=space["id"], config=space["config"])
                save()
            summaries[phase] = seed_space(client, fixture, phase, rec, save)
        return JourneySummary(fixture["version"], summaries)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--target", help="Explicit service origin, optionally including a mount prefix")
    parser.add_argument("--tenant", default=os.environ.get("JM_JOURNEY_TENANT"))
    parser.add_argument("--journal", type=Path)
    args = parser.parse_args()
    if args.apply and not (args.target and args.tenant and args.journal):
        parser.error("--apply requires --target, --tenant and --journal")
    url = httpx.URL(args.target or "http://127.0.0.1:8000")
    if url.scheme != "https" and not (url.scheme == "http" and url.host in ("localhost", "127.0.0.1", "::1")):
        parser.error("Use HTTPS or a loopback HTTP target")
    fixture = json.loads(FIXTURE.read_bytes())
    with httpx.Client(base_url=url, headers={"X-API-Key": os.environ["JM_API_KEY"]}) as http:
        client = JourneyClient(http, args.tenant or "")
        if args.apply:
            client.signer = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(os.environ["JM_JOURNEY_SIGNING_KEY"]))
            seed_journey(client, fixture, args.journal).export()
        else:
            usage = client.data("GET", "/v1/usage?details=true")
            client.tenant = args.tenant or usage["tenant_id"]
            state = json.loads(args.journal.read_bytes()) if args.journal and args.journal.exists() else {}
            inspect_target(client, fixture, state)
            print("Preflight passed for", client.tenant, "at", url)


if __name__ == "__main__":
    try:
        main()
    except Conflict as exc:
        raise SystemExit(str(exc)) from None
