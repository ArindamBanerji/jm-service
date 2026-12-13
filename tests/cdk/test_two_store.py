"""Twelve proof groups for the CDK-R02 counterfactual replay."""

from __future__ import annotations

import json
from itertools import product
from pathlib import Path
from typing import Any

import pytest

from experiments.cdk.fixed_ops.contracts import Rooftop, Scope
from experiments.cdk.fixed_ops.engine import Arm
from experiments.cdk.scenarios import two_store_v1 as study


@pytest.fixture(scope="module")
def result() -> dict[str, Any]:
    return study.run()


@pytest.fixture(scope="module")
def histories() -> dict[str, study.History]:
    folder, manifest = study._input_root(study.DATA)
    rooftops = {
        ro["store"]: Rooftop.model_validate(ro)
        for ro in study._rows(folder, manifest, "rooftops")
    }
    return {
        alias: study.november(folder, manifest, alias, rooftops[f"pacific/{alias}"])
        for alias in study.STORES
    }


def test_november_plateau_and_distinct_signals(
    histories: dict[str, study.History],
) -> None:
    for alias, expected in (
        ("bayshore", "appointment_lead_time"),
        ("ridgeline", "confirmation_status"),
    ):
        history = histories[alias]
        assert (len(history.misses), len(history.cases)) == (49, 350)
        ranked = study.associations(history.cases, history.misses)
        assert next(iter(ranked)) == expected


def test_complete_factorial_design(result: dict[str, Any]) -> None:
    keys = [(r["store"], r["seed"], r["policy"]) for r in result["rows"]]
    assert len(keys) == len(set(keys)) == 24
    assert set(keys) == set(
        product(
            ("pacific/bayshore", "pacific/ridgeline"),
            (42, 43, 44),
            ("leave_alone", "extra_confirm", "offer_better_slot", "rgi"),
        )
    )
    assert all(r["bookings"] == 350 for r in result["rows"])


def test_temporal_separation_and_untouched_panel(
    histories: dict[str, study.History],
) -> None:
    for history in histories.values():
        month = study.diagnosis_followup(42, history.store, history.cases)
        panel = study.diagnosis_followup(42, history.store, history.cases, panel=True)
        nov_end = max(a.no_show_cutoff for a in history.cases)
        dec_end = max(a.no_show_cutoff for a in month.appointments)
        assert all(
            a.service_date.month == 12
            and nov_end < a.issued_at <= a.scheduled_at
            and a.assignment == "scored"
            for a in month.appointments
        )
        assert len(panel.appointments) == 100
        assert all(
            a.assignment == "panel" and a.issued_at > dec_end
            for a in panel.appointments
        )
        ids = [a.id for a in [*history.cases, *month.appointments, *panel.appointments]]
        assert len(ids) == len(set(ids))


def test_arms_pair_visits_and_seeds_vary(result: dict[str, Any]) -> None:
    signatures = set()
    for store, seed in product(study.STORES, study.SEEDS):
        group = [
            r
            for r in result["rows"]
            if r["seed"] == seed and r["store"] == f"pacific/{store}"
        ]
        signature = {r["case_ids_sha256"] for r in group}
        assert len(signature) == 1
        signatures.update(signature)
        control = next(r for r in group if r["policy"] == "leave_alone")
        assert all(r["workflow_shows"] == control["shows"] for r in group)
    assert len(signatures) == 6


def test_fixed_policies_and_cross_intervention_order(result: dict[str, Any]) -> None:
    for alias, matched, crossed in (
        ("bayshore", "offer_better_slot", "extra_confirm"),
        ("ridgeline", "extra_confirm", "offer_better_slot"),
    ):
        for seed in study.SEEDS:
            rows = {
                r["policy"]: r
                for r in result["rows"]
                if r["seed"] == seed and r["store"] == f"pacific/{alias}"
            }
            for policy in (matched, crossed, "leave_alone"):
                assert rows[policy]["executed_actions"] == {policy: 350}
            assert (
                rows[matched]["shows"]
                > rows[crossed]["shows"]
                >= rows["leave_alone"]["shows"]
            )


def test_rgi_uses_booking_only_d01_choices(
    result: dict[str, Any], histories: dict[str, study.History]
) -> None:
    for alias, history in histories.items():
        month = study.diagnosis_followup(42, history.store, history.cases)
        scope = Scope(
            scenario="CDK-08",
            kind="attendance",
            store=history.store.store,
            arm="independent-check",
        )
        model = Arm(scope, history.prior, frozen=True)
        choices = [
            next(
                r.action
                for r in ranking
                if r.action in ("leave_alone", "extra_confirm", "offer_better_slot")
            )
            for ranking in model.evaluate_panel(month.appointments)
        ]
        row = next(
            r
            for r in result["rows"]
            if r["seed"] == 42
            and r["store"] == history.store.store
            and r["policy"] == "rgi"
        )
        assert row["executed_actions"] == {
            action: choices.count(action) for action in set(choices)
        }
        truth = {r["case_id"]: r["show_under_action"] for r in month.potentials}
        shows = [
            case
            for case, action in zip(month.appointments, choices, strict=True)
            if truth[case.id][study.ATTENDANCE_ACTIONS.index(action)]
        ]
        assert len(shows) == row["shows"]
        assert (
            sum(case.estimate_cents for case in shows)
            == row["simulated_completed_ro_cents"]
        )
        assert model.revision == 0 and model.centroids() == history.prior


def test_attendance_is_a_paired_business_outcome(result: dict[str, Any]) -> None:
    for row in result["rows"]:
        n, shows = row["bookings"], row["shows"]
        assert row["additional_shows"] == shows - row["workflow_shows"]
        assert row["group_attendance_rate"] == shows / n
        assert row["change_from_november"] == pytest.approx(shows / n - 0.86)
        assert row["attendance_change"] == row["additional_shows"] / n


def test_paired_wilson_intervals(result: dict[str, Any]) -> None:
    assert study.wilson(0, 10) == pytest.approx((0, 0.2775328))
    assert study.wilson(5, 10) == pytest.approx((0.2365931, 0.7634069))
    assert study.wilson(10, 10) == pytest.approx((0.7224672, 1))
    for row in result["rows"]:
        assert row["attendance_ci95"] == study.wilson(row["shows"], row["bookings"])
        expected = (
            (0.0, 0.0)
            if row["policy"] == "leave_alone"
            else study.wilson(row["additional_shows"], row["bookings"])
        )
        assert row["attendance_change_ci95"] == expected
        lo, hi = row["attendance_ci95"]
        control_lo, control_hi = study.wilson(row["workflow_shows"], row["bookings"])
        marginal = (
            (0.0, 0.0)
            if row["policy"] == "leave_alone"
            else (lo - control_hi, hi - control_lo)
        )
        envelope = row["r01_marginal_wilson_envelope"]
        assert envelope["attendance_change"] == pytest.approx(marginal)
        assert envelope["modeled_incremental_usd"] == pytest.approx(
            [rate * row["bookings"] * 275 for rate in marginal]
        )


def test_simulated_receipts_and_modeled_uplift(result: dict[str, Any]) -> None:
    assert result["evidence"] == "SIMULATED"
    assert result["financial_basis"] == {
        "label": "MODELED ILLUSTRATION",
        "usd_per_additional_show": 275,
    }
    for row in result["rows"]:
        assert row["simulated_completed_ro_cents"] > 0
        assert row["modeled_incremental_usd"] == 275 * (
            row["shows"] - row["workflow_shows"]
        )
        expected = [
            bound * row["bookings"] * 275 for bound in row["attendance_change_ci95"]
        ]
        assert row["modeled_incremental_usd_ci95"] == pytest.approx(expected)


def test_post_feedback_recommendation_transitions(result: dict[str, Any]) -> None:
    for row in result["rows"]:
        transitions = row["panel_transitions"]
        changes = sum(
            n for pair, n in transitions.items() if len(set(pair.split(" -> "))) == 2
        )
        assert sum(transitions.values()) == row["panel_size"] == 100
        assert row["changed_recommendations"] == changes
        assert row["recommendation_changed"] == (changes > 0)
        if row["review_updates"] == 0:
            assert changes == 0
    assert any(row["recommendation_changed"] for row in result["rows"])


def test_factor_shifts_include_all_axes_and_undefined_groups(
    result: dict[str, Any],
) -> None:
    assert study.associations([], set()) == dict.fromkeys(study.ATTENDANCE_FACTORS)
    for row in result["rows"]:
        shifts = row["factor_importance_shift"]
        assert set(shifts) == set(study.ATTENDANCE_FACTORS)
        for factor, shift in shifts.items():
            after = row["factor_association_december"][factor]
            if row["shows"] in (0, row["bookings"]):
                assert shift is None and after is None
            else:
                assert shift == pytest.approx(
                    after - row["factor_association_november"][factor]
                )


def test_replay_reproduces_published_evidence_and_chart(
    result: dict[str, Any], tmp_path: Path
) -> None:
    study.write_report(result, tmp_path)
    for file in ("result.json", "comparison.md"):
        assert (tmp_path / file).read_text(encoding="utf-8") == (
            study.OUTPUT / file
        ).read_text(encoding="utf-8")
    assert json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))[
        "december_seeds"
    ] == [42, 43, 44]
    for path in (tmp_path, study.OUTPUT):
        assert (path / "attendance.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
