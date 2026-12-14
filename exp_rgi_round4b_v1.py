"""Offline Round 4B. Run in jm-service. No hosted requests or product mutations."""

from __future__ import annotations
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
import base64
import zlib
import hashlib
import json
from pathlib import Path
from time import perf_counter
from typing import Any, Protocol, cast
from importlib import import_module
from importlib.metadata import version as package_version
import sys
from uuid import UUID

import numpy as np
from threadpoolctl import threadpool_limits  # type: ignore[import]

import exp_rgi_fixes_and_exps_v1 as r1
import exp_rgi_round2_v1 as r2
import exp_rgi_round3_v1 as r3


Row = dict[str, Any]


# These research references are immutable, untyped standalone scripts. Describe
# their callable interface here; importing them also executes their archive checks.
class AuditReference(Protocol):
    report: Row
    actions: list[str]

    def cases(self, seed: int, n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]: ...
    def start(
        self, x: np.ndarray, c: np.ndarray, y: np.ndarray, rows: range
    ) -> Any: ...
    def predict(
        self, centers: np.ndarray, x: np.ndarray, c: np.ndarray
    ) -> np.ndarray: ...
    def issue(
        self, model: Any, x: np.ndarray, c: np.ndarray, block: Any
    ) -> list[tuple[int, Any]]: ...
    def learn(
        self,
        model: Any,
        x: np.ndarray,
        c: np.ndarray,
        y: np.ndarray,
        issued: list[tuple[int, Any]],
    ) -> None: ...
    def delayed(self, kind: str, seed: int, verify: bool) -> np.ndarray: ...


class BatchCalibration(Protocol):
    def glvq_train(
        self,
        X_train: np.ndarray,
        y_train: np.ndarray,
        penalties: dict[str, float],
        *,
        seed: int,
    ) -> dict[str, np.ndarray]: ...


audit = cast(AuditReference, import_module("audit_v4"))
batch_fit = cast(BatchCalibration, import_module("nhamcs_penalty_sweep_v1"))
ROOT = Path(__file__).resolve().parent
REGIMES = (
    "stationary",
    "abrupt_return",
    "rule_return",
    "gradual_return",
    "permanent",
    "repeated",
)
N = 1400
MODES = (
    "active",
    "frozen",
    "simple",
    "protected3",
    "protected6",
    "protected_unlimited",
    "diagnostic",
)
PLAN: Row = dict(
    primary="protected6 vs active; mean across five shifted regimes per independent seed",
    seeds=[121000, 121029],
    snapshot_cadence=200,
    batch=20,
    standard_feedback="all, two batches, ordered",
    sensitivity="24 delay × review × arrival combinations crossed with each of six fresh seeds and all six regimes; matched samples across conditions. Sensitivity intervals have only six independent seed clusters.",
    history=200,
    features="Round 4A six sigmoid sensors, four categories and actions",
    law=17013,
    windows="two disjoint most recent 60 mature issued cases within the last 240 issued, strict lead in both, every true action present and candidate recall >=50% in each",
    boundaries="Onset uniform 221–393, duration uniform 237–439 decisions, sampled separately. Repeated shift adds a random gap and second duration.",
    loss="1 per ordinary error, 5 per missed escalation; benefits per 1,000 cases",
    intervals="2,000 paired whole-stream resamples, same seed cluster across regimes. NHAMCS groups repeated test appearances by case ID.",
    protections="lower 95% bound weighted benefit >0 and return accuracy >0, every action >=50%, relative action >=-5pp and macro >=-2pp. Stationary lower macro >=-2pp and weighted benefit >=-10 units/1000.",
    recovery="after first 20-case window below 90% of own pre-change accuracy, three consecutive nonoverlapping 20-case windows above floor",
    false_switches="on stationary streams count every change of selected version; on shifted streams report stationary metric as inapplicable",
    exposure="stale after 10 issue ticks since most recent verified issuance; cap per category across versions; compare >=95% of correct control completions plus smaller authorized deterioration exposure",
    nhamcs="five simulated chronological splits; 100 earlier calibration reviews, nested history sizes, 100 incoming cases, 200 test cases and 100 separate guarded rollback labels",
    review="prespecified 5% uncertainty vs equal-cost random; eligibility vs frozen and full review uses absolute and relative action floors and macro margin",
)
ACTIVE = -1


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def losses(y: np.ndarray, p: np.ndarray, costly: int = 2) -> np.ndarray:
    return (p != y) * (1 + 4 * (y == costly))


def ci(values: Any) -> list[float]:
    v = np.asarray(values, float)
    w = r2.bootstrap_weights(len(v))
    return [float(v.mean()), *np.percentile(w @ v / len(v), [2.5, 97.5]).tolist()]


@dataclass(frozen=True)
class Snapshot:
    birth: int
    geometry: bytes
    shape: tuple[int, ...]

    @classmethod
    def save(cls, birth: int, mu: np.ndarray) -> Snapshot:
        return cls(birth, mu.astype("<f8", copy=False).tobytes(), mu.shape)

    def predict(self, x: np.ndarray, c: np.ndarray) -> np.ndarray:
        return audit.predict(
            np.frombuffer(self.geometry, dtype="<f8").reshape(self.shape), x, c
        )


def choose(
    y: np.ndarray,
    active: np.ndarray,
    candidates: dict[int, np.ndarray],
    protected: bool,
) -> tuple[int, str]:
    width = 120 if protected else 60
    if len(y) < width:
        return ACTIVE, "sparse"
    if not candidates:
        return ACTIVE, "no_eligible_snapshot"
    if not protected:
        wins = {k: int(np.sum(p == y)) for k, p in candidates.items()}
        best = max(wins, key=lambda k: wins[k])
        return (
            (best, "accuracy_lead")
            if wins[best] > int(np.sum(active == y))
            else (ACTIVE, "active_wins_tie_or_leads")
        )
    windows = (slice(0, 60), slice(60, 120))
    if any(len(np.unique(y[s])) != 4 for s in windows):
        return ACTIVE, "absent_class"
    leads = {}
    for k, p in candidates.items():
        if any(np.mean(p[s][y[s] == a] == a) < 0.5 for a in range(4) for s in windows):
            continue
        diff = losses(y, active) - losses(y, p)
        if all(diff[s].sum() > 0 for s in windows):
            leads[k] = int(diff.sum())
    if not leads:
        return ACTIVE, "floor_or_two_window_lead_failed"
    return max(leads, key=lambda k: leads[k]), "two_window_lead"


def evict(bank: list[int], cost: dict[int, int], capacity: int) -> int | None:
    if len(bank) <= capacity:
        return None
    best = min(cost, key=lambda k: cost[k]) if cost else None
    victim = next(k for k in bank if k != best)
    bank.remove(victim)
    return victim


def admit(ids: list[int], truths: np.ndarray, seen: np.ndarray) -> list[int]:
    """Only the simulator's maturity callback sees truths. Replayed receipts are idempotent."""
    accepted = []
    for i in ids:
        if seen[i] < 0:
            seen[i] = truths[i]
            accepted.append(i)
    return accepted


def geometry_stream(
    seed: int, kind: str, aligned: bool
) -> tuple[Any, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    x, c, y = audit.cases(seed, 1800)
    model = audit.start(x, c, y, range(200))
    x, c, y = x[400:].copy(), c[400:], y[400:].copy()
    rng = np.random.default_rng(seed + 46119)
    on, duration = (
        (400, 600)
        if aligned
        else (int(rng.integers(221, 394)), int(rng.integers(237, 440)))
    )
    stages = np.zeros(N, int)
    if kind != "stationary":
        stages[on : N if kind == "permanent" else on + duration] = 1
    if kind == "repeated":
        again = on + duration + int(rng.integers(121, 221))
        stages[again : again + int(rng.integers(160, 260))] = 1
    ix = np.flatnonzero(stages)
    if kind == "rule_return":
        y[ix] = (y[ix] + 1) % 4
    elif kind == "gradual_return":
        fraction = np.minimum.reduce(
            [np.ones(len(ix)), (ix - on + 1) / 100, (on + duration - ix) / 100]
        )
        x[ix, :2] += fraction[:, None] * (1 - 2 * x[ix, :2])
    else:
        x[ix, :2] = 1 - x[ix, :2]
    return model, x, c, y, stages


def measure_stream(
    y: np.ndarray, p: np.ndarray, phases: np.ndarray, versions: list[int]
) -> Row:
    changes = np.flatnonzero(np.diff(phases)) + 1
    start = int(changes[0]) if len(changes) else len(y)
    segments: Row = {}

    def measure(mask: np.ndarray) -> Row:
        truth, pred = y[mask], p[mask]
        recalls = [
            float(np.mean(pred[truth == a] == a) * 100) if np.any(truth == a) else None
            for a in range(4)
        ]
        return dict(
            n=len(truth),
            loss=int(losses(truth, pred).sum()),
            correct=int(sum(pred == truth)),
            recalls=recalls,
            worst_recall=min((r for r in recalls if r is not None), default=None),
        )

    for label, mask in (
        ("whole", np.ones(len(y), bool)),
        ("change", phases == 1),
        ("return", (phases == 0) & (np.arange(len(y)) >= start)),
    ):
        segments[label] = measure(mask)
    floor = 0.9 * np.mean(y[:start] == p[:start])
    transitions = []
    for lo, hi in zip(changes, [*changes[1:], len(y)]):
        elapsed = None
        fallen = False
        first_bad = None
        streak = 0
        for j in range(lo, hi - 19, 20):
            good = np.mean(p[j : j + 20] == y[j : j + 20]) >= floor
            if not good and not fallen:
                first_bad = int(j + 20 - lo)
                fallen = True
            streak = streak + 1 if fallen and good else 0
            if streak == 3:
                elapsed = int(j + 20 - lo)
                break
        transitions.append(
            dict(
                at=int(lo),
                phase=int(phases[lo]),
                first100=measure(np.arange(lo, min(lo + 100, hi))),
                fell_below=fallen,
                first_below_elapsed=first_bad,
                recovery_floor=float(floor),
                cases_from_first_below=(
                    elapsed - first_bad
                    if elapsed is not None and first_bad is not None
                    else None
                ),
                recovered_at_elapsed=elapsed,
                never_recovered=fallen and elapsed is None,
            )
        )
    switches = int(np.count_nonzero(np.diff(versions)))
    return dict(
        segments=segments,
        transitions=transitions,
        switches=switches,
        false_switches_per_1000=1000 * switches / len(y) if not len(changes) else None,
    )


def stream(
    seed: int,
    kind: str,
    delay: int = 2,
    review: str = "all",
    shuffled: bool = False,
    aligned: bool = False,
) -> Row:
    model, x, c, y, phases = geometry_stream(seed, kind, aligned)
    initial = Snapshot.save(0, model.mu)
    rng = np.random.default_rng(seed + 9947)
    known = np.full(N, -1, int)
    due: dict[int, list[int]] = defaultdict(list)
    issued: dict[int, Any] = {}
    maturity = np.full(N, -1, int)
    predictions = {k: np.full(N, -1, np.int8) for k in MODES}
    banks: dict[str, list[int]] = {
        k: [] for k in MODES if k.startswith("protected") or k == "simple"
    }
    snapshots: dict[int, Snapshot] = {}
    traces: dict[int, np.ndarray] = {}
    # The unlimited shadow archive is for audit only. Each bounded arm owns its own
    # geometry references and issue-time prediction ring, discarded on eviction.
    rings: dict[str, dict[int, np.ndarray]] = {k: {} for k in banks}
    resident: dict[str, dict[int, Snapshot]] = {k: {} for k in banks}
    decisions: dict[str, list[list]] = {k: [] for k in banks}
    clone = None

    def release(ids: list[int]) -> None:
        nonlocal clone
        for i in admit(ids, y, known):
            if clone is None and phases[i]:
                clone = Snapshot.save(i, model.mu)
            audit.learn(model, x, c, known, [(i, issued.pop(i))])

    for lo in range(0, N, 20):
        ix = np.arange(lo, lo + 20)
        arrivals = due.pop(lo, [])
        if shuffled:
            rng.shuffle(arrivals)
        release(arrivals)
        block = audit.issue(model, x, c, ix)
        active = np.array([s.action_index for _, s in block])
        predictions["active"][ix] = active
        predictions["frozen"][ix] = initial.predict(x[ix], c[ix])
        predictions["diagnostic"][ix] = (
            active if clone is None else clone.predict(x[ix], c[ix])
        )
        if lo % 200 == 0:
            snapshots[lo] = Snapshot.save(lo, model.mu)
            traces[lo] = np.full(N, -1, np.int8)
        for k, snap in snapshots.items():
            traces[k][ix] = snap.predict(x[ix], c[ix])
        mature = np.flatnonzero(known[:lo] >= 0)
        for name, bank in banks.items():
            protected = name != "simple"
            window = mature[mature >= lo - 240][-120:] if protected else mature[-60:]
            width = 240 if protected else N
            candidates = {
                k: rings[name][k][window % width]
                for k in bank
                if len(window) and k <= window[0]
            }
            choice, reason = choose(
                known[window], predictions["active"][window], candidates, protected
            )

            victim = None
            if lo % 200 == 0:
                bank.append(lo)
                resident[name][lo] = snapshots[lo]
                rings[name][lo] = np.full(width, -1, np.int8)
                if name in ("protected3", "protected6"):
                    costs = (
                        {
                            k: int(losses(known[window], p).sum())
                            for k, p in candidates.items()
                        }
                        if len(window) == 120
                        else {}
                    )
                    victim = evict(bank, costs, int(name[-1]))
            # Score selected version before an eviction can remove it from history.
            selected = (
                active
                if choice == ACTIVE
                else resident[name][choice].predict(x[ix], c[ix])
            )
            predictions[name][ix] = selected
            if victim is not None:
                del rings[name][victim], resident[name][victim]
            for k in bank:
                rings[name][k][ix % width] = resident[name][k].predict(x[ix], c[ix])
            decisions[name].append(
                [
                    choice,
                    reason,
                    len(window),
                    victim,
                    len(bank),
                    sum(len(snapshots[k].geometry) for k in bank),
                    sum(v.nbytes for v in rings[name].values()),
                ]
            )
        if review == "uncertain":
            picked = ix[
                np.argsort([s.confidence for _, s in block], kind="stable")[:10]
            ]
        elif review == "all":
            picked = ix
        else:
            picked = np.sort(
                rng.choice(ix, size=round(len(ix) * float(review)), replace=False)
            )
        for i in picked:
            i = int(i)
            t = lo + 20 * (delay + (int(rng.integers(0, 4)) if shuffled else 0))
            issued[i] = block[i - lo][1]
            maturity[i] = t
            due[t].append(i)
        # Zero delay means after the complete batch has issued.
        release(due.pop(lo, []))
    versions = {
        k: [d[0] for d in decisions[k]] if k in banks else [ACTIVE] for k in MODES
    }
    metadata = {
        str(k): dict(
            shape=s.shape, sha256=digest(s.geometry), geometry_hex=s.geometry.hex()
        )
        for k, s in snapshots.items()
    }
    return dict(
        seed=seed,
        kind=kind,
        delay=delay,
        review=review,
        shuffled=shuffled,
        labels=y.tolist(),
        phase_transitions=(np.flatnonzero(np.diff(phases)) + 1).tolist(),
        maturity=maturity.tolist(),
        predictions={k: v.tolist() for k, v in predictions.items()},
        selections=decisions,
        snapshots=metadata,
        shadow_predictions={str(k): v[k:].tolist() for k, v in traces.items()},
        metrics={
            k: measure_stream(y, p, phases, versions[k]) for k, p in predictions.items()
        },
    )


def reproduce_selector() -> Row:
    result: Row = {}
    for name, kind in (("feature", "abrupt_return"), ("rule", "rule_return")):
        runs = []
        for seed in range(94000, 94030):
            trial = stream(seed, kind, aligned=True)
            ref = audit.delayed(name, seed, False)
            assert np.array_equal(
                ref,
                [
                    trial["labels"],
                    *(
                        trial["predictions"][k]
                        for k in ("active", "diagnostic", "simple")
                    ),
                ],
            )
            runs.append(trial)
        deltas = {}
        for part in ("change", "return"):
            diff = []
            for r in runs:
                a, b = [r["metrics"][k]["segments"][part] for k in ("simple", "active")]
                diff.append(100 * (a["correct"] - b["correct"]) / a["n"])
            deltas[part] = ci(diff)
        expected = (-0.74, 3.90) if name == "feature" else (-0.62, 14.69)
        assert tuple(round(deltas[p][0], 2) for p in ("change", "return")) == expected
        result[name] = dict(
            phase_delta_pp=deltas, streams=30, exact_predictions_per_arm=42000
        )
    return result


def stream_comparison(runs: list[Row], candidate: str, segment: str) -> Row:
    """A paired seed contributes once even when it appears across multiple regimes."""
    groups: dict[int, list[np.ndarray]] = defaultdict(list)
    for r in runs:
        a, b = [r["metrics"][k]["segments"][segment] for k in (candidate, "active")]
        if not a["n"]:
            continue
        ar, br = np.asarray(a["recalls"], float), np.asarray(b["recalls"], float)
        groups[r["seed"]].append(
            np.r_[
                1000 * (b["loss"] - a["loss"]) / a["n"],
                100 * (a["correct"] - b["correct"]) / a["n"],
                (ar - br).mean(),
                ar,
                ar - br,
            ]
        )
    if not groups:
        return {}
    values = np.stack([np.mean(v, axis=0) for v in groups.values()])
    return dict(
        n_stream_clusters=len(groups),
        benefit=ci(values[:, 0]),
        accuracy_pp=ci(values[:, 1]),
        macro_pp=ci(values[:, 2]),
        recall=[ci(v) for v in values[:, 3:7].T],
        delta_recall=[ci(v) for v in values[:, 7:].T],
    )


def package_trace(run: Row) -> Row:
    """Keep aggregate metrics readable and losslessly encode the issue-level replay."""
    keys = (
        "maturity",
        "labels",
        "predictions",
        "selections",
        "snapshots",
        "shadow_predictions",
    )
    detailed = {key: run.pop(key) for key in keys}
    raw = json.dumps(detailed, separators=(",", ":"), allow_nan=False).encode()
    run["trace_sha256"] = digest(raw)
    run["trace_zlib_base64"] = base64.b64encode(zlib.compress(raw, 3)).decode("ascii")
    return run


def unpack_trace(run: Row) -> Row:
    raw = zlib.decompress(base64.b64decode(run["trace_zlib_base64"], validate=True))
    if digest(raw) != run["trace_sha256"]:
        raise ValueError("Trace checksum mismatch")
    return json.loads(raw)


def judgment() -> Row:
    primary = []
    stress = []
    for kind in REGIMES:
        for seed in range(121000, 121030):
            primary.append(package_trace(stream(seed, kind)))
        for seed in range(122000, 122006):
            for i in range(24):
                stress.append(
                    package_trace(
                        stream(
                            seed,
                            kind,
                            delay=(0, 2, 5)[i // 8],
                            review=("all", "0.5", "0.75", "uncertain")[(i // 2) % 4],
                            shuffled=bool(i % 2),
                        )
                    )
                )
    comparisons = {}
    for k in MODES:
        changed = [r for r in primary if r["kind"] != "stationary"]
        stable = [r for r in primary if r["kind"] == "stationary"]
        whole = stream_comparison(changed, k, "whole")
        ret = stream_comparison(changed, k, "return")
        stat = stream_comparison(stable, k, "whole")
        passed = bool(
            whole["benefit"][1] > 0
            and ret["accuracy_pp"][1] > 0
            and whole["macro_pp"][1] >= -2
            and min(v[1] for v in whole["recall"]) >= 50
            and min(v[1] for v in whole["delta_recall"]) >= -5
            and stat["macro_pp"][1] >= -2
            and stat["benefit"][1] >= -10
        )
        comparisons[k] = dict(
            whole=whole,
            change=stream_comparison(changed, k, "change"),
            return_phase=ret,
            stationary=stat,
            passes=passed,
            false_switches_per_1000=ci(
                [r["metrics"][k]["false_switches_per_1000"] for r in stable]
            ),
            never_recovered=sum(
                t["never_recovered"]
                for r in changed
                for t in r["metrics"][k]["transitions"]
            ),
            runs_never_recovered=sum(
                any(t["never_recovered"] for t in r["metrics"][k]["transitions"])
                for r in changed
            ),
        )
    stress_summary = {}
    for condition in ("kind", "delay", "review", "shuffled"):
        for v in sorted({r[condition] for r in stress}):
            stress_summary[f"{condition}/{v}"] = stream_comparison(
                [r for r in stress if r[condition] == v], "protected6", "whole"
            )
    return dict(
        primary=primary,
        sensitivity=stress,
        comparisons=comparisons,
        sensitivity_paired=stress_summary,
        trace_format="Call unpack_trace(run) for all case-level arrays. Implicit case ID is stream seed and zero-based issue index. Per-arm issued version is selections[arm][index//20][0]. Maturity -1 means never reviewed; times beyond stream end were unavailable during scoring.",
        log_columns=[
            "version (-1=active)",
            "reason",
            "mature_window_size",
            "evicted_version",
            "resident_snapshots",
            "resident_geometry_bytes",
            "resident_prediction_ring_bytes",
        ],
        snapshot_schema="float64 little-endian; categories 0..3 × audit.actions × six audit sigmoid features. IDs are stream seed, regime, feedback condition, birth index. All predictions are archived for offline evaluation; each bounded policy owns separate 240-case prediction rings and resident geometry references. Bytes measure the resident arrays and frozen tensors, excluding Python bookkeeping and offline audit storage.",
    )


@dataclass
class Exposure:
    cap: int | None
    stale: int | None
    issued: list[Any] = field(default_factory=list)
    finals: dict[UUID, str] = field(default_factory=dict)
    pending: dict[int, tuple[str, int]] = field(default_factory=dict)
    epoch_index: int = 0
    receipt_ids: set[int] = field(default_factory=set)
    epoch_start: int = 0
    version: int = 0

    def resolve(self, i: int, correct: bool) -> None:
        if i not in self.receipt_ids:
            raise ValueError("Unknown issued receipt")
        key = UUID(int=i + 1)
        verdict = "CONFIRM" if correct else "OVERRIDE"
        if key in self.finals and self.finals[key] != verdict:
            raise ValueError("Conflicting final receipt")
        self.finals[key] = verdict
        self.pending.pop(i, None)

    def issue(self, t: int, category: str, version: int, admin: bool) -> Row:
        if self.issued and self.issued[-1].receipt_id.int >= t + 1:
            raise ValueError("Issue time must increase")
        if version != self.version:
            self.epoch_index = len(self.issued)
            self.version = version
            self.epoch_start = t
        window = [d for d in self.issued[self.epoch_index :] if d.category == category][
            -100:
        ]
        gate = r2.category_gate(category, window, self.finals)
        base = r2.autonomy(
            gate, round((gate.q or 0) * gate.verified), admin_act_enabled=admin
        )
        verified = [d.receipt_id.int - 1 for d in window if d.receipt_id in self.finals]
        outstanding = [i for i, (cat, _) in self.pending.items() if cat == category]
        reason = (
            "native_authorized"
            if base == "ACT"
            else (
                "admin_off" if not admin else "insufficient_version_evidence_or_quality"
            )
        )
        permission = base
        if (
            base == "ACT"
            and self.stale is not None
            and (not verified or t - max(verified) > self.stale)
        ):
            reason = "stale_evidence"
            permission = "PROPOSE"
        if (
            permission == "ACT"
            and self.cap is not None
            and len(outstanding) >= self.cap
        ):
            reason = "exposure_cap"
            permission = "PROPOSE"
        if permission == "ACT":
            self.pending[t] = (category, version)
        self.receipt_ids.add(t)
        self.issued.append(
            r2.Issuance(
                UUID(int=t + 1),
                category,
                datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=t),
            )
        )
        return dict(
            issue=t,
            category=category,
            version=version,
            epoch=self.epoch_start,
            gate=gate.status,
            verified=gate.verified,
            quality=gate.q,
            evidence_window=[d.receipt_id.int - 1 for d in window],
            oldest_pending=min(outstanding, default=None),
            pending_before=len(outstanding),
            pending_after=len(outstanding) + int(permission == "ACT"),
            oldest_unresolved=next(
                (
                    d.receipt_id.int - 1
                    for d in self.issued
                    if d.category == category
                    and d.receipt_id not in self.finals
                    and d.receipt_id.int - 1 < t
                ),
                None,
            ),
            latest_verified_issue=max(verified, default=None),
            native_permission=base,
            permission=permission,
            reason=reason,
            admin=admin,
        )


def exposure_trial(cap: int | None, stress: bool, stale: int | None) -> Row:
    state = Exposure(cap, stale)
    rows = []
    arrivals: dict[int, list[tuple[int, bool]]] = defaultdict(list)
    for t in range(660 if stress else 380):
        for i, correct in arrivals.pop(t, []):
            state.resolve(i, correct)
        version = int(240 <= t < 440) if stress else 0
        ok = t < 140 or t >= 200 or t % 2 == 0
        due = t + (20 if 120 <= t < 200 else 1)
        if stress and 335 <= t < 385:
            due = 410 + (t % 7)
        row = state.issue(t, "one", version, not 110 <= t < 120)
        row.update(correct=ok, due=due, action=t % 4)
        rows.append(row)
        arrivals[due].append((t, ok))
    acts = [r for r in rows if r["permission"] == "ACT"]
    shock = [r for r in acts if 140 <= r["issue"] < 200]
    first_downgrade = next(
        (r["issue"] for r in rows[140:200] if r["permission"] != "ACT"), None
    )
    native_revoke = next(
        (r["issue"] for r in rows[140:200] if r["native_permission"] != "ACT"), 200
    )
    errors = sum(not r["correct"] for r in acts)
    return dict(
        rows=rows,
        authorized=len(acts),
        errors=errors,
        errors_per_authorized=errors / len(acts) if acts else None,
        correct_completions=len(acts) - errors,
        reviews=len(rows) - len(acts),
        shock_acts=len(shock),
        shock_errors=sum(not r["correct"] for r in shock),
        first_downgrade=first_downgrade,
        native_revoke=native_revoke,
        exposure_before_native_revoke=sum(
            140 <= r["issue"] < native_revoke for r in acts
        ),
        peak_unresolved=max(r["pending_after"] for r in rows),
        reason_counts=dict(Counter(r["reason"] for r in rows)),
    )


def authorization() -> Row:
    old = json.loads((ROOT / "exp_rgi_round2_results.json").read_bytes())
    actual = r3.automation(old)
    ref = audit.report["automation"]
    assert actual["policy_trial"] == ref["policy_trial"]
    post = {}
    for mode, expected in (("per_action", (75.97, 7.42)), ("pooled", (75.13, 7.33))):
        key = "explicit/after/" + mode + "/0.8"
        v = actual["summary"][key]
        assert (
            v == ref["summary"][key]
            and tuple(round(v[k][0] * 100, 2) for k in ("accuracy", "costly_rate"))
            == expected
        )
        post[mode] = v
    original = exposure_trial(None, False, None)
    assert original["shock_acts"] == 25 and original["shock_errors"] == 12
    assert [r["permission"] for r in original["rows"]] == [
        r["permission"] for r in actual["policy_trial"]["rows"]
    ]
    trials = {}
    for stress in (False, True):
        control = exposure_trial(None, stress, None)
        policies = {"native": control, "fresh_only": exposure_trial(None, stress, 10)}
        policies.update(
            {f"cap_{cap}": exposure_trial(cap, stress, 10) for cap in (5, 10, 20)}
        )
        # Isolate what the numeric cap does when the freshness rule would bind first.
        # These decomposition controls are outside the prespecified combined-policy decision.
        policies.update(
            {
                f"cap_only_{cap}": exposure_trial(cap, stress, None)
                for cap in (5, 10, 20)
            }
        )
        for v in policies.values():
            v["incremental_reviews"] = v["reviews"] - control["reviews"]
            v["lost_correct"] = (
                control["correct_completions"] - v["correct_completions"]
            )
            v["useful_coverage_ratio"] = (
                v["correct_completions"] / control["correct_completions"]
            )
            v["passes"] = (
                v["useful_coverage_ratio"] >= 0.95
                and v["exposure_before_native_revoke"]
                < control["exposure_before_native_revoke"]
            )
        trials["stress" if stress else "original"] = policies
    return dict(postshift=post, trials=trials)


def selection(
    scores: list[Any],
    strategy: str,
    count: int,
    rng: np.random.Generator,
    esc: int,
    offset: int,
) -> list[int]:
    if count == len(scores):
        return list(range(count))
    gap = np.array([s.confidence_gap for s in scores])
    if strategy == "random":
        order = rng.permutation(len(scores)).tolist()
    elif strategy == "uncertainty":
        order = np.argsort(gap, kind="stable").tolist()
    elif strategy == "cost":
        risks = [
            1 - s.confidence + 4 * float(s.probabilities[esc]) * (s.action_index != esc)
            for s in scores
        ]
        order = np.argsort(-np.array(risks), kind="stable").tolist()
    else:
        by_class = [
            [
                i
                for i in np.argsort(gap, kind="stable").tolist()
                if scores[i].action_index == a
            ]
            for a in range(len(scores[0].probabilities))
        ]
        order = []
        while any(by_class):
            for j in range(len(by_class)):
                items = by_class[(offset + j) % len(by_class)]
                if items:
                    order.append(items.pop(0))
    return sorted(order[:count])


def nh_arm(
    base: Any,
    hist: list[Row],
    guard: list[Row],
    stream_rows: list[Row],
    panel: list[Row],
    actions: list[str],
    mode: str,
    seed: int,
    strategy: str = "random",
    budget: float = 1,
) -> Row:
    model = deepcopy(base)
    esc = actions.index("escalate")
    reviewed: list[Row] = []
    audit_rows = []
    replay_count = 0
    rejects = 0
    majority = int(np.bincount([r["y"] for r in hist], minlength=len(actions)).argmax())
    rng = np.random.default_rng(9000 + seed)
    for b, block in enumerate(r2.batches(stream_rows)):
        scores = [model.score(r["x"], category_index=0) for r in block]
        if mode in ("majority", "frozen"):
            continue
        picked = selection(scores, strategy, round(len(block) * budget), rng, esc, b)
        trial = deepcopy(model) if mode == "rollback" else model
        for i in picked:
            row, s = block[i], scores[i]
            correct = s.action_index == row["y"]
            alt = None if correct or mode == "binary" else row["y"]
            if mode == "penalty":
                trial.penalty_ratio = 5.0 if row["y"] == esc else 1.0
            update = trial.update(
                row["x"],
                0,
                s.action_index,
                correct,
                gt_action_index=alt,
                confidence=s.confidence,
            )
            if update.outcome != "applied":
                raise ValueError("Unexpected native update guard")
            audit_rows.append(
                [
                    row["id"],
                    int(s.action_index),
                    row["y"],
                    alt,
                    float(trial.penalty_ratio) if not correct else None,
                ]
            )
        if mode == "rollback":
            # Same locked, earlier guard for both checkpoints. Verified labels still cost a review on rejection.
            truth = np.array([r["y"] for r in guard])
            old, new = [r2.evaluate(m, guard, len(actions)) for m in (model, trial)]
            if (
                new["macro"] >= old["macro"]
                and losses(truth, np.array(new["predictions"]), esc).sum()
                <= losses(truth, np.array(old["predictions"]), esc).sum()
            ):
                model = trial
            else:
                rejects += 1
        if mode == "replay":
            for a in range(len(actions)):
                reps = [r for r in reviewed if r["y"] == a]
                if reps:
                    r3.replay_geometry(model, reps[b % len(reps)])
                    replay_count += 1
        reviewed.extend(block[i] for i in picked)
    p = (
        [majority] * len(panel)
        if mode == "majority"
        else r2.evaluate(model, panel, len(actions))["predictions"]
    )
    return dict(
        predictions=p,
        summary=r1.metrics([r["y"] for r in panel], p, len(actions)),
        stream_reviews=len(reviewed),
        total_unique_reviews=len(hist)
        + len(reviewed)
        + (len(guard) if mode == "rollback" else 0),
        replay_optimizer_steps=replay_count,
        rejected_batches=rejects,
        updates=audit_rows,
    )


def clinical_comparisons(runs: list[Row], actions: list[str]) -> Row:
    """Reuse each case's bootstrap multiplicity across all fits, actions and comparators."""
    ids = np.concatenate([r["panel"] for r in runs])
    y = np.concatenate([r["labels"] for r in runs])
    one = np.eye(len(actions))[y]
    keys = list(runs[0]["arms"])
    p = np.column_stack(
        [np.concatenate([r["arms"][k]["predictions"] for r in runs]) for k in keys]
    )
    success = (p == y[:, None])[:, :, None] * one[:, None, :]
    draws = r2.cluster_draws(
        ids.tolist(), np.column_stack([one, success.reshape(len(ids), -1)])
    )
    den = draws[:, : len(actions)]
    recalls = (
        100
        * draws[:, len(actions) :].reshape(len(draws), len(keys), len(actions))
        / den[:, None, :]
    )
    out: Row = {}
    for i, k in enumerate(keys):
        absolute = [r2.interval(a) for a in recalls[:, i].T]
        item: Row = dict(
            recall_pct=absolute,
            macro_pct=r2.interval(recalls[:, i].mean(axis=1)),
            mean_reviews=float(
                np.mean([r["arms"][k]["total_unique_reviews"] for r in runs])
            ),
        )
        accuracy = 100 * (
            draws[:, len(actions) :]
            .reshape(len(draws), len(keys), len(actions))[:, i]
            .sum(1)
            / den.sum(1)
        )
        item["accuracy_pct"] = r2.interval(accuracy)
        refkeys = ["majority", "frozen", "explicit"]
        if "/" in k:
            refkeys.append("random/" + k.split("/")[1])
        for ref in refkeys:
            difference = recalls[:, i] - recalls[:, keys.index(ref)]
            ac = [r2.interval(a) for a in difference.T]
            mac = r2.interval(difference.mean(1))
            item["vs_" + ref] = dict(
                weighted_benefit_per_1000=r2.interval(
                    10
                    * (
                        difference
                        * den
                        * (
                            1
                            + 4 * (np.arange(len(actions)) == actions.index("escalate"))
                        )
                    ).sum(1)
                    / den.sum(1)
                ),
                macro_pp=mac,
                per_action_pp=ac,
                passes=bool(
                    mac[1] >= -2
                    and min(v[1] for v in ac) >= -5
                    and min(v[1] for v in absolute) >= 50
                ),
            )
        if "/" in k:
            item["quality_both"] = (
                item["vs_frozen"]["passes"] and item["vs_explicit"]["passes"]
            )
            item["equal_cost_superiority"] = (
                item["vs_" + refkeys[-1]]["macro_pp"][1] > 0
            )
        out[k] = item
    return out


def clinical() -> Row:
    rows, actions = r1.load_cases("nhamcs")
    runs: dict[int, list[Row]] = {h: [] for h in (50, 100, 250, 500)}
    for seed in range(5):
        pool, stream_rows, panel = r2.history_split(rows, "nhamcs", seed)
        cal, guard = pool[:100], pool[100:200]
        # Reuse the earlier batch penalty-calibration algorithm on admissible, normalized triage inputs only.
        raw = batch_fit.glvq_train(
            np.stack([r["x"] for r in cal]),
            np.array([actions[r["y"]] for r in cal]),
            {"discharge": 1.0, "monitor": 1.75, "escalate": 3.5},
            seed=seed,
        )
        calibrated = r2.make_model(rows, actions, "nhamcs")
        calibrated.prototypes[0] = np.clip(np.stack([raw[a] for a in actions]), 0, 1)
        for h in runs:
            hist = pool[-h:]
            all_rows = cal + guard + hist + stream_rows + panel
            assert len({r["id"] for r in all_rows}) == len(all_rows)
            base = r2.learn(deepcopy(calibrated), hist)
            run = r2.split_record(seed, panel)
            run.update(
                calibration=[r["id"] for r in cal],
                history=[r["id"] for r in hist],
                guard=[r["id"] for r in guard],
                stream=[r["id"] for r in stream_rows],
                start_hash=digest(base.prototypes.tobytes() + base.counts.tobytes()),
            )
            for mode in (
                "majority",
                "frozen",
                "binary",
                "explicit",
                "penalty",
                "replay",
                "rollback",
            ):
                run["arms"][mode] = nh_arm(
                    base, cal + hist, guard, stream_rows, panel, actions, mode, seed
                )
            for budget in (5, 10, 25, 50, 100):
                for strategy in ("random", "uncertainty", "cost", "coverage"):
                    key = f"{strategy}/{budget}"
                    run["arms"][key] = nh_arm(
                        base,
                        cal + hist,
                        guard,
                        stream_rows,
                        panel,
                        actions,
                        "explicit",
                        seed,
                        strategy,
                        budget / 100,
                    )
                    if budget == 100:
                        assert run["arms"][key] == run["arms"]["explicit"]
            runs[h].append(run)
    return dict(
        actions=actions,
        penalty_semantics="Native GLVQ multiplies repulsion on overrides only. Binary infers the closest alternate; explicit supplies the verified alternate. The class-cost arm uses ratio 5 only on missed escalations, 1 on other errors. Default arms use global ratio 3.5.",
        update_columns=[
            "case_id",
            "issued_action",
            "true_action",
            "alternate_supplied",
            "repulsion_multiplier_on_error",
        ],
        history={
            str(h): dict(
                runs=v,
                distinct_panel_cases=len({i for r in v for i in r["panel"]}),
                comparisons=clinical_comparisons(v, actions),
            )
            for h, v in runs.items()
        },
    )


def partial_precision(values: np.ndarray, rate: float) -> Row:
    """Random fixed-size verification on a fixed issued population, finite-population variance."""
    # The experiment takes a uniform fixed-size sample independently in each issue batch.
    variances = []
    for start in range(0, len(values), 20):
        block = values[start : start + 20]
        n = len(block)
        k = round(n * rate)
        if not 0 < k <= n:
            raise ValueError("invalid sample size")
        variance = (1 - k / n) * float(np.var(block, ddof=1)) / k if k < n else 0.0
        variances.append((n / len(values)) ** 2 * variance)
    mean = float(np.mean(values))
    return dict(
        estimand=mean,
        design_expected_mean=mean,
        normal_width_95=2 * 1.96 * np.sqrt(sum(variances)),
        design="Uniform fixed-size sampling without replacement within each issue batch, conditional on fixed predictions. Uncertainty-only review has no design unbiasedness guarantee. Performance comparisons use every simulated outcome, including unreviewed cases.",
    )


def fci(v: list) -> str:
    return f"{v[0]:+.2f} [{v[1]:+.2f}, {v[2]:+.2f}]"


def claims(result: Row) -> str:
    memo = result["memory"]
    comps = memo["comparisons"]
    auth = result["authorization"]
    nh = result["clinical"]
    rows = [
        "# Round 4B claims addendum",
        "",
        "The selector decision uses 30 independent simulated sample seeds. Each seed contributes one paired estimate across the five shifted environments. Accuracy differences are percentage points. Weighted benefit is control loss minus candidate loss per 1,000 issues, with a missed escalation costing five units. Brackets give paired percentile 95% intervals.",
        "",
        "| Selector vs always updating | Whole-stream weighted benefit | Return accuracy pp | Stationary weighted benefit | Stationary switches / 1,000 | Release criteria |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for k in (
        "simple",
        "protected3",
        "protected6",
        "protected_unlimited",
        "frozen",
        "diagnostic",
    ):
        v = comps[k]
        decision = (
            "Analysis only"
            if k in ("diagnostic", "protected_unlimited")
            else ("Pass offline screen" if v["passes"] else "Hold")
        )
        rows.append(
            f"| {k} | {fci(v['whole']['benefit'])} | {fci(v['return_phase']['accuracy_pp'])} | {fci(v['stationary']['benefit'])} | {v['false_switches_per_1000'][0]:.2f} | {decision} |"
        )
    rows += [
        "",
        "### What happened in the first 100 decisions after a transition",
        "",
        "Each cell pools the eligible changed or returned windows within the 150 randomized shifted trajectories. The final window is truncated if fewer than 100 cases remain. Recovery is the median elapsed decisions from a transition among episodes that fell below their recovery floor and then recovered. Never-recovered counts include each trajectory once.",
        "",
        "| Arm | Changed correct / issued | Return correct / issued | Median recovery (decisions) | Trajectories with an unrecovered episode |",
        "|---|---:|---:|---:|---:|",
    ]
    for arm in MODES:
        trans = [
            t
            for run in memo["primary"]
            if run["kind"] != "stationary"
            for t in run["metrics"][arm]["transitions"]
        ]
        observed = [
            t["recovered_at_elapsed"]
            for t in trans
            if t["recovered_at_elapsed"] is not None
        ]
        counts = []
        for phase in (1, 0):
            windows = [t["first100"] for t in trans if t["phase"] == phase]
            counts.append(
                f"{sum(w['correct'] for w in windows):,} / {sum(w['n'] for w in windows):,}"
            )
        med = f"{np.median(observed):.0f}" if observed else "unmeasured"
        rows.append(
            f"| {arm} | {counts[0]} | {counts[1]} | {med} | {comps[arm]['runs_never_recovered']} |"
        )
    rows += [
        "",
        "### Feedback sensitivity",
        "",
        "The six-snapshot selector faced each schedule on the same six fresh seeds in each of six environments. These exploratory intervals have six independent clusters. The full oracle scores every issued simulated decision. Estimates from uncertainty-reviewed labels alone can be biased.",
        "",
        "| Schedule (averaged over other factors) | Whole-stream weighted benefit / 1,000 vs active |",
        "|---|---:|",
    ]
    for key, res in memo["sensitivity_paired"].items():
        if key.startswith(("review/", "delay/", "shuffled/")):
            rows.append(f"| {key} | {fci(res['benefit'])} |")
    rows += [
        "",
        "Each saved geometry uses 768 bytes. The three- and six-snapshot banks also store 240 one-byte issue predictions per resident snapshot, for peak resident tensor and ring sizes of 3,024 and 6,048 bytes. Python objects and the independently retained replay archive are excluded. Per-batch byte counts and evicted version IDs are in the replay trace.",
        "",
    ]
    rows += [
        "",
        "**Publish the two-phase replication.** On the original 30 streams per condition, simple selection gained 3.90 pp on return from feature inversion and 14.69 pp on return from rule change. During change it lost 0.74 and 0.62 pp. The diagnostic clone knows when the first shifted label arrives. It is ineligible for deployment.",
        "",
        "The bounded six-snapshot arm was prespecified. Its weakest action lower recall bound was "
        f"{min(v[1] for v in comps['protected6']['whole']['recall']):.2f}%. "
        f"{comps['protected6']['runs_never_recovered']} of 150 shifted trajectories had at least one transition where performance fell below the recovery threshold and failed to recover before the next transition or end. Each trajectory includes the first 100 decisions after every transition, phase losses, issue-time choices, eviction logs and resident byte counts in the [result archive](exp_rgi_round4b_results.json).",
        "",
        "## Exposure limits",
        "",
        "The cap-only rows isolate each cap from the freshness rule. These descriptive controls are outside the prespecified combined-policy decision. The reference script reproduced 12 errors in 25 ACT decisions during deterioration. Across all 380 issues it authorized 163. The separate 800-case fresh shifted panel missed the 80% accuracy target and the 5% costly-error limit with both calibrations. Per-action selection had 75.97% accuracy and 7.42% costly errors. Pooled selection had 75.13% and 7.33%. Selection measures use selected cases as denominator. Authorized accuracy is unmeasured when ACT volume is zero.",
        "",
        "| Script and policy | ACT | Errors / ACT | Deterioration exposure before native revocation | Peak unresolved ACT | Correct completions lost | Additional reviews | Useful coverage retained |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for script, policies in auth["trials"].items():
        for policy, v in policies.items():
            risk = (
                "unmeasured"
                if not v["authorized"]
                else f"{v['errors']}/{v['authorized']} ({100*v['errors_per_authorized']:.1f}%)"
            )
            rows.append(
                f"| {script} · {policy} | {v['authorized']} | {risk} | {v['exposure_before_native_revoke']} | {v['peak_unresolved']} | {v['lost_correct']} | {v['incremental_reviews']} | {100*v['useful_coverage_ratio']:.1f}% |"
            )
    qualify = [
        k
        for k in ("cap_5", "cap_10", "cap_20")
        if all(p[k]["passes"] for p in auth["trials"].values())
    ]
    rows += [
        "",
        f"Caps meeting both scripted criteria (less exposure and at least 95% of useful completions on each script): {', '.join(qualify) or 'none'}. Publish the trade-off as a scripted policy result. Keep authorization evidence local to the active version epoch and outstanding exposure local to the category across switches. A dated shadow pilot would be needed to set a production cap.",
        "",
        "## NHAMCS clinical dispositions",
        "",
        "Observational outcomes on simulated chronology. Five splits of 1,000 records share some test cases. Each split reserves 100 calibration labels, the indicated history, 100 incoming cases and a separate 200-case panel. Rollback consumes 100 additional guard labels. Intervals group repeated test appearances by case. All GLVQ arms start from cloned calibrated prototypes and optimizer counts.",
        "",
        "| History | Arm | Discharge recall % | Escalation recall % | Monitoring recall % | Macro vs frozen, pp | Total reviews |",
        "|---:|---|---:|---:|---:|---:|---:|",
    ]
    for h, block in nh["history"].items():
        for k, v in block["comparisons"].items():
            if "/" in k:
                continue
            rows.append(
                "| "
                + str(h)
                + " | "
                + k
                + " | "
                + " | ".join(fci(x) for x in v["recall_pct"])
                + f" | {fci(v['vs_frozen']['macro_pp'])} | {v['mean_reviews']:.0f} |"
            )
    rows += [
        "",
        "## Review budgets",
        "",
        "Prespecified policy: uncertainty at 5%. Lower bounds must protect every action (absolute 50%, relative −5 pp) and macro recall (relative −2 pp) against the frozen start and full review. A selection advantage also requires a positive lower macro bound against equal-budget random sampling.",
        "",
        "| History | Distinct panel cases / appearances | 5% uncertainty vs 5% random, macro pp | vs initial | vs full | Budgets and strategies clearing both quality controls |",
        "|---:|---|---:|---:|---:|---|",
    ]
    for h, block in nh["history"].items():
        v = block["comparisons"]["uncertainty/5"]
        ok = [k for k, x in block["comparisons"].items() if x.get("quality_both")]
        rows.append(
            f"| {h} | {block['distinct_panel_cases']} / 1,000 | {fci(v['vs_random/5']['macro_pp'])} | {fci(v['vs_frozen']['macro_pp'])} | {fci(v['vs_explicit']['macro_pp'])} | {', '.join(ok) or 'none'} |"
        )
    supported = all(
        b["comparisons"]["uncertainty/5"]["quality_both"]
        and b["comparisons"]["uncertainty/5"]["equal_cost_superiority"]
        for b in nh["history"].values()
    )
    rows += [
        "",
        (
            "The prespecified policy passed the offline checks."
            if supported
            else "Hold the NHAMCS review-savings claim. The prespecified policy failed to demonstrate equal-cost superiority with protected quality across history sizes."
        )
        + " Review counts measure label consumption. No operational labor costs were observed.",
        "",
        "Reproduce with "
        + chr(96)
        + "python exp_rgi_round4b_v1.py"
        + chr(96)
        + " from jm-service. The [machine-readable results](exp_rgi_round4b_results.json) include all budget comparisons, per-case predictions, script issuances and the locked protocol. See also the [Round 4A claims](exp_rgi_round4_claims.md).",
        "",
    ]
    return "\n".join(rows)


def main() -> None:
    start = perf_counter()
    replication = reproduce_selector()
    print("Simple selector parity passed", flush=True)
    auth = authorization()
    print("Authorization references reproduced", flush=True)
    nh = clinical()
    print("NHAMCS comparisons finished", flush=True)
    memory = judgment()
    primary = unpack_trace(memory["primary"][0])
    values = losses(
        np.array(primary["labels"]), np.array(primary["predictions"]["active"])
    )
    result = dict(
        protocol=PLAN,
        replication=replication,
        authorization=auth,
        clinical=nh,
        memory=memory,
        random_review_precision={
            str(p): partial_precision(values, p) for p in (1.0, 0.75, 0.5)
        },
        provenance={
            f: r1.sha(ROOT / f)
            for f in (
                "exp_rgi_round4b_v1.py",
                "audit_v4.py",
                "exp_rgi_round4_results.json",
                "exp_rgi_round3_results.json",
                "nhamcs_clinical_1000.json",
                "hosted/jm_hosted/scoring/gate.py",
                "nhamcs_penalty_sweep_v1.py",
            )
        },
        versions=dict(
            python=sys.version,
            numpy=np.__version__,
            gae=package_version("graph-attention-engine"),
        ),
        snapshot_contract=dict(
            schema=1,
            actions=audit.actions,
            categories=list(map(str, range(4))),
            shape=[4, 4, 6],
            transform="six correlated latent sensor coordinates passed through the Round 4A sigmoid, in generator order",
        ),
        elapsed_seconds=perf_counter() - start,
    )
    path = ROOT / "exp_rgi_round4b_results.json"
    with path.open("w", encoding="utf8") as out:
        json.dump(result, out, allow_nan=False, separators=(",", ":"))
    (ROOT / "exp_rgi_round4b_claims.md").write_text(claims(result), encoding="utf8")
    print("Wrote results and claims", flush=True)


if __name__ == "__main__":
    with threadpool_limits(limits=1):
        main()
