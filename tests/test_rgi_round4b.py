"""Offline invariants for the version selector, evidence limits and clinical review."""

from copy import deepcopy
import numpy as np
import pytest

import exp_rgi_round4b_v1 as exp


def test_immutable_snapshot_survives_learning_and_eviction() -> None:
    m, x, c, y, _ = exp.geometry_stream(333, "stationary", False)
    snap = exp.Snapshot.save(0, m.mu)
    before = snap.predict(x, c)
    original = m.mu.copy()
    exp.audit.learn(m, x, c, y, exp.audit.issue(m, x, c, range(20)))
    assert not np.array_equal(m.mu, original)
    with pytest.raises(ValueError):
        np.frombuffer(snap.geometry, dtype="<f8")[0] = 2
    assert np.array_equal(before, snap.predict(x, c))


def test_selector_never_sees_future_labels_or_phase_markers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reference = exp.stream(333, "stationary")
    generate = exp.geometry_stream

    def altered(seed: int, kind: str, aligned: bool) -> tuple:
        m, x, c, y, phase = generate(seed, kind, aligned)
        phase[:] = 1
        y[601:] = (y[601:] + 1) % 4
        return m, x, c, y, phase

    monkeypatch.setattr(exp, "geometry_stream", altered)
    other = exp.stream(333, "stationary")
    for arm in ("active", "simple", "protected3", "protected6", "protected_unlimited"):
        # Batch 600 is the first changed-label issue. Its labels mature before issue 640.
        assert other["predictions"][arm][:640] == reference["predictions"][arm][:640]
        if arm != "active":
            assert other["selections"][arm][:32] == reference["selections"][arm][:32]


def test_sparse_fallback() -> None:
    y = np.arange(119) % 4
    assert exp.choose(y, (y + 1) % 4, {0: y}, True) == (exp.ACTIVE, "sparse")


def test_missing_class_blocks_dominant_candidate() -> None:
    y = np.arange(120) % 3
    assert exp.choose(y, (y + 1) % 4, {0: y}, True) == (exp.ACTIVE, "absent_class")


def test_requires_two_distinct_winning_windows_and_class_floor() -> None:
    y = np.arange(120) % 4
    active = y.copy()
    active[60::4] = 2
    assert exp.choose(y, active, {0: y}, True)[0] == exp.ACTIVE
    active[:60:4] = 2
    assert exp.choose(y, active, {0: y}, True)[0] == 0
    bad = y.copy()
    bad[y == 1] = 0
    assert exp.choose(y, (y + 1) % 4, {0: bad}, True)[0] == exp.ACTIVE


def test_eviction_preserves_best_and_bounds_resident_bank() -> None:
    bank = [0, 200, 400, 600]
    assert exp.evict(bank, {0: 4, 200: 7, 400: 8}, 3) == 200
    assert bank == [0, 400, 600]
    run = exp.stream(113, "abrupt_return")
    evicted = [r for r in run["selections"]["protected3"] if r[3] is not None]
    assert evicted and max(v[4] for v in evicted) == 3
    for k, s in run["snapshots"].items():
        snap = exp.Snapshot(int(k), bytes.fromhex(s["geometry_hex"]), tuple(s["shape"]))
        _, x, c, _, _ = exp.geometry_stream(113, "abrupt_return", False)
        assert (
            snap.predict(x[int(k) :], c[int(k) :]).tolist()
            == run["shadow_predictions"][k]
        )


def mature_state(cap: int | None = None, stale: int | None = None) -> exp.Exposure:
    state = exp.Exposure(cap, stale)
    for i in range(100):
        state.issue(i, "one", 0, True)
        state.resolve(i, True)
    return state


def test_permission_does_not_follow_version_switch_or_return() -> None:
    state = mature_state()
    assert state.issue(100, "one", 0, True)["permission"] == "ACT"
    row = state.issue(101, "one", 1, True)
    assert (
        row["permission"] == "SHADOW"
        and row["verified"] == 0
        and row["pending_before"] == 1
    )
    state.resolve(100, True)
    assert state.issue(102, "one", 1, True)["verified"] == 0
    assert state.issue(103, "one", 0, True)["permission"] == "SHADOW"


def test_category_exposure_cap_counts_only_unresolved_act() -> None:
    state = mature_state(5)
    for i in range(100, 105):
        assert state.issue(i, "one", 0, True)["permission"] == "ACT"
    full = state.issue(105, "one", 0, True)
    assert (
        full["reason"] == "exposure_cap"
        and full["permission"] == "PROPOSE"
        and full["pending_after"] == 5
    )
    assert state.issue(106, "two", 0, True)["pending_before"] == 0
    state.resolve(103, False)
    assert state.issue(107, "one", 0, True)["permission"] == "ACT"


def test_staleness_admin_off_and_fresh_recovery() -> None:
    state = mature_state(None, 10)
    assert state.issue(100, "one", 0, False)["permission"] == "PROPOSE"
    stale = state.issue(111, "one", 0, True)
    assert stale["native_permission"] == "ACT" and stale["reason"] == "stale_evidence"
    state.resolve(111, True)
    assert state.issue(112, "one", 0, True)["permission"] == "ACT"


def test_stationary_noninferiority_on_stable_perfect_scorer() -> None:
    rng = np.random.default_rng(176)
    differences = []
    for _ in range(30):
        y = rng.integers(4, size=120)
        active = y.copy()
        chosen, _ = exp.choose(y, active, {0: y, 200: (y + 1) % 4}, True)
        assert chosen == exp.ACTIVE
        differences.append((exp.losses(y, active) - exp.losses(y, y)).mean())
    assert exp.ci(differences) == [0, 0, 0]
    actual = exp.stream(555, "stationary")
    assert not actual["metrics"]["protected6"]["transitions"]
    assert actual["metrics"]["protected6"]["false_switches_per_1000"] is not None


def test_partial_random_verification_widens_uncertainty_without_design_bias() -> None:
    # Fixed finite population: enumerate every subset under simple random sampling.
    from itertools import combinations

    loss = np.array([0, 0, 1, 0, 1, 5, 0, 5])
    widths = []
    for rate in (1.0, 0.75, 0.5):
        stats = exp.partial_precision(loss, rate)
        means = np.array(
            [loss[list(s)].mean() for s in combinations(range(8), round(rate * 8))]
        )
        assert means.mean() == pytest.approx(stats["design_expected_mean"])
        assert 2 * 1.96 * means.std() == pytest.approx(stats["normal_width_95"])
        widths.append(stats["normal_width_95"])
    assert widths[2] > widths[1] > widths[0]
    # Deterministic review of high-risk cases has no unbiasedness guarantee.
    assert loss[np.argsort(loss)[-4:]].mean() != loss.mean()


def test_out_of_order_receipts_resolve_once_against_original_issue() -> None:
    y = np.array([3, 2, 0])
    known = np.full(3, -1)
    assert exp.admit([2, 0, 2], y, known) == [2, 0]
    assert known.tolist() == [3, -1, 0]
    assert exp.admit([1, 0], y, known) == [1]
    rows = exp.exposure_trial(5, True, 10)["rows"]
    assert any(r["due"] < rows[i - 1]["due"] for i, r in enumerate(rows) if i)
    assert any(r["reason"] == "admin_off" for r in rows)
    assert any(r["reason"] == "stale_evidence" for r in rows)


def test_clinical_penalty_and_review_accounting() -> None:
    cases, actions = exp.r1.load_cases("nhamcs")
    history, incoming, panel = exp.r2.history_split(cases, "nhamcs", 1)
    base = exp.r2.make_model(cases, actions, "nhamcs")
    original = deepcopy(base.prototypes)
    v = exp.nh_arm(base, history, [], incoming, panel, actions, "penalty", 1)
    errors = [r for r in v["updates"] if r[1] != r[2]]
    assert errors and all(
        r[4] == (5 if r[2] == actions.index("escalate") else 1) for r in errors
    )
    assert {r[0] for r in v["updates"]}.isdisjoint(r["id"] for r in panel)
    assert np.array_equal(original, base.prototypes)
    assert v["total_unique_reviews"] == len(history) + 100


def test_sparse_issue_clock_and_conflicting_final() -> None:
    state = exp.Exposure(5, 10)
    state.issue(10, "one", 0, True)
    state.resolve(10, False)
    assert state.issue(100, "one", 1, True)["verified"] == 0
    state.resolve(100, True)
    state.resolve(100, True)
    with pytest.raises(ValueError, match="Conflicting"):
        state.resolve(100, False)
    with pytest.raises(ValueError, match="Unknown"):
        state.resolve(99, True)
    assert state.issue(110, "one", 1, True)["verified"] == 1


def test_trace_round_trip_and_phase_recovery_semantics() -> None:
    r = exp.stream(777, "rule_return", delay=5, review="0.5", shuffled=True)
    prior = r["predictions"]
    packed = exp.package_trace(r)
    assert exp.unpack_trace(packed)["predictions"] == prior
    assert all(
        v["fell_below"]
        or (v["recovered_at_elapsed"] is None and not v["never_recovered"])
        for v in packed["metrics"]["protected6"]["transitions"]
    )
    packed["trace_sha256"] = "corrupt"
    with pytest.raises(ValueError, match="checksum"):
        exp.unpack_trace(packed)
