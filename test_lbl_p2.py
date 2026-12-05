import math
import pytest
from jm_core import DomainConfig, JudgmentMemoryEngine


def engine():
    return JudgmentMemoryEngine(DomainConfig('d', 'demo', ['stable', 'signal'], ['c'], ['yes', 'no']))


def test_score_readonly_matches_score():
    e = engine(); factors = {'stable': .3, 'signal': .8}
    before = e.total_decisions; readonly = e.score_readonly(factors, 'c')
    assert e.total_decisions == before
    assert readonly == e.score(factors, 'c').all_scores


def test_score_readonly_unknown_category():
    with pytest.raises(ValueError): engine().score_readonly({}, 'bad')


def test_score_readonly_nonfinite_factor():
    for value in (float('nan'), float('inf')):
        with pytest.raises(ValueError): engine().score_readonly({'stable': value}, 'c')


def test_score_readonly_no_side_effects():
    e = engine(); before = e.export_state(); log = dict(e.decision_log)
    for _ in range(100): e.score_readonly({'stable': .2}, 'c')
    assert e.export_state() == before and e.decision_log == log


def test_batch_parity():
    e = engine(); items = [{'factors': {'stable': .2}, 'category': 'c'}, {'factors': {'signal': .9}, 'category': 'c'}]
    assert e.score_readonly_batch(items) == [e.score_readonly(x['factors'], x['category']) for x in items]


def test_batch_atomic():
    e = engine(); before = e.export_state()
    with pytest.raises(ValueError): e.score_readonly_batch([{'factors': {}, 'category': 'c'}, {'factors': {}, 'category': 'bad'}])
    assert e.export_state() == before


def test_batch_no_state_changes():
    e = engine(); before = e.export_state(); log = dict(e.decision_log)
    e.score_readonly_batch([{'factors': {'stable': .1}, 'category': 'c'}] * 100)
    assert e.export_state() == before and e.decision_log == log


def _inversion_engine(aligned=False):
    e = engine(); e.conservation.total_verified = 50
    for i in range(20):
        e.variance_trackers['stable'].update(.5)
        e.variance_trackers['signal'].update(i / 20)
    for _ in range(10):
        e.correct_trackers['stable'].update(.8 if aligned else .5)
        e.incorrect_trackers['stable'].update(.2 if aligned else .5)
        e.correct_trackers['signal'].update(.8 if not aligned else .5)
        e.incorrect_trackers['signal'].update(.2 if not aligned else .5)
    return e


def test_signal_confidence_inversion_none_under_50():
    e = _inversion_engine(); e.conservation.total_verified = 49
    assert e.signal_confidence_inversion() is None


def test_signal_confidence_inversion_none_under_10_correct():
    e = _inversion_engine(); e.correct_trackers['stable'].count = 9
    assert e.signal_confidence_inversion() is None


def test_signal_confidence_inversion_detected():
    result = _inversion_engine().signal_confidence_inversion()
    assert result is not None
    assert {'trusted_factor', 'trusted_factor_variance', 'actual_signal_factor', 'actual_signal_gap', 'interpretation'} <= result.keys()
    assert result['trusted_factor'] == 'stable' and result['actual_signal_factor'] == 'signal'


def test_signal_confidence_inversion_no_inversion():
    assert _inversion_engine(aligned=True).signal_confidence_inversion() is None


def test_dual_welford_persists():
    e = _inversion_engine(); restored = JudgmentMemoryEngine.from_state(e.export_state())
    assert restored.export_state()['correct_trackers'] == e.export_state()['correct_trackers']
    assert restored.export_state()['incorrect_trackers'] == e.export_state()['incorrect_trackers']


def test_legacy_state_loads():
    state = engine().export_state(); state.pop('correct_trackers'); state.pop('incorrect_trackers')
    restored = JudgmentMemoryEngine.from_state(state)
    assert all(w.count == 0 for w in restored.correct_trackers.values())
    assert all(w.count == 0 for w in restored.incorrect_trackers.values())


def test_centroid_disagreement_basic():
    a, b = engine(), engine(); b.centroids['c|yes'] = [.9, .9]
    assert a.centroid_disagreement([b], 'c', 'yes') > 0


def test_centroid_disagreement_no_peers():
    assert engine().centroid_disagreement([], 'c', 'yes') is None


def test_learn_eta_override():
    a, b = engine(), engine(); x = a.score({'stable': 1}, 'c'); y = b.score({'stable': 1}, 'c')
    assert a.learn(x.decision_id, 'yes', eta=.5).learning_rate_used == .5
    b.learn(y.decision_id, 'yes')
    assert a.centroids['c|yes'][0] > b.centroids['c|yes'][0]


def test_learn_eta_validation():
    e = engine(); decision = e.score({}, 'c')
    for eta in (0, 1.5, math.nan):
        with pytest.raises(ValueError): e.learn(decision.decision_id, 'yes', eta=eta)
    assert e.conservation.total_verified == 0


def test_learn_outcome_correct_override():
    e = engine(); decision = e.score({'stable': .8}, 'c')
    e.learn(decision.decision_id, 'yes', confirmed=True, outcome_correct=False)
    assert e.incorrect_trackers['stable'].count == 1 and e.correct_trackers['stable'].count == 0


def test_learn_track_outcome_false():
    e = engine(); decision = e.score({'stable': .8}, 'c')
    e.learn(decision.decision_id, 'yes', track_outcome=False)
    assert all(w.count == 0 for w in e.correct_trackers.values())
    assert all(w.count == 0 for w in e.incorrect_trackers.values())
