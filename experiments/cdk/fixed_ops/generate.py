"""Build deterministic, offline Fixed Operations inputs. All clocks are synthetic."""

from __future__ import annotations

import argparse
import gzip
import json
import math
import random
import subprocess
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from importlib.metadata import version
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
from typing import Any, Literal
from zoneinfo import ZoneInfo

from .contracts import (
    ACTIONS,
    CATEGORIES,
    FACTORS,
    SCORER_TARGET,
    VERSION,
    Appointment,
    Artifact,
    Category,
    ColdStartExample,
    Confirmation,
    Customer,
    DecisionCase,
    Manifest,
    Policy,
    Record,
    RepairOutcome,
    ROLine,
    Rooftop,
    Scope,
    ServiceFlag,
    Visit,
    axes,
    canonical,
    digest,
    read_manifest,
)
from .engine import Arm

DAY = timedelta(days=1)
ORIGIN = date(2026, 1, 1)
BUCKETS = ((0, 2), (3, 6), (7, 13), (14, 30))
PROFILES = (
    (
        "honda",
        "Honda Dallas",
        "Honda",
        "High-volume urban",
        "America/Chicago",
        90,
        0.12,
        (45, 20, 10, 10, 10, 5),
        (25, 40, 25, 10),
    ),
    (
        "bmw",
        "BMW Scottsdale",
        "BMW",
        "Premium suburban",
        "America/Phoenix",
        55,
        0.14,
        (35, 20, 5, 15, 15, 10),
        (10, 35, 35, 20),
    ),
    (
        "chevy",
        "Rural Chevy",
        "Chevrolet",
        "Low-volume domestic",
        "America/Chicago",
        30,
        0.31,
        (45, 25, 4, 6, 10, 10),
        (35, 35, 20, 10),
    ),
    (
        "ford",
        "Ford Midsize",
        "Ford",
        "Regional mixed",
        "America/Chicago",
        60,
        0.18,
        (35, 25, 8, 10, 12, 10),
        (20, 40, 30, 10),
    ),
    (
        "toyota",
        "New Toyota",
        "Toyota",
        "Acquisition target",
        "America/Chicago",
        45,
        0.20,
        (40, 20, 10, 12, 10, 8),
        (25, 35, 30, 10),
    ),
)


def profile(index: int, group: str = "prestige", slug: str = "", name: str = "") -> Rooftop:
    code, display, brand, desc, zone, weekly, rate, mix, leads = PROFILES[index]
    return Rooftop(
        store=f"{group}/{slug or code}",
        group=group,
        name=name or display,
        brand=brand,
        profile=desc,
        timezone=zone,
        weekly=weekly,
        no_show=rate,
        category_weights=mix,
        lead_weights=leads,
    )


def stream(seed: int, *namespace: str) -> random.Random:
    return random.Random(int(digest(canonical([seed, *namespace])), 16))


def ident(seed: int, *parts: str | int) -> str:
    return digest(canonical([seed, *parts]))[:24]


def local(day: date, hour: int, zone: ZoneInfo, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), zone).astimezone(timezone.utc)


def normalized(
    names: tuple[str, ...], raw: Iterable[float | None]
) -> tuple[tuple[float, ...], tuple[str, ...]]:
    values, missing = [], []
    for name, value in zip(names, raw, strict=True):
        if value is None:
            missing.append(name)
            values.append(0.5)
        else:
            if not math.isfinite(value):
                raise ValueError(f"Non-finite fixture value for {name}")
            values.append(round(max(0.0, min(1.0, value)), 6))
    return tuple(values), tuple(missing)


@dataclass
class Basis:
    cutoff: datetime
    slots: dict[tuple[int, int], float]
    mean_cents: float | None


def store_basis(visits: Iterable[Visit], cutoff: datetime, zone: ZoneInfo) -> Basis:
    slots: dict[tuple[int, int], list[bool]] = defaultdict(list)
    prices: list[int] = []
    for v in visits:
        if v.at >= cutoff:
            continue
        when = v.at.astimezone(zone)
        slots[when.weekday(), when.hour].append(not v.showed)
        if v.showed:
            prices.append(v.amount_cents)
    return Basis(
        cutoff, {k: mean(outcomes) for k, outcomes in slots.items()}, mean(prices) if prices else None
    )


def attendance_vector(
    customer: Customer,
    issued: datetime,
    scheduled: datetime,
    estimate: int,
    confirmations: Sequence[Confirmation],
    basis: Basis,
    zone: ZoneInfo,
    *,
    booked: datetime | None = None,
) -> tuple[tuple[float, ...], tuple[str, ...]]:
    if issued < basis.cutoff:
        raise ValueError("Store normalizer contains future history")
    past = [v for v in customer.visits if v.at <= issued]
    closed = [v.at for v in past if v.showed]
    statuses = [c for c in confirmations if c.at <= issued]
    last = max(statuses, key=lambda c: c.at) if statuses else None
    status = {"confirmed": 1.0, "pending": 0.5, "declined": 0.0}[last.status] if last else None
    slot = scheduled.astimezone(zone)
    return normalized(
        FACTORS["attendance"],
        (
            mean(v.showed for v in past) if past else None,
            status,
            (issued - max(closed)).days / 365 if closed else None,
            (slot.date() - (booked or issued).astimezone(zone).date()).days / 30,
            basis.slots.get((slot.weekday(), slot.hour)),
            estimate / (2 * basis.mean_cents) if basis.mean_cents else None,
        ),
    )


def acceptance_vector(
    customer: Customer, at: datetime, category: Category, matches: bool, estimate: int, urgency: float
) -> tuple[tuple[float, ...], tuple[str, ...]]:
    past = [v for v in customer.visits if v.at <= at and v.showed]
    lines = [v for v in past if v.category == category and v.approved is not None]
    approved = [v.amount_cents for v in lines if v.approved]
    declined = [v.at for v in lines if v.approved is False]
    return normalized(
        FACTORS["acceptance"],
        (
            len(approved) / len(lines) if lines else None,
            float(matches),
            estimate / (2 * median(approved)) if approved and median(approved) > 0 else None,
            (at - max(declined)).days / 365 if declined else None,
            urgency,
            sum(v.at >= at - 730 * DAY for v in past) / 12,
        ),
    )


@dataclass
class Cohort:
    name: str
    store: Rooftop
    customers: list[Customer]
    appointments: list[Appointment]
    outcomes: list[RepairOutcome]
    potentials: list[dict[str, Any]]


def make_cohort(
    seed: int,
    name: str,
    store: Rooftop,
    count: int,
    start: date,
    *,
    days: int | None = None,
    categories: Sequence[Category] = (),
    shock: bool = False,
    panel: bool = False,
    holdout: int = 0,
    discriminator: str = "",
    no_shows: int | None = None,
    heroes: bool = False,
) -> Cohort:
    """Freeze assignments and prehistory before drawing a single evaluation outcome."""

    def rng(purpose: str) -> random.Random:
        return stream(seed, name, store.store, purpose)

    zone = ZoneInfo(store.timezone)
    cutoff = local(start - 32 * DAY, 0, zone)
    ids = [ident(seed, name, store.store, "appointment", i) for i in range(count)]
    permutation = ids.copy()
    rng("assignment").shuffle(permutation)
    controls = set(permutation[:holdout])
    h, f, lag = rng("history"), rng("features"), rng("lag")
    customers: list[Customer] = []
    for i in range(count):
        visits = []
        first_visit = 0.65 if shock else {"BMW": 0.24, "Chevrolet": 0.30}.get(store.brand, 0.12)
        max_visits = 4 if store.brand == "Chevrolet" else 6
        n = h.randint(1, max_visits) if h.random() > first_visit else 0
        if heroes and i < 2:
            n = i + 3
        for j in range(n):
            at = local(
                cutoff.date() - timedelta(days=h.randint(180 if shock else 1, 540)),
                h.choice((7, 10, 13, 16)),
                zone,
                30,
            )
            showed = h.random() >= store.no_show
            category = h.choices(CATEGORIES, weights=store.category_weights)[0]
            price = h.randint(7000, 55000) * (2 if store.brand == "BMW" else 1)
            approved = h.random() < 0.65 if showed else None
            if heroes and i < 2:
                category, showed, approved = "maintenance", True, i == 0 or j == 0
            visits.append(
                Visit(
                    at=at,
                    category=category,
                    showed=showed,
                    amount_cents=price if showed else 0,
                    approved=approved,
                )
            )
        customers.append(
            Customer(
                id=ident(seed, name, store.store, "customer", i),
                store=store.store,
                visits=tuple(sorted(visits, key=lambda v: v.at)),
            )
        )
    basis = store_basis((v for customer in customers for v in customer.visits), cutoff, zone)
    span = days or math.ceil(7 * count / store.weekly)
    appointments = []
    for i, customer in enumerate(customers):
        day = start + (i * span // count) * DAY
        category = categories[i] if categories else f.choices(CATEGORIES, weights=store.category_weights)[0]
        lead = f.randint(*f.choices(BUCKETS, weights=store.lead_weights)[0])
        hour = f.choices((7, 10, 13, 16), weights=(4 if store.brand == "Honda" else 2, 2, 2, 1))[0]
        if shock:
            # All 40 are booked on campaign day seven. The later 22 are scored at review.
            offset = i % 5 if i < 18 else 5 + (i - 18) % 10
            day = start + offset * DAY
        scheduled = local(day, hour, zone, 30)
        booked = local(start if shock else day - lead * DAY, 6, zone)
        issued = local(day, 6, zone) if shock and i >= 18 else booked
        if heroes and i < 2:
            category = "maintenance"
        states: tuple[Literal["declined", "pending", "confirmed"], ...] = ("declined", "pending", "confirmed")
        status = f.choices(states, weights=(5, 30, 65))[0]
        confirmations = (Confirmation(at=booked, status=status),)
        cents = f.randint(8000, 62000) * (2 if store.brand == "BMW" else 1)
        if heroes and i < 2:
            cents = 8900  # The booked oil change is independent of the cabin-filter decision.
        factors, missing = attendance_vector(
            customer, issued, scheduled, cents, confirmations, basis, zone, booked=booked
        )
        appointments.append(
            Appointment(
                id=ids[i],
                cohort=name,
                store=store.store,
                customer=customer.id,
                category=category,
                booked_at=booked,
                issued_at=issued,
                scheduled_at=scheduled,
                no_show_cutoff=local(scheduled.astimezone(zone).date(), 23, zone, 59),
                service_date=day,
                original_slot=scheduled.isoformat(),
                estimate_cents=cents,
                factors=factors,
                missing=missing,
                confirmations=confirmations,
                assignment="holdout" if ids[i] in controls else "panel" if panel else "scored",
            )
        )

    # The base intercept is calibrated on the pre-period only; never fit it on evaluation labels.
    historic = [not v.showed for c in customers for v in c.visits]
    intercept = mean(historic) if historic else store.no_show
    labels = rng("outcomes")
    risks, draws = [], []
    for a in appointments:
        prior, confirmation, lapse, lead_time, slot, value = a.factors
        risk = intercept + 0.18 * (0.8 - prior) + 0.13 * (0.7 - confirmation) + 0.09 * (lead_time - 0.24)
        risk += 0.08 * (lapse - 0.5) + 0.16 * (slot - store.no_show) - 0.06 * (value - 0.5)
        if shock:
            days_since_campaign = (a.service_date - start).days
            disruption = max(0.15, 1 - days_since_campaign / 16)
            risk += disruption * (0.30 + 0.20 * (1 - confirmation) + 0.12 * slot)
        if discriminator == "appointment_lead_time":
            risk = 0.01 + 0.90 * lead_time
        elif discriminator == "confirmation_status":
            risk = 0.01 + 0.90 * (1 - confirmation)
        risks.append(max(0.005, min(0.995, risk)))
        draws.append(labels.random())
    # The diagnosis presentation requires exactly 49/350, concentrated in its specified risk axis.
    misses = (
        set(sorted(range(count), key=lambda i: draws[i] / risks[i])[:no_shows])
        if no_shows is not None
        else None
    )
    outcomes, potentials = [], []
    for i, a in enumerate(appointments):
        p = risks[i]
        showed = i not in misses if misses is not None else draws[i] >= p
        if heroes and i < 2:
            showed = True
        paired_draw = draws[i]
        if (paired_draw >= p) != showed:
            # Conditional catalog quotas and named rows still share a consistent paired draw.
            paired_draw = p + (1 - p) * paired_draw if showed else p * paired_draw
        at = (
            a.scheduled_at + timedelta(minutes=lag.randint(1, 25))
            if showed
            else local(a.service_date, 23, zone, 59)
        )
        outcomes.append(
            RepairOutcome(
                event_id=ident(seed, a.id, "attendance"),
                appointment=a.id,
                store=a.store,
                observed_at=at,
                outcome="show" if showed else "no_show",
                disposition="mature",
                ro=ident(seed, a.id, "ro") if showed else None,
                cents=a.estimate_cents if showed else 0,
            )
        )
        prior, confirmed, elapsed, lead_time, slot, value = a.factors
        # Shared latent draw pairs actions. Utilities include the cost of intervention.
        gain = (0.0, 0.18 * (1 - confirmed), 0.24 * lead_time, 0.20 * slot, 0.19 * elapsed * (1 - prior))
        if discriminator == "appointment_lead_time":
            gain = (0.0, 0.04 * (1 - confirmed), 0.85 * lead_time, 0.13 * slot, 0.07 * elapsed)
        elif discriminator == "confirmation_status":
            gain = (0.0, 0.85 * (1 - confirmed), 0.04 * lead_time, 0.07 * slot, 0.13 * elapsed)
        costs = (0.0, 0.035, 0.045, 0.04, 0.05)
        utility = [round(1 - max(0.0, p - g) - cost, 6) for g, cost in zip(gain, costs, strict=True)]
        potentials.append(
            {
                "case_id": a.id,
                "utility": utility,
                "show_under_action": [paired_draw >= max(0.0, p - g) for g in gain],
                "oracle_action": ACTIONS["attendance"][max(range(len(utility)), key=utility.__getitem__)],
            }
        )
    return Cohort(name, store, customers, appointments, outcomes, potentials)


class Package:
    def __init__(self, folder: Path):
        self.folder = folder
        self.files: dict[str, Artifact] = {}

    def rows(self, name: str, data: Iterable[Record | dict[str, Any]]) -> None:
        path = self.folder / (name + ".jsonl.gz")
        path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with path.open("wb") as raw, gzip.GzipFile(
            filename="", mode="wb", compresslevel=6, fileobj=raw, mtime=0
        ) as out:
            for row in data:
                obj = row.model_dump(mode="json") if isinstance(row, Record) else row
                out.write(canonical(obj))
                count += 1
        self.files[name] = Artifact(
            path=path.relative_to(self.folder).as_posix(), sha256=digest(path.read_bytes()), rows=count
        )

    def cohort(self, c: Cohort) -> None:
        appointments = sorted(c.appointments, key=lambda a: (a.issued_at, a.id))
        customers = sorted(c.customers, key=lambda customer: customer.id)
        outcomes = sorted(c.outcomes, key=lambda ro: (ro.observed_at, ro.event_id))
        evaluation = sorted(c.potentials, key=lambda row: row["case_id"])
        self.rows(c.name + "/appointments", appointments)
        self.rows(c.name + "/customers", customers)
        self.rows(c.name + "/outcomes", outcomes)
        self.rows(c.name + "/evaluation", evaluation)
        self.rows(
            c.name + "/summary",
            [
                {
                    "store": c.store.store,
                    "bookings": len(appointments),
                    "shows": sum(ro.outcome == "show" for ro in outcomes),
                    "target_no_show": c.store.no_show,
                    "support": {cat: sum(a.category == cat for a in appointments) for cat in CATEGORIES},
                }
            ],
        )


def read_rows(folder: Path, manifest: Manifest, name: str) -> Iterator[dict[str, Any]]:
    """Read a cohort by logical name after read_manifest verifies the package."""
    file = manifest.files[name]
    with gzip.open(folder / file.path, "rt", encoding="utf-8") as rows:
        for line in rows:
            yield json.loads(line)


def acquisition(seed: int, package: Package, fleet: list[Rooftop], bases: list[Cohort]) -> list[Rooftop]:
    sources = list(fleet[:4])
    for i in range(20):
        store = profile(i % 4, slug=f"donor-{i + 5:02}", name=f"Prestige {i + 5:02}")
        sources.append(store)
        package.cohort(make_cohort(seed, f"acquisition/donor-{i + 5:02}", store, 350, ORIGIN))
    target = fleet[4].model_copy(update={"approved_sources": tuple(s.store for s in sources)})
    group_shows = [308, 295, 242, 285] + [275] * 8 + [290] * 11 + [284]
    package.rows(
        "acquisition/donors",
        (
            {
                "store": s.store,
                "training": "base/" + s.store.split("/")[-1] if i < 4 else f"acquisition/donor-{i+1:02}",
                "catalog_window": "pre-acquisition",
                "catalog_shows": group_shows[i],
                "catalog_booked": 350,
                "evidence": "MODELED",
            }
            for i, s in enumerate(sources)
        ),
    )
    comparisons = []
    for cohort in bases[:3]:
        s = cohort.store
        zone = ZoneInfo(s.timezone)
        scheduled = local(date(2026, 6, 1), 7, zone, 30)
        booked = scheduled - 9 * DAY
        customer = Customer(id=ident(seed, s.store, "monday-first-visit"), store=s.store, visits=())
        history = store_basis((v for c in cohort.customers for v in c.visits), booked, zone)
        confirms = (Confirmation(at=booked, status="pending"),)
        values, missing = attendance_vector(customer, booked, scheduled, 27500, confirms, history, zone)
        case = Appointment(
            id=ident(seed, customer.id, "monday"),
            cohort="acquisition/comparison",
            store=s.store,
            customer=customer.id,
            category="maintenance",
            issued_at=booked,
            booked_at=booked,
            scheduled_at=scheduled,
            no_show_cutoff=local(scheduled.astimezone(zone).date(), 23, zone, 59),
            service_date=scheduled.astimezone(zone).date(),
            original_slot=scheduled.isoformat(),
            estimate_cents=27500,
            confirmations=confirms,
            factors=values,
            missing=missing,
            assignment="panel",
        )
        comparisons.append(
            {
                "case": case.model_dump(mode="json"),
                "customer": customer.model_dump(),
                "scheduled_work": ["oil change", "open recall"],
            }
        )
    package.rows("acquisition/comparisons", comparisons)
    package.rows(
        "acquisition/catalog-ramp",
        (
            {"week": week, "verified": verified, "open": opened, "accuracy": accuracy, "evidence": "MODELED"}
            for week, verified, opened, accuracy in [
                (1, 0, 0, None),
                (2, 18, 0, None),
                (4, 47, 1, 0.83),
                (8, 112, 3, 0.81),
                (12, 180, 4, 0.83),
            ]
        ),
    )
    feedback = make_cohort(seed, "acquisition/feedback", target, 350, date(2026, 7, 1))
    panel = make_cohort(seed, "acquisition/panel", target, 100, date(2027, 1, 1), panel=True)
    package.cohort(feedback)
    package.cohort(panel)
    return [*sources[4:], target]


def diagnosis(seed: int, package: Package) -> list[Rooftop]:
    stores = [
        profile(2, "pacific", "bayshore", "Bayshore Chevy"),
        profile(3, "pacific", "ridgeline", "Ridgeline Ford"),
    ]
    stores = [
        store.model_copy(update={"profile": desc, "no_show": 0.14, "weekly": volume})
        for store, desc, volume in zip(
            stores, ("Urban high-volume", "Suburban appointment-heavy"), (90, 80), strict=True
        )
    ]
    for store, axis in zip(stores, ("appointment_lead_time", "confirmation_status"), strict=True):
        name = "diagnosis/" + store.store.split("/")[-1]
        package.cohort(
            make_cohort(seed, name, store, 350, date(2026, 11, 1), days=30, discriminator=axis, no_shows=49)
        )
    package.rows(
        "diagnosis/trend",
        (
            {
                "store": store.store,
                "month": f"2026-{month:02}",
                "bookings": 350,
                "no_shows": 49,
                "reminder_policy": "standard",
                "group_pre_reminder_no_show": 0.24,
                "evidence": "MODELED",
            }
            for store in stores
            for month in range(3, 12)
        ),
    )
    package.rows(
        "diagnosis/comparisons",
        (
            {"store": f"pacific/comparison-{i}", "top_factor": axis, "evidence": "MODELED"}
            for i, axis in enumerate(("service_value", "time_slot_risk"), 1)
        ),
    )
    return stores


def recall(seed: int, package: Package, store: Rooftop) -> None:
    counts = (312, 189, 85, 45, 63, 92)
    categories = [c for c, n in zip(CATEGORIES, counts, strict=True) for _ in range(n)]
    stream(seed, "recall", "prehistory", "category").shuffle(categories)
    history = make_cohort(
        seed, "recall/prehistory", store, len(categories), date(2025, 7, 1), days=120, categories=categories
    )
    package.cohort(history)
    # Lifetime support and the recent numerator/denominator are distinct replay inputs.
    prelabels = []
    for cat, target in zip(CATEGORIES, (0.84, 0.79, 0.78, 0.76, 0.77, 0.79), strict=True):
        prior_cases = sorted(
            (a for a in history.appointments if a.category == cat), key=lambda a: (a.issued_at, a.id)
        )
        recent = prior_cases[-100:]
        correct = set(
            stream(seed, "recall", cat, "prehistory-labels").sample(
                [a.id for a in recent], round(len(recent) * target)
            )
        )
        for a in prior_cases:
            prelabels.append(
                {"case_id": a.id, "correct": a.id in correct if a in recent else True, "evidence": "MODELED"}
            )
    package.rows("recall/catalog-prehistory", prelabels)
    # The shock arm shares every control row, then adds this cohort. No duplicate control IDs.
    control = make_cohort(seed, "recall/control", store, 390, ORIGIN, days=30)
    extra = make_cohort(
        seed, "recall/injection", store, 40, ORIGIN + 6 * DAY, days=1, categories=["recall"] * 40, shock=True
    )
    package.cohort(control)
    package.cohort(extra)
    package.rows(
        "recall/design",
        [
            {
                "control": ["recall/control"],
                "shock": ["recall/control", "recall/injection"],
                "days": 30,
                "day_one": ORIGIN.isoformat(),
                "bookings_day_7": 40,
                "gate_evaluation_days": [6, 11, 15, 22, 29],
                "initial_verified": list(counts),
                "catalog_initial_accuracy": [0.84, 0.79, 0.78, 0.76, 0.77, 0.79],
                "catalog_new_finals_at_detection": 18,
                "catalog_reviewed_during_closure": 47,
            }
        ],
    )


def ledger(seed: int, package: Package) -> Rooftop:
    store = profile(3, "callahan", "central", "Callahan Central")
    month = make_cohort(seed, "ledger/december", store, 1240, date(2026, 12, 1), days=31, holdout=124)
    examples = (
        (3, "maintenance", "R-4217", "89231", 38700, "hold_backfill"),
        (3, "repair", "R-4218", "89234", 0, "extra_confirm"),
        (4, "maintenance", "R-4225", "89247", 9600, "offer_better_slot"),
        (4, "recall", "R-4226", None, 0, "flag_advisor"),
    )
    named: list[str] = []
    aliases = []
    for day, category, alias, ro, gross, action in examples:
        # Author the four catalog examples after randomization and before publishing.
        index = next(
            i
            for i, a in enumerate(month.appointments)
            if a.service_date.day == day and a.assignment == "scored" and a.id not in named
        )
        case = month.appointments[index]
        month.appointments[index] = case.model_copy(update={"category": category})
        named.append(case.id)
        aliases.append(
            {
                "appointment": case.id,
                "receipt_alias": alias,
                "ro_alias": ro,
                "gross_cents": gross,
                "executed_action": action,
                "evidence": "MODELED",
            }
        )
    package.cohort(month)
    package.cohort(make_cohort(seed, "ledger/january-week-3", store, 175, date(2027, 1, 15), days=7))
    controls = [a.id for a in month.appointments if a.assignment == "holdout"]
    remaining = [a.id for a in month.appointments if a.assignment == "scored" and a.id not in named]
    rng = stream(seed, "ledger", store.store, "catalog")
    misses = set(rng.sample(controls, 24) + [named[0], named[3]] + rng.sample(remaining, 158))
    package.rows(
        "ledger/catalog-outcomes",
        ({"appointment": a.id, "no_show": a.id in misses, "evidence": "MODELED"} for a in month.appointments),
    )
    package.rows("ledger/aliases", aliases)
    return store


def make_flag(
    seed: int,
    a: Appointment,
    customer: Customer,
    at: datetime,
    i: int,
    *,
    component: str,
    safety: bool = False,
    named: bool = False,
) -> ServiceFlag:
    rng = stream(seed, a.id, str(i), "flag")
    category: Category = "recall" if safety else "maintenance" if named else rng.choice(CATEGORIES)
    estimate = 15800 if named else rng.randint(5000, 45000)
    urgency = round(rng.uniform(0.3, 0.95), 6)
    factors, missing = acceptance_vector(
        customer, at, category, category == a.category and not named, estimate, urgency
    )
    fid = ident(seed, a.id, "flag", i)
    return ServiceFlag(
        id=fid,
        cohort=a.cohort,
        store=a.store,
        customer=a.customer,
        category=category,
        issued_at=at,
        assignment=a.assignment,
        factors=factors,
        missing=missing,
        appointment=a.id,
        line=ident(seed, fid, "line"),
        component=component,
        safety=safety,
        estimate_cents=estimate,
        urgency=urgency,
    )


def acceptance_policy(f: ServiceFlag) -> tuple[float, dict[str, Any]]:
    rate, match, estimate, since_decline, urgency, tenure = f.factors
    approval = min(0.98, max(0.02, 0.55 * rate + 0.23 * match + 0.22 * urgency - 0.18 * (estimate - 0.5)))
    # Context helps most when comparable prior choices are mixed and a decline is on record.
    utility = [
        round(v, 6)
        for v in (
            0.28 + 0.39 * match + 0.12 * urgency,
            0.30 + 0.38 * (1 - abs(2 * rate - 1)) + 0.14 * tenure + 0.12 * (1 - since_decline)
            if "days_since_last_decline" not in f.missing
            else 0.32,
            approval,
            1 - approval,
        )
    ]
    return approval, {
        "case_id": f.id,
        "utility": utility,
        "oracle_action": ACTIONS["acceptance"][max(range(4), key=utility.__getitem__)],
    }


def acceptance(seed: int, package: Package) -> tuple[Rooftop, ServiceFlag]:
    store = profile(0, "acceptance", "service", "Fixed Operations Service")
    month = make_cohort(seed, "acceptance/month", store, 350, date(2026, 12, 1), days=31, heroes=True)
    package.cohort(month)
    attended = [
        (a, customer, ro)
        for a, customer, ro in zip(month.appointments, month.customers, month.outcomes, strict=True)
        if ro.outcome == "show"
    ]
    flags, decisions, evaluated = [], [], []
    for i in range(340):
        a, customer, ro = attended[i if i < 2 else 2 + (i - 2) % (len(attended) - 2)]
        f = make_flag(
            seed,
            a,
            customer,
            ro.observed_at,
            i,
            component="cabin filter" if i < 2 else ("wiper blades", "alignment", "cabin filter")[i % 3],
            named=i < 2,
        )
        flags.append(f)
        approval, evaluation = acceptance_policy(f)
        accepted = (i == 0) if i < 2 else stream(seed, f.id, "outcome").random() < approval
        evaluated.append(evaluation)
        decisions.append(
            RepairOutcome(
                event_id=ident(seed, f.id, "outcome"),
                appointment=a.id,
                store=a.store,
                ro=ro.ro,
                flag=f.id,
                line=f.line,
                observed_at=f.issued_at + timedelta(hours=2),
                outcome="approved" if accepted else "declined",
                disposition="mature",
                cents=f.estimate_cents if accepted else 0,
            )
        )
    package.rows("acceptance/flags", flags)
    package.rows("acceptance/lines", decisions)
    named_lines: list[ROLine] = []
    for flag, observed in zip(flags[:2], decisions[:2], strict=True):
        assert observed.ro is not None
        named_lines.extend(
            (
                ROLine(
                    ro=observed.ro,
                    line=ident(seed, observed.ro, "booked-oil"),
                    appointment=flag.appointment,
                    component="oil change",
                    flag=None,
                    approved=True,
                    cents=8900,
                ),
                ROLine(
                    ro=observed.ro,
                    line=flag.line,
                    appointment=flag.appointment,
                    component=flag.component,
                    flag=flag.id,
                    approved=observed.outcome == "approved",
                    cents=observed.cents,
                ),
            )
        )
    package.rows("acceptance/named-ro-lines", named_lines)
    package.rows("acceptance/evaluation", evaluated)
    package.rows(
        "acceptance/catalog-shelf",
        (
            {
                "flag": f.id,
                "action": "stage_parts_now" if i == 0 or 2 <= i <= 250 else "hold_parts_until_confirmed",
                "used": i == 0 or 2 <= i <= 228,
                "evidence": "MODELED",
            }
            for i, f in enumerate(flags)
        ),
    )
    package.rows(
        "acceptance/aliases",
        (
            {
                "customer": f.customer,
                "flag": f.id,
                "ro": decisions[i].ro,
                "name": name,
                "vehicle": "2019 Civic",
                "miles": miles,
                "ro_alias": ro,
                "oil_cents": 8900,
                "ro_total_cents": total,
                "action": action,
            }
            for i, (name, miles, ro, total, action) in enumerate(
                (
                    ("Lisa Chen", 65000, "91204", 24700, "stage_parts_now"),
                    ("Dave Marsh", 64000, "91207", 8900, "hold_parts_until_confirmed"),
                )
            )
            for f in [flags[i]]
        ),
    )
    dave, previous, first = month.customers[1], month.appointments[1], decisions[1]
    follow_time = previous.scheduled_at + 121 * DAY
    zone = ZoneInfo(store.timezone)
    issued = follow_time - DAY
    confirmations = (Confirmation(at=issued, status="confirmed"),)
    follow = previous.model_copy(
        update={
            "id": ident(seed, previous.id, "followup"),
            "cohort": "acceptance/followup",
            "booked_at": issued,
            "issued_at": issued,
            "confirmations": confirmations,
            "scheduled_at": follow_time,
            "service_date": follow_time.astimezone(ZoneInfo(store.timezone)).date(),
            "original_slot": follow_time.isoformat(),
            "no_show_cutoff": local(follow_time.astimezone(zone).date(), 23, zone, 59),
        }
    )
    updated = dave.model_copy(
        update={
            "visits": (
                *dave.visits,
                Visit(
                    at=first.observed_at,
                    category="maintenance",
                    showed=True,
                    approved=False,
                    amount_cents=8900,
                ),
            )
        }
    )
    basis = store_basis((v for c in month.customers for v in c.visits), issued, zone)
    values, missing = attendance_vector(
        updated, issued, follow_time, follow.estimate_cents, confirmations, basis, zone
    )
    follow = follow.model_copy(update={"factors": values, "missing": missing})
    package.rows("acceptance/followup-customer", [updated])
    package.rows("acceptance/followup-appointment", [follow])
    package.rows(
        "acceptance/followup-flag",
        [make_flag(seed, follow, updated, follow_time, 0, component="wiper blades", named=True)],
    )
    package.rows(
        "acceptance/safety",
        [make_flag(seed, previous, dave, flags[1].issued_at, 99, component="steering recall", safety=True)],
    )
    panel = make_cohort(seed, "acceptance/panel", store, 60, date(2027, 5, 1), days=21, panel=True)
    package.cohort(panel)
    panel_flags = [
        make_flag(seed, a, c, ro.observed_at, i, component="alignment")
        for i, (a, c, ro) in enumerate(zip(panel.appointments, panel.customers, panel.outcomes, strict=True))
        if ro.outcome == "show"
    ]
    package.rows("acceptance/panel-flags", panel_flags)
    package.rows("acceptance/panel-evaluation", [acceptance_policy(f)[1] for f in panel_flags])
    return store, flags[0]


def generate(seed: int, output: Path) -> Path:
    """Publish one complete versioned input directory; an identical rerun is idempotent."""
    dest = output / f"seed-{seed}" / "inputs"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="fixed-ops-", dir=dest.parent) as tmp:
        package = Package(Path(tmp))
        # Git for Windows otherwise changes the manifest bytes on a clean checkout.
        (package.folder / ".gitattributes").write_bytes(
            b".gitattributes text eol=lf\nmanifest.json text eol=lf\n*.gz binary\n"
        )
        fleet = [profile(i) for i in range(5)]
        bases: list[Cohort] = []
        cold_case = None
        for store in fleet:
            c = make_cohort(seed, "base/" + store.store.split("/")[-1], store, 350, ORIGIN)
            package.cohort(c)
            bases.append(c)
            if cold_case is None:
                cold_case = c.appointments[0]
        assert cold_case is not None
        extra = acquisition(seed, package, fleet, bases)
        fleet[-1] = extra.pop()
        pacific = diagnosis(seed, package)
        recall(seed, package, fleet[0])
        callahan = ledger(seed, package)
        service, cold_flag = acceptance(seed, package)
        package.rows("rooftops", [*fleet, *extra, *pacific, callahan, service])
        attendance = Arm(Scope(scenario="CDK-06", store=cold_case.store, kind="attendance", arm="cold"))
        acceptance_arm = Arm(Scope(scenario="CDK-11", store=cold_flag.store, kind="acceptance", arm="cold"))
        cold_examples: tuple[tuple[Arm, DecisionCase], ...] = (
            (attendance, cold_case),
            (acceptance_arm, cold_flag),
        )
        package.rows(
            "cold-start",
            [
                ColdStartExample(schema_version=VERSION, prior_hash=arm.prior_hash, receipt=arm.issue(case))
                for arm, case in cold_examples
            ],
        )
        sources = {
            name: digest(Path(__file__).with_name(name).read_text(encoding="utf-8").encode("utf-8"))
            for name in ("contracts.py", "engine.py", "generate.py")
        }
        manifest = Manifest(
            schema_version=VERSION,
            seed=seed,
            axes=axes(),
            policy=Policy(),
            axes_hash=digest(canonical(axes())),
            policy_hash=digest(canonical(Policy().model_dump())),
            sources=sources,
            scorer_target=SCORER_TARGET,
            files=package.files,
            rules={
                "seed_derivation": "Random(int(sha256(canonical_json([seed, cohort, store, purpose])),16))",
                "appointment_streams": ["history", "features", "assignment", "outcomes", "lag"],
                "normalization": "Clip to [0,1], round to 6 decimals, encode unknown as 0.5 with a missing flag",
                "attendance_normalizers": [
                    "prior mature show fraction",
                    "declined=0,pending=0.5,confirmed=1",
                    "days since closed RO / 365",
                    "store-local lead days / 30",
                    "pre-period slot miss fraction",
                    "estimate / (2 * pre-period mean closed RO cents)",
                ],
                "acceptance_normalizers": [
                    "prior comparable line approval fraction",
                    "related work indicator",
                    "estimate / (2 * median comparable approved price)",
                    "days since comparable decline / 365",
                    "synthetic failure confidence",
                    "attended visits in prior 730 days / 12",
                ],
                "assignment": "Shuffle all eligible appointment IDs in generation order; take first N for holdout",
                "lead_day_buckets": [list(bucket) for bucket in BUCKETS],
                "store_normalizers": "Pre-period visits before local midnight 32 days before cohort start",
                "money": "integer USD cents",
                "catalog_targets": "MODELED",
                "clock": "UTC; calendars are store-local",
                "base_rows_per_store": 350,
                "acceptance_flags": 340,
                "ledger_holdout": 124,
                "gate_batches": "explicit evaluate_gate at scheduled boundaries; CLOSED means advisor review",
                "panel": "Read-only; evaluation files are isolated synthetic oracle data",
                "priors": "category/action/factor C order; cold values 0.5; no imported gate support",
            },
        )
        root = Path(tmp) / "manifest.json"
        root.write_bytes(canonical(manifest.model_dump(mode="json")))
        read_manifest(root)
        if not dest.exists():
            try:
                Path(tmp).rename(dest)
            except OSError:
                if not dest.is_dir():
                    raise
        read_manifest(dest / "manifest.json", digest(canonical(manifest.model_dump(mode="json"))))
    return dest / "manifest.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = generate(args.seed, args.output)
    print(f"{manifest}  sha256={digest(manifest.read_bytes())}")
    # Provenance outside the immutable inputs: unrelated commits cannot change their hashes.
    try:
        head = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).parent, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        head = "unavailable"
    scorer_version = version("graph-attention-engine")
    print(f"checkout={head} seed={args.seed} scorer_version={scorer_version} generator=experiments.cdk.fixed_ops.generate")


if __name__ == "__main__":
    main()
