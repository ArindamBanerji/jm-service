"""DLJ customer journeys. Run against an isolated PostgreSQL service with

    python -m pytest tests/test_full_cycle_load.py -v -s --timeout=300

For a managed target, explicitly set BASE_URL and ADMIN_API_KEY.
Each run creates five new trial tenants.
Scoring latency measures a successful ten-item HTTP batch, including its response body.
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from threading import Barrier
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest


@dataclass(frozen=True)
class Profile:
    name: str
    project: str
    factors: tuple[str, str, str]
    subjects: tuple[str, ...]
    # Two descriptions and a typical factor vector for each category.
    cases: dict[str, tuple[str, str, tuple[float, float, float]]]


PROFILES = (
    Profile("Sentiment Analysis", "product-reviews-sentiment",
            ("clarity", "subjectivity", "topic_relevance"),
            ("desk lamp", "portable speaker", "kitchen scale", "travel charger", "alarm clock"), {
        "positive": ("The {s} still works perfectly after {n} weeks of daily use.",
                     "I tried {n} alternatives. This {s} was by far the easiest to set up.", (.88, .76, .96)),
        "negative": ("My {s} stopped responding after {n} days. The reset did nothing.",
                     "I had to restart the {s} {n} times before it would turn on.", (.92, .65, .95)),
        "neutral": ("The {s} arrived in {n} days with a printed manual.",
                    "I have used the {s} for {n} weeks. It works about as well as my old one.", (.8, .41, .9)),
    }),
    Profile("Support Ticket Routing", "support-ticket-triage",
            ("urgency", "complexity", "customer_tier"),
            ("standard", "business", "family", "monthly", "annual"), {
        "billing": ("Invoice #{ref} includes two renewal charges for the {s} plan.",
                    "Please send a corrected receipt for my {s} subscription, invoice #{ref}.", (.66, .44, .6)),
        "technical": ("Sync stops at the last attachment on my {s} plan. Error reference {ref}.",
                      "Export on the {s} plan produced an empty file again. Job ID {ref}.", (.85, .85, .6)),
        "account": ("The reset link for my {s} account expired before delivery. Ticket #{ref}.",
                    "I need to transfer ownership of our {s} account. Previous case #{ref}.", (.72, .56, .5)),
        "shipping": ("Order #{ref} from my {s} account says delivered, but the parcel never arrived.",
                     "Can you update the delivery address for order #{ref} on my {s} account?", (.78, .36, .55)),
    }),
    Profile("Content Moderation", "ugc-moderation",
            ("toxicity_signal", "context_sensitivity", "user_history"),
            ("repair guide", "photo challenge", "neighborhood swap", "recipe thread", "garden club"), {
        "safe": ("Thanks for the {s}! I tried {n} of the suggestions and they worked.",
                 "I saved {n} examples from the {s} for our next meeting.", (.08, .18, .25)),
        "flagged": ("Quit reposting that scam in the {s}. I've reported your fake links {n} times.",
                    "Only idiots follow the {s}. I've told you that {n} times already.", (.86, .6, .78)),
        "review_needed": ("Is the giveaway in the {s} real? It asks me to tag {n} friends.",
                          "The {s} keeps quoting my joke without the context. I've counted {n} reposts.",
                          (.42, .89, .46)),
    }),
    Profile("Medical Document Classification", "clinical-notes-classification",
            ("specificity", "abbreviation_density", "section_type"),
            ("wrist pain", "shoulder stiffness", "knee swelling", "ankle pain", "elbow tenderness"), {
        "diagnosis": ("Assessment after {n} weeks of {s}: probable overuse injury.",
                      "Exam for {s} on day {n}: localized inflammation without fever.", (.75, .32, .88)),
        "procedure": ("Ultrasound performed for {s}. Saved {n} views for review.",
                      "PT visit {n} for {s}: range of motion measured and documented.", (.88, .55, .78)),
        "medication": ("Medication review for {s}: OTC analgesic use reported on {n} days.",
                       "Follow-up for {s}: patient reports holding PRN medication for {n} days.", (.83, .73, .83)),
        "lab_result": ("Workup for {s}: CRP {n} mg/L; sample processed this morning.",
                       "ESR {n} mm/hr on repeat testing for persistent {s}.", (.95, .8, .92)),
        "referral": ("Referral to physical therapy for {s} persisting for {n} weeks.",
                     "Sports medicine review requested after {n} visits for {s}.", (.76, .28, .87)),
    }),
    Profile("Invoice Line Classification", "invoice-line-items",
            ("amount_pattern", "description_length", "vendor_category"),
            ("pump assembly", "drive shaft", "bearing kit", "valve housing", "filter cartridge"), {
        "material": ("Replacement {s}, lot {ref}, quantity {n} at $42.50 each.",
                     "Spare {s} from PO {ref}, {n} units received at dock.", (.83, .55, .75)),
        "service": ("Bench inspection of {s} on job {ref}, {n} technician hours.",
                    "Calibration labor for {s}, {n} hours billed to PO {ref}.", (.65, .72, .85)),
        "freight": ("Liftgate surcharge for {n} crates of {s}, shipment {ref}.",
                    "Outbound freight for {s}, {n} pallets on bill of lading {ref}.", (.72, .65, .9)),
        "tax": ("Local sales tax on {s}, invoice {ref}, taxable quantity {n}.",
                "Use tax adjustment for {n} units of {s} on PO {ref}.", (.93, .58, .63)),
        "discount": ("Volume rebate for {n} units of {s}, credit memo {ref}.",
                     "Early payment discount on {s}, invoice {ref}, net {n} days.", (.95, .68, .63)),
    }),
)


def make_batch(profile: Profile, tenant: str, actor: str, start: int) -> list[dict[str, Any]]:
    categories = list(profile.cases)
    rows = []
    for i in range(start, start + 10):
        variant, category_index = divmod(i, len(categories))
        category = categories[category_index]
        first, second, typical = profile.cases[category]
        template = (first, second)[variant % 2]
        subject = profile.subjects[(variant // 2) % len(profile.subjects)]
        number = 2 + variant // (2 * len(profile.subjects))
        text = template.format(s=subject, n=number, ref=4821 + i)
        rng = random.Random(f"{tenant}-{i}")
        factors = {name: round(max(0, min(1, v + rng.uniform(-.12, .12))), 3)
                   for name, v in zip(profile.factors, typical)}
        rows.append({"label_id": f"{tenant}-{i:03}", "text": text, "category": category,
                     "annotator_id": actor, "factors": factors})
    return rows


@dataclass
class Result:
    customer: int
    profile: Profile
    scored: dict[str, dict[str, Any]] = field(default_factory=dict)
    verified: set[str] = field(default_factory=set)
    exported: int = 0
    first_ms: list[float] = field(default_factory=list)
    second_ms: list[float] = field(default_factory=list)
    second_limited: int = 0
    verify_ms: list[float] = field(default_factory=list)
    throttles: Counter[str] = field(default_factory=Counter)
    passed: int = 0
    attempted: int = 0
    phase: str = "create key"
    error: str = ""

    def check(self, condition: bool, message: str) -> None:
        self.attempted += 1
        if not condition:
            raise AssertionError(message)
        self.passed += 1


@dataclass
class Reply:
    status: int
    body: bytes
    elapsed_ms: float
    retry_after: str | None

    def limit_reason(self) -> str:
        try:
            detail = json.loads(self.body).get("detail")
        except (ValueError, AttributeError):
            detail = None
        if isinstance(detail, dict) and detail.get("error") == "volume_exceeded":
            return str(detail.get("message", "volume exceeded"))
        return "HTTP 429" + (f" (Retry-After {self.retry_after})" if self.retry_after else "")


def request(result: Result, url: str, key: str, body: dict[str, Any] | None = None, *, admin: bool = False) -> Reply:
    req = Request(url, data=None if body is None else json.dumps(body).encode(),
                  headers={"Content-Type": "application/json"})
    # urllib follows redirects. Only the original target may receive this credential.
    req.add_unredirected_header("X-Admin-Key" if admin else "X-Api-Key", key)
    started = time.perf_counter()
    try:
        stream = urlopen(req, timeout=30)
    except HTTPError as error:
        stream = error
    with stream:
        data = stream.read()
        reply = Reply(stream.status, data, (time.perf_counter() - started) * 1000,
                      stream.headers.get("Retry-After"))
    if reply.status == 429:
        result.throttles[reply.limit_reason()] += 1
    return reply


def score_wave(url: str, key: str, tenant: str, actor: str, result: Result, *, second: bool) -> None:
    start = 50 if second else 0
    for offset in range(start, start + 50, 10):
        result.phase = f"score batch {offset // 10 + 1}"
        rows = make_batch(result.profile, tenant, actor, offset)
        payload = {"request_key": uuid4().hex, "items": rows}
        reply = request(result, url + "/labels/batch", key, payload)
        if reply.status == 429:
            if second:
                result.second_limited += 1
                continue
            delay = int(reply.retry_after) if reply.retry_after and reply.retry_after.isdecimal() else 1
            time.sleep(min(delay, 60))
            reply = request(result, url + "/labels/batch", key, payload)
        result.check(reply.status == 200, f"batch returned HTTP {reply.status}")
        batch = json.loads(reply.body)
        expected = {row["label_id"]: row for row in rows}
        scores = batch["results"]
        result.check(batch["batch_size"] == len(scores) == len(rows)
                     and {score["label_id"] for score in scores} == expected.keys(),
                     "batch receipt does not match the ten submitted IDs")
        for score in scores:
            label = score["label_id"]
            result.check(isinstance(score.get("decision_id"), str) and bool(score["decision_id"])
                         and score.get("recommended_action") in {"approve", "reject"}
                         and type(score.get("confidence")) in (int, float) and 0 <= score["confidence"] <= 1
                         and score.get("category") == expected[label]["category"],
                         f"invalid scoring result for {label}")
            result.scored[label] = {**expected[label], "confidence": score["confidence"]}
        (result.second_ms if second else result.first_ms).append(reply.elapsed_ms)


def customer_journey(base: str, admin: str, result: Result, start: Barrier) -> None:
    actor = f"load-cust-{result.customer}"
    # Random hex can contain a nine-digit run and make this synthetic label
    # ID trip the PII validator. Preserve uniqueness without numeric PII shapes.
    suffix = uuid4().hex.translate(str.maketrans("0123456789", "ghijklmnop"))
    tenant = f"{actor}-{suffix}"
    profile = result.profile
    start.wait(timeout=15)
    reply = request(result, base + "/v1/admin/api-keys", admin,
                    {"tenant_id": tenant, "tenant_name": f"Load Customer {result.customer}"}, admin=True)
    result.check(reply.status == 200, f"key creation returned HTTP {reply.status}")
    account = json.loads(reply.body)
    key = account.get("api_key")
    result.check(isinstance(key, str) and re.fullmatch(r"[a-fA-F0-9]{64}", key) is not None
                 and account.get("tenant_id") == tenant, "invalid credential or tenant in admin response")

    result.phase = "create project"
    reply = request(result, base + "/v1/projects", key, {
        "name": profile.project, "public_domain_id": profile.project,
        "categories": list(profile.cases), "factors": list(profile.factors),
    })
    result.check(reply.status == 201, f"project creation returned HTTP {reply.status}")
    project = json.loads(reply.body)
    result.check(isinstance(project.get("id"), str) and bool(project["id"])
                 and project.get("public_domain_id") == profile.project, "invalid project identity")
    url = f"{base}/v1/projects/{project['id']}"
    score_wave(url, key, tenant, actor, result, second=False)

    for label in list(result.scored)[:20]:
        result.phase = f"verify {label}"
        reply = request(result, url + "/labels/verify", key, {
            "label_id": label, "actual_action": "approve", "verified_outcome": True, "annotator_id": actor,
        })
        result.check(reply.status in (200, 201), f"verification returned HTTP {reply.status}")
        receipt = json.loads(reply.body)
        result.check(receipt.get("label_id") == label and receipt.get("was_correct") is True
                     and receipt.get("action_taken") == "approve", "verification receipt mismatch")
        result.verify_ms.append(reply.elapsed_ms)
        result.verified.add(label)

    result.phase = "check queue"
    reply = request(result, url + "/next-batch", key)
    result.check(reply.status == 200, f"queue returned HTTP {reply.status}")
    queue = json.loads(reply.body)
    result.check(len(result.scored) == 50 and len(result.verified) == 20 and queue["total_pending"] == 30,
                 "expected 30 pending labels after 50 scored and 20 verified")
    result.check({item["id"] for item in queue["items"]} == result.scored.keys() - result.verified,
                 "queue contains missing, foreign or verified items")
    result.check(queue["strategy"] == "centroid_distance",
                 "learned queue ranking did not activate after 20 verifications")
    result.phase = "check project ownership"
    reply = request(result, base + "/v1/projects", key)
    result.check(reply.status == 200, f"project listing returned HTTP {reply.status}")
    result.check([p["id"] for p in json.loads(reply.body)] == [project["id"]],
                 "new tenant must see exactly its own project")
    score_wave(url, key, tenant, actor, result, second=True)
    result.check(len(result.scored) == 100 - 10 * result.second_limited,
                 "scored count disagrees with the attempted and rate-limited batches")

    result.phase = "export"
    reply = request(result, url + "/export?format=jsonl", key)
    result.check(reply.status == 200, f"export returned HTTP {reply.status}")
    rows = [json.loads(line) for line in reply.body.splitlines()]
    ids = {row["current_label_id"] for row in rows}
    result.check(len(rows) == len(ids) and ids == result.scored.keys(),
                 "export has missing, foreign, or duplicate labels")
    for row in rows:
        label = row["current_label_id"]
        original = result.scored[label]
        result.check(row["root_label_id"] == label and row["text"] is None
                     and row["category"] == original["category"] and row["confidence"] == original["confidence"],
                     f"exported identity, category or confidence differs for {label}")
        if label in result.verified:
            result.check(row["verified_outcome"] is True and bool(row["verified_at"])
                         and row["actual_action"] == "approve" and row["annotator_id"].startswith("Annotator A")
                         and row["review_state"] == "verified", f"verification metadata differs for {label}")
        else:
            result.check(row["verified_outcome"] is None and row["verified_at"] is None,
                         f"unexpected verification metadata for {label}")
    result.exported = len(rows)


def p50(times: list[float]) -> str:
    return f"{median(times):.1f} ms" if times else "n/a"


def p95_ms(samples: list[float]) -> float:
    assert samples, "No successful scoring batches available for p95"
    return sorted(samples)[math.ceil(.95 * len(samples)) - 1]


def report(results: list[Result]) -> None:
    print("\nFULL CYCLE LOAD TEST — 5 CONCURRENT CUSTOMERS\n" + "=" * 65)
    print("| Customer | Domain | Items | Verified | Export | Latency p50 | Status |")
    print("|---|---|---|---|---|---|---|")
    scoring = []
    for r in results:
        samples = r.first_ms + r.second_ms
        scoring.extend(samples)
        status = "FAIL" if r.error else "PASS (rate-limited)" if r.second_limited else "PASS"
        print(f"| {r.customer} | {r.profile.name} | {len(r.scored)} | {len(r.verified)} | {r.exported} "
              f"| {p50(samples)} | {status} |")
    for r in results:
        print(f"Customer {r.customer}: wave 1 p50 {p50(r.first_ms)}, wave 2 p50 {p50(r.second_ms)}, "
              f"verification p50 {p50(r.verify_ms)}")
        for reason, count in r.throttles.items():
            print(f"  {count} requests limited: {reason}")
        if r.error:
            print(f"  FAILED during {r.phase}: {r.error}")
    p95 = f"{p95_ms(scoring):.1f} ms" if scoring else "n/a"
    print(f"Total items scored: {sum(len(r.scored) for r in results)}")
    print(f"Total verifications: {sum(len(r.verified) for r in results)}")
    print(f"Scoring p50: {p50(scoring)}\nScoring p95: {p95} ({len(scoring)} successful batches)")
    print(f"Export success: {sum(r.exported > 0 for r in results)}/{len(results)}")
    print(f"Rate limit hits: {sum(r.throttles.total() for r in results)}")
    print(f"All assertions: {sum(r.passed for r in results)}/{sum(r.attempted for r in results)} passed")


def test_full_cycle_load() -> None:
    base = os.environ.get("BASE_URL")
    if base:
        admin = os.environ.get("ADMIN_API_KEY")
        if not admin:
            raise AssertionError("Set ADMIN_API_KEY for the configured BASE_URL.")
        run_full_cycle(base.rstrip("/"), admin)
    else:
        subprocess.run(
            [sys.executable, "-m", "tests.release_server", "--full-cycle"],
            cwd=Path(__file__).resolve().parents[1], check=True,
        )


def run_full_cycle(base: str, admin: str) -> None:
    results = [Result(i, profile) for i, profile in enumerate(PROFILES, 1)]
    start = Barrier(len(results))
    with ThreadPoolExecutor(max_workers=len(results)) as pool:
        jobs = {pool.submit(customer_journey, base, admin, r, start): r for r in results}
        for job in as_completed(jobs):
            try:
                job.result()
            except Exception as error:
                jobs[job].error = f"{type(error).__name__}: {error}"
    report(results)
    failures = [f"{r.profile.name} ({r.phase}): {r.error}" for r in results if r.error]
    if failures:
        pytest.fail("\n".join(failures))
    batches = [r.first_ms + r.second_ms for r in results]
    assert all(len(customer) >= 2 for customer in batches)
    overall = p95_ms([ms for customer in batches for ms in customer])
    first = p95_ms([customer[0] for customer in batches])
    last = p95_ms([customer[-1] for customer in batches])
    # This is a local development gate around concurrent PostgreSQL startup,
    # HTTP and fixture work; it is not the production entity-scoring SLA.
    assert overall < 1500, f"Scoring batch p95 was {overall:.1f} ms (limit 1500 ms)"
    assert last < 2 * first, f"Scoring batch p95 grew from {first:.1f} to {last:.1f} ms"
