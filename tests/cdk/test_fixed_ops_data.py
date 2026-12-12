"""Five proof groups for the D01 handoff. No upstream services or credentials."""

from __future__ import annotations

import gzip
from collections import Counter
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from experiments.cdk.fixed_ops.contracts import (
    ACTIONS,
    CATEGORIES,
    FACTORS,
    Appointment,
    ColdStartExample,
    Confirmation,
    Customer,
    Evidence,
    Manifest,
    LedgerRow,
    Policy,
    RepairOutcome,
    Scope,
    ServiceFlag,
    Visit,
    canonical,
    digest,
    read_manifest,
)
from experiments.cdk.fixed_ops.engine import Arm
from experiments.cdk.fixed_ops.generate import (
    ORIGIN,
    acceptance_vector,
    attendance_vector,
    generate,
    ident,
    local,
    read_rows,
    store_basis,
    stream,
)

CHECKED = Path(__file__).resolve().parents[2] / "experiments/cdk/data/seed-42/inputs"


@pytest.fixture(scope="module")
def package(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Manifest]:
    manifest = generate(42, tmp_path_factory.mktemp("d01"))
    return manifest.parent, read_manifest(manifest)


def files(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): digest(p.read_bytes()) for p in folder.rglob("*") if p.is_file()
    }


def test_deterministic_bytes(package: tuple[Path, Manifest], tmp_path: Path) -> None:
    folder, manifest = package
    assert manifest.scorer_target == "0.9.2"
    other = generate(42, tmp_path)
    assert files(other.parent) == files(folder) == files(CHECKED)
    assert read_manifest(other, digest((folder / "manifest.json").read_bytes())) == manifest
    for meta in manifest.files.values():
        with gzip.open(folder / meta.path, "rb") as f:
            assert sum(1 for _ in f) == meta.rows
    bad = tmp_path / "unknown.json"
    bad.write_bytes(canonical({**manifest.model_dump(mode="json"), "schema_version": "fixed-ops/999"}))
    with pytest.raises(ValidationError):
        read_manifest(bad)
    with pytest.raises(ValueError, match="hash mismatch"):
        read_manifest(other, "00" * 32)
    damaged = other.parent / manifest.files["cold-start"].path
    damaged.write_bytes(b"damaged fixture")
    with pytest.raises(ValueError, match="Invalid input artifact"):
        read_manifest(other)


def test_fleet_cardinality_and_ordered_axes(package: tuple[Path, Manifest]) -> None:
    folder, m = package
    assert CATEGORIES == ("maintenance", "repair", "recall", "warranty", "diagnostic", "tire_service")
    assert ACTIONS == {
        "attendance": ("leave_alone", "extra_confirm", "offer_better_slot", "hold_backfill", "flag_advisor"),
        "acceptance": (
            "present_first",
            "present_with_context",
            "stage_parts_now",
            "hold_parts_until_confirmed",
        ),
    }
    assert FACTORS == {
        "attendance": (
            "prior_show_rate",
            "confirmation_status",
            "days_since_last_visit",
            "appointment_lead_time",
            "time_slot_risk",
            "service_value",
        ),
        "acceptance": (
            "prior_approval_rate",
            "came_in_for_match",
            "estimate_vs_history",
            "days_since_last_decline",
            "service_urgency",
            "customer_tenure",
        ),
    }
    cases = [
        Appointment.model_validate(a)
        for key in m.files
        if key.startswith("base/") and key.endswith("/appointments")
        for a in read_rows(folder, m, key)
    ]
    assert len(cases) == len({a.id for a in cases}) == 1750
    assert sorted(Counter(a.store for a in cases).values()) == [350] * 5
    for r in read_rows(folder, m, "cold-start"):
        receipt = ColdStartExample.model_validate(r).receipt
        arm = Arm(receipt.scope)
        kind = receipt.scope.kind
        assert len(arm.centroids()) == (180 if kind == "attendance" else 144)
        assert set(arm.centroids()) == {0.5} and arm.prior_hash == r["prior_hash"]
        assert tuple(rank.action for rank in receipt.ranked) == ACTIONS[kind]
        assert all(rank.confidence == pytest.approx(1 / len(ACTIONS[kind])) for rank in receipt.ranked)
        assert receipt.gate_at_issue is not None
        assert receipt.gate_at_issue.state == "CLOSED" and receipt.gate_at_issue.verified == 0
        with pytest.raises(ValueError, match="Prior"):
            Arm(receipt.scope, prior=[0.5])
    first = cases[0]
    arm = Arm(
        Scope(scenario="CDK-06", store=first.store, kind="attendance", arm="pilot"), policy=Policy(minimum=1)
    )
    uniform = arm.centroids()
    explicit = Arm(arm.scope, prior=uniform)
    assert explicit.prior_hash == arm.prior_hash
    assert explicit.evaluate_panel([first]) == arm.evaluate_panel([first])
    original = arm.centroids()
    (ranking,) = arm.evaluate_panel([first])
    assert arm.sequence == 0 and arm.centroids() == original
    receipt = arm.issue(first)
    assert arm.issue(first) == receipt and ranking == receipt.ranked
    ro = RepairOutcome(
        event_id="ro",
        appointment=first.id,
        store=first.store,
        outcome="show",
        observed_at=first.scheduled_at,
        disposition="mature",
        ro="fictional",
    )
    evidence = Evidence(
        receipt_id=receipt.id, outcome=ro, supported_action=None, oracle_action="flag_advisor"
    )
    premature = ro.model_copy(update={"outcome": "no_show", "ro": None})
    with pytest.raises(ValueError, match="cutoff"):
        arm.observe(receipt, "extra_confirm", evidence.model_copy(update={"outcome": premature}))
    assert arm.observe(receipt, "extra_confirm", evidence).verdict == "NO_LABEL"
    assert arm.centroids() == original and arm.revision == 0
    final = evidence.model_copy(
        update={"outcome": ro.model_copy(update={"event_id": "ack"}), "supported_action": "extra_confirm"}
    )
    result = arm.observe(receipt, "extra_confirm", final)
    assert arm.observe(receipt, "extra_confirm", final) == result
    assert (result.verdict, result.learned, result.oracle_action, arm.revision) == (
        "OVERRIDE",
        True,
        "flag_advisor",
        1,
    )
    assert arm.centroids() != original and arm.snapshot(first.category).verified == 1
    assert arm.evaluate_gate(first.category, ro.observed_at).state == "CLOSED"
    qualified = Arm(arm.scope.model_copy(update={"arm": "review"}), policy=Policy(minimum=1))
    record = qualified.issue(first)
    confirming = Evidence(receipt_id=record.id, outcome=ro, supported_action=record.recommended)
    assert qualified.observe(record, record.recommended, confirming).verdict == "CONFIRM"
    assert qualified.snapshot(first.category).state == "CLOSED"
    assert qualified.evaluate_gate(first.category, ro.observed_at).state == "OPEN"
    with pytest.raises(ValueError, match="original"):
        arm.observe(record, record.recommended, confirming)
    with pytest.raises(ValueError, match="finalized"):
        arm.observe(
            receipt,
            "extra_confirm",
            final.model_copy(update={"outcome": ro.model_copy(update={"event_id": "again"})}),
        )


def test_as_of_features(package: tuple[Path, Manifest]) -> None:
    folder, m = package
    zone = ZoneInfo("America/Chicago")
    customers = [Customer.model_validate(c) for c in read_rows(folder, m, "base/honda/customers")]
    by_id = {c.id: c for c in customers}
    cutoff = local(ORIGIN - timedelta(days=32), 0, zone)
    history = [v for c in customers for v in c.visits]
    basis = store_basis(history, cutoff, zone)
    for row in read_rows(folder, m, "base/honda/appointments"):
        case = Appointment.model_validate(row)
        customer = by_id[case.customer]
        tomorrow = case.issued_at + timedelta(days=1)
        future = Visit(at=tomorrow, category=case.category, showed=True, approved=True, amount_cents=999999)
        expanded = customer.model_copy(update={"visits": (*customer.visits, future)})
        later = Confirmation(at=tomorrow, status="declined")
        assert attendance_vector(
            expanded,
            case.issued_at,
            case.scheduled_at,
            case.estimate_cents,
            (*case.confirmations, later),
            basis,
            zone,
            booked=case.booked_at,
        ) == (case.factors, case.missing)
    assert store_basis([*history, future], cutoff, zone) == basis
    for key in m.files:
        if not key.endswith("/appointments"):
            continue
        prefix = key.rsplit("/", 1)[0]
        client_history = {
            c["id"]: [v["at"] for v in c["visits"]] for c in read_rows(folder, m, prefix + "/customers")
        }
        maturity = {r["appointment"]: r["observed_at"] for r in read_rows(folder, m, prefix + "/outcomes")}
        for a in read_rows(folder, m, key):
            # Every serialized timestamp in these streams is a fixed-width UTC instant.
            assert all(at < a["issued_at"] for at in client_history[a["customer"]])
            assert all(c["at"] <= a["issued_at"] for c in a["confirmations"])
            assert a["issued_at"] <= a["scheduled_at"] < maturity[a["id"]]
    flags = [ServiceFlag.model_validate(r) for r in read_rows(folder, m, "acceptance/flags")]
    clients = {
        c["id"]: Customer.model_validate(c) for c in read_rows(folder, m, "acceptance/month/customers")
    }
    for f, expected in zip(flags[:2], (1.0, 0.25), strict=True):
        c = clients[f.customer]
        later_visit = future.model_copy(
            update={"at": f.issued_at + timedelta(days=1), "category": f.category}
        )
        future_c = c.model_copy(update={"visits": (*c.visits, later_visit)})
        assert f.factors[0] == expected
        assert acceptance_vector(future_c, f.issued_at, f.category, False, f.estimate_cents, f.urgency) == (
            f.factors,
            f.missing,
        )


def test_disjoint_cohorts_and_scenarios(package: tuple[Path, Manifest]) -> None:
    folder, m = package

    def rows(key: str) -> list[dict]:
        return list(read_rows(folder, m, key))

    seen: set[str] = set()
    for key in sorted(m.files):
        if key.endswith("/appointments"):
            cases = rows(key)
            ids = {a["id"] for a in cases}
            assert len(ids) == len(cases) and ids.isdisjoint(seen)
            seen.update(ids)
    donors = rows("acquisition/donors")
    assert len({d["store"] for d in donors}) == 24
    assert sum(d["catalog_shows"] for d in donors) == 6804
    for d in donors:
        assert d["store"] != "prestige/toyota" and m.files[d["training"] + "/appointments"].rows == 350
    for store, index in [("bayshore", 3), ("ridgeline", 1)]:
        cases = rows("diagnosis/" + store + "/appointments")
        misses = {
            ro["appointment"] for ro in rows("diagnosis/" + store + "/outcomes") if ro["outcome"] == "no_show"
        }
        assert (len(cases), len(misses)) == (350, 49)

        def mean_factor(absent: bool) -> float:
            vals = [a["factors"][index] for a in cases if (a["id"] in misses) == absent]
            return sum(vals) / len(vals)

        assert (mean_factor(True) - mean_factor(False)) * (1 if index == 3 else -1) > 0.1
    shock = [Appointment.model_validate(a) for a in rows("recall/injection/appointments")]
    assert len(shock) == 40 and all(a.category == "recall" and a.booked_at.date().day == 7 for a in shock)
    assert len(rows("recall/prehistory/appointments")) == sum((312, 189, 85, 45, 63, 92))
    (design,) = rows("recall/design")
    assert design["shock"] == [*design["control"], "recall/injection"]
    flags = [ServiceFlag.model_validate(r) for r in rows("acceptance/flags")]
    shows = {ro["appointment"] for ro in rows("acceptance/month/outcomes") if ro["outcome"] == "show"}
    assert len({f.id for f in flags}) == len({f.line for f in flags}) == 340
    assert len({f.customer for f in flags}) >= 32
    assert all(f.appointment in shows and not f.safety for f in flags)
    assert {f.id for f in flags}.isdisjoint(
        r["id"] for k in ("safety", "panel-flags", "followup-flag") for r in rows("acceptance/" + k)
    )
    safety = ServiceFlag.model_validate(rows("acceptance/safety")[0])
    arm = Arm(Scope(scenario="CDK-11", store=safety.store, kind="acceptance", arm="cold"))
    with pytest.raises(ValueError, match="safety"):
        arm.issue(safety)
    assert {"present_first", "present_with_context"} <= {
        e["oracle_action"] for e in rows("acceptance/panel-evaluation")
    }
    assert [(e["name"], e["action"]) for e in rows("acceptance/aliases")] == [
        ("Lisa Chen", "stage_parts_now"),
        ("Dave Marsh", "hold_parts_until_confirmed"),
    ]
    named_lines = rows("acceptance/named-ro-lines")
    for alias in rows("acceptance/aliases"):
        lines = [line for line in named_lines if line["ro"] == alias["ro"]]
        assert len({line["line"] for line in lines}) == 2
        assert {line["flag"] for line in lines} == {None, alias["flag"]}
        assert sum(line["cents"] for line in lines) == alias["ro_total_cents"]
    shelf = rows("acceptance/catalog-shelf")
    assert (
        sum(r["used"] for r in shelf) == 228 and sum(r["action"] == "stage_parts_now" for r in shelf) == 250
    )
    line = RepairOutcome.model_validate(rows("acceptance/lines")[0])
    receipt = arm.issue(flags[0])
    wrong = Evidence(
        receipt_id=receipt.id, outcome=line.model_copy(update={"line": flags[1].line}), supported_action=None
    )
    with pytest.raises(ValueError, match="scope"):
        arm.observe(receipt, receipt.recommended, wrong)


def test_holdouts_never_issue(package: tuple[Path, Manifest]) -> None:
    folder, m = package
    cases = [Appointment.model_validate(r) for r in read_rows(folder, m, "ledger/december/appointments")]
    counts = Counter(a.assignment for a in cases)
    assert counts == {"holdout": 124, "scored": 1116}
    arm = Arm(Scope(scenario="CDK-10", store=cases[0].store, kind="attendance", arm="pilot"))
    controls = {a.id for a in cases if a.assignment == "holdout"}
    ordered = [ident(42, "ledger/december", cases[0].store, "appointment", i) for i in range(1240)]
    stream(42, "ledger/december", cases[0].store, "assignment").shuffle(ordered)
    assert controls == set(ordered[:124])
    for a in cases:
        if a.id in controls:
            with pytest.raises(ValueError, match="Holdout"):
                arm.issue(a)
            with pytest.raises(ValueError, match="Holdout"):
                arm.evaluate_panel([a])
    with pytest.raises(ValidationError, match="Holdouts"):
        LedgerRow(
            cohort="ledger/december",
            assignment="holdout",
            appointment=ordered[0],
            date=cases[0].service_date,
            category="maintenance",
            receipt="leaked",
            action=None,
            verification="unscored",
            outcome="show",
            ro=None,
            attribution="none",
            gross_cents=0,
            fee_cents=0,
            net_cents=0,
        )
    assert arm.sequence == 0 and all(arm.snapshot(c).issued_recent == 0 for c in CATEGORIES)
    catalog = list(read_rows(folder, m, "ledger/catalog-outcomes"))
    assert sum(r["no_show"] for r in catalog if r["appointment"] in controls) == 24
    assert sum(r["no_show"] for r in catalog if r["appointment"] not in controls) == 160
    assert controls.isdisjoint(r["appointment"] for r in read_rows(folder, m, "ledger/aliases"))
