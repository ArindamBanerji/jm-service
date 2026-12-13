"""Run in jm-service beside exp_rgi_round3_results.json. Offline, prints only."""
from copy import deepcopy
import hashlib
import inspect
import json
from pathlib import Path

import numpy as np
from gae import build_profile_scorer, ProfileScorer

report = json.loads(Path("exp_rgi_round3_results.json").read_bytes())
scorer_file = Path(inspect.getfile(ProfileScorer))
assert hashlib.sha256(scorer_file.read_bytes()).hexdigest() == report["hashes"]["profile_scorer.py"]
actions = report["actions"]["synthetic"]
categories = list(map(str, range(4)))


def cases(seed, n=5900, law=17013):
    weights = np.random.default_rng(law).normal(size=(4, 6, 4))
    rng = np.random.default_rng(seed)
    z = rng.normal(size=(n, 6))
    z[:, 1] += 0.45 * z[:, 0]
    c = rng.integers(0, 4, n)
    logits = np.einsum("ij,ijk->ik", z, weights[c]) + rng.normal(0, 0.8, (n, 4))
    return 1 / (1 + np.exp(-z)), c, logits.argmax(axis=1)


def start(x, c, y, rows):
    neutral = {k: {a: [0.5] * 6 for a in actions} for k in categories}
    model = build_profile_scorer(categories, actions, neutral, n_factors=6)
    sums = np.zeros_like(model.mu)
    count = np.zeros((4, 4), int)
    for i in rows:
        count[c[i], y[i]] += 1
        sums[c[i], y[i]] += x[i]
    denom = count[:, :, None]
    np.divide(sums, denom, out=model.mu, where=denom > 0)
    return model


def predict(centers, x, c):
    return np.square(x[:, None, :] - centers[c]).sum(2).argmin(1)


def issue(model, x, c, block):
    return [(i, model.score(x[i], category_index=int(c[i]))) for i in block]


def learn(model, x, c, y, issued, mode="explicit"):
    for i, score in issued:
        ok = bool(score.action_index == y[i])
        truth = None if ok or mode == "binary" else int(y[i])
        receipt = model.update(x[i], int(c[i]), score.action_index, ok,
                               gt_action_index=truth, confidence=float(score.confidence))
        assert receipt.outcome == "applied", receipt.outcome


def macro(y, p):
    return 100 * np.mean([(p[y == i] == i).mean() for i in range(4)])


def fresh(seed, law=17013, verify=False):
    x, c, y = cases(seed, law=law)
    replay = start(x, c, y, [])
    for j in range(4900, 5000, 20):
        learn(replay, x, c, y, issue(replay, x, c, range(j, j + 20)))
    empirical = start(x, c, y, range(4900, 5000))
    models = {}
    for name, base in [("history", replay), ("means", empirical)]:
        models[name + "/frozen"] = base
        for mode in ("binary", "explicit"):
            m = deepcopy(base)
            for j in range(5000, 5100, 20):
                learn(m, x, c, y, issue(m, x, c, range(j, j + 20)), mode)
            models[name + "/" + mode] = m
    models["means/stream_mean"] = start(x, c, y, range(4900, 5100))
    pull = deepcopy(empirical)
    for i in range(5000, 5100):
        cell = pull.mu[c[i], y[i]]
        cell += pull.eta * (x[i] - cell)
    models["means/pull_only"] = pull
    result = {}
    for name, m in models.items():
        p = predict(m.mu, x[5500:], c[5500:])
        if verify:
            ref = report["exp1"]["fresh/native"]["100"]["runs"][0]
            assert ref["labels"] == y[5500:].tolist()
            assert ref["arms"][name]["predictions"] == p.tolist(), name
        result[name] = [macro(y[5500:], p), int((p == y[5500:]).sum())]
    return result


def direct():
    r = report["exp1"]["fresh/native"]["100"]["runs"][0]
    y = np.array(r["labels"])
    one_hot = np.eye(4)[y]
    keys, inv = np.unique(r["clusters"], return_inverse=True)
    n = len(keys)
    assert n == len(y) == 400
    weights = np.random.default_rng(812).multinomial(n, np.full(n, 1/n), size=2000)
    weights = weights[:, inv]
    def correct(arm):
        return np.array(r["arms"][arm]["predictions"]) == y
    for a, b in [("means/explicit", "history/frozen"),
                 ("means/explicit", "history/explicit"),
                 ("means/explicit", "means/frozen"),
                 ("means/explicit", "means/binary"),
                 ("history/explicit", "history/frozen")]:
        delta = correct(a).astype(int) - correct(b).astype(int)
        numerator = one_hot * delta[:, None]
        effect = 100 * (numerator.sum(0) / one_hot.sum(0)).mean()
        sample = 100 * np.nanmean((weights @ numerator) / (weights @ one_hot), axis=1)
        print(a, "minus", b, "macro pp", round(effect, 3),
              "95% CI", np.round(np.percentile(sample, [2.5, 97.5]), 3),
              "fixed/new", sum(delta == 1), sum(delta == -1))


def stress():
    print("Original cohort verified", fresh(73192, verify=True))
    for vary in (False, True):
        runs = [fresh(80000 + i, law=90000 + i if vary else 17013) for i in range(100)]
        print("Vary rule", vary)
        for arm in runs[0]:
            print(arm, "mean macro and correct per 400",
                  np.round(np.mean([r[arm] for r in runs], axis=0), 3))
        for a, b in [("means/frozen", "history/frozen"),
                     ("means/explicit", "history/explicit"),
                     ("means/stream_mean", "history/explicit"),
                     ("history/explicit", "history/frozen"),
                     ("history/explicit", "history/binary"),
                     ("means/explicit", "means/binary")]:
            delta = np.array([r[a][0] - r[b][0] for r in runs])
            print(a, "minus", b, "mean pp", round(delta.mean(), 3),
                  "wins out of 100", int(sum(delta > 0)))


def delayed(kind, seed, verify):
    x, c, y = cases(seed, 1800)
    m = start(x, c, y, range(200))
    x, c, y = x[400:].copy(), c[400:], y[400:].copy()
    if kind == "feature":
        x[400:1000, :2] = 1 - x[400:1000, :2]
    else:
        y[400:1000] = (y[400:1000] + 1) % 4
    pending, active, paused, chosen = [], [], [], []
    snapshots = []
    for lo in range(0, 1400, 20):
        if lo == 440:
            reference = m.mu.copy()
        if len(pending) == 2:
            learn(m, x, c, y, pending.pop(0))
        hi = lo + 20
        block = issue(m, x, c, range(lo, hi))
        pending.append(block)
        p = [score.action_index for _, score in block]
        active.extend(p)
        paused.extend(p if lo < 440 else predict(reference, x[lo:hi], c[lo:hi]))
        end = lo - 20
        candidates = [s for birth, s in snapshots if end - birth >= 60]
        if candidates:
            recent = slice(end - 60, end)
            wins = [int((np.array(active[recent]) == y[recent]).sum())]
            for s in candidates:
                q = predict(s, x[recent], c[recent])
                wins.append(int((q == y[recent]).sum()))
            best = int(np.argmax(wins))
            chosen.extend(p if best == 0 else predict(candidates[best - 1], x[lo:hi], c[lo:hi]))
        else:
            chosen.extend(p)
        if lo % 200 == 0:
            snapshots.append((lo, m.mu.copy()))
    if verify:
        r = report["drift"][kind]["runs"][seed - 63200]
        assert active == r["arms"]["explicit"]["predictions"]
        assert y.tolist() == r["labels"]
    return np.array([y, active, paused, chosen])


def phases():
    for kind in ("feature", "rule"):
        for first, n in [(63200, 5), (94000, 30)]:
            data = np.array([delayed(kind, seed, first == 63200) for seed in range(first, first+n)])
            print(kind, "first seed", first, "streams", n, "columns active / paused / selector")
            for lo, hi in ((400, 600), (800, 1000), (400, 1000), (1000, 1400)):
                target = data[:, :1, lo:hi]
                correct = (data[:, 1:, lo:hi] == target)
                print(lo, hi, "accuracy", np.round(100*correct.mean(axis=(0, 2)), 2),
                      "correct", correct.sum(axis=(0, 2)),
                      "costly misses", ((~correct) & (target == 2)).sum(axis=(0, 2)))


if __name__ == "__main__":
    direct()
    stress()
    phases()
