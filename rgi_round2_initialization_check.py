r"""Replay the RGI v3 initialization analysis offline. No calls to hosted services.

In the same virtual environment as the round-two runner, run from jm-service:
    python .\rgi_round2_initialization_check.py
    python .\rgi_round2_initialization_check.py --root .

Requires NumPy, the matching gae package, exp_rgi_round2_results.json and
synthetic_clinical_200.json. Writes only to stdout. The exercise uses synthetic
labels and previously inspected splits. It measures classification only.
No production evidence, permission, or verification state is imported.
"""
import argparse
from copy import deepcopy
import hashlib
import inspect
import json
from pathlib import Path
import re
import numpy as np
from gae import build_profile_scorer, ProfileScorer


def verify_file(path, manifest):
    name = path.name
    if hashlib.sha256(path.read_bytes()).hexdigest() != manifest[name]:
        raise ValueError(f"Source mismatch for {name}. Check the round-two manifest.")


# The same six prespecified text features as exp_rgi_round2_v1.py.
def extracted(text: str) -> np.ndarray:
    """Prespecified encounter-text rules; no action, difficulty or latent factors as input."""
    bp = re.search(r"BP (\d+)/", text)
    onset = re.search(r"began ([\d.]+) (minutes|hours)", text)
    hours = float(onset[1]) / (60 if onset[2] == "minutes" else 1) if onset else None
    lab = (
        0.9
        if "critically abnormal" in text
        else 0.5
        if "borderline" in text
        else 0.1
        if "within reference" in text
        else 0.5
    )
    chronic = sum(
        k in text
        for k in ("hypertension", "diabetes", "kidney disease", "coronary disease")
    )
    response = (
        0.8 if "partial relief" in text else 0.3 if "little change" in text else 0.5
    )
    concern = 0.9 if "high concern" in text else 0.1 if "low concern" in text else 0.5
    return np.clip(
        [
            (int(bp[1]) - 70) / 65 if bp else 0.5,
            lab,
            chronic / 4,
            response,
            hours / (hours + 12) if hours is not None else 0.5,
            concern,
        ],
        0,
        1,
    )


def features(row, view):
    if view == "native":
        return np.asarray(row["gt_factors"], dtype=float)
    x = extracted(row["text"])
    rng = np.random.default_rng(int.from_bytes(
        hashlib.sha256(row["id"].encode()).digest()[:8], "big"))
    if view == "noisy":
        return np.clip(x + rng.normal(0, 0.15, len(x)), 0, 1)
    if view == "missing":
        x[rng.random(len(x)) < 0.30] = 0.5
    return x


def make_scorer(categories, actions, labeled):
    # Empty cells start at the runner's neutral default. The first observation
    # replaces that default. Store only counts and a mean per category/action.
    centers = np.full((len(categories), len(actions), 6), 0.5)
    counts = np.zeros(centers.shape[:2], dtype=int)
    for c, x, label in labeled:
        counts[c, label] += 1
        centers[c, label] += (x - centers[c, label]) / counts[c, label]
    prior = {key: {a: centers[c, j].tolist() for j, a in enumerate(actions)}
             for c, key in enumerate(categories)}
    return build_profile_scorer(categories, actions, prior, n_factors=6)


def update(model, rows, verdict_only=False):
    # Score every case in a block before revealing its labels.
    for pos in range(0, len(rows), 20):
        batch = rows[pos:pos+20]
        scored = [model.score(x, category_index=c) for c, x, _ in batch]
        for (c, x, y), p in zip(batch, scored):
            correct = p.action_index == y
            model.update(x, c, p.action_index, correct,
                         gt_action_index=None if correct or verdict_only else y,
                         confidence=float(p.confidence))
    return model


def evaluate(report, rows, view, history_size):
    acts = report["actions"]["synthetic"]
    cats = sorted({r["category"] for r in rows})
    keys = [str(i) for i in range(len(cats))]
    data = {r["id"]: (cats.index(r["category"]), features(r, view),
                      acts.index(r["physician_action"])) for r in rows}
    runs = report["exp1"]["synthetic"][view]["sizes"][str(history_size)]["runs"]
    matrices = {}
    for r in runs:
        ids = r["history"] + r["stream"] + r["panel"]
        if len(ids) != len(set(ids)) or len(r["history"]) != history_size:
            raise ValueError("Duplicate case or history mismatch")
        h, s, panel = [[data[i] for i in r[k]] for k in ("history", "stream", "panel")]
        y = [label for _, _, label in panel]
        if y != r["labels"]:
            raise ValueError("Panel labels differ from the archived run")
        base = update(make_scorer(keys, acts, []), h)
        seeded = make_scorer(keys, acts, h)
        models = {
            "frozen": base,
            "explicit": update(deepcopy(base), s),
            "mean_frozen": seeded,
            "mean_verdict": update(deepcopy(seeded), s, True),
            "mean_explicit": update(deepcopy(seeded), s),
            "running_mean": make_scorer(keys, acts, h + s),
        }
        for tag, model in models.items():
            pred = [model.score(x, category_index=c).action_index for c, x, _ in panel]
            if tag in ("frozen", "explicit") and pred != r["arms"][tag]["predictions"]:
                raise ValueError(f"Prediction mismatch in {view} seed {r['seed']} arm {tag}")
            cm = matrices.setdefault(tag, np.zeros((len(acts), len(acts)), dtype=int))
            np.add.at(cm, (y, pred), 1)
    print(f"\n{view}, history {history_size}, {len(runs)} repeated splits")
    print("arm             macro   accuracy    " + "   ".join(acts))
    for tag, cm in matrices.items():
        recalls = cm.diagonal() / cm.sum(axis=1)
        accuracy = cm.trace()/cm.sum()
        print(f"{tag:15s} {100*recalls.mean():5.2f}   {100*accuracy:6.2f}     "
              + "  ".join(f"{100*v:8.2f}" for v in recalls))


def main():
    parser = argparse.ArgumentParser(description="Reproduce synthetic initialization checks")
    parser.add_argument("--root", default=Path.cwd(), type=Path)
    root = parser.parse_args().root
    report = json.loads((root / "exp_rgi_round2_results.json").read_text(encoding="utf-8"))
    raw = root / "synthetic_clinical_200.json"
    verify_file(raw, report["hashes"])
    verify_file(Path(inspect.getfile(ProfileScorer)), report["hashes"])
    rows = json.loads(raw.read_text(encoding="utf-8"))
    for view in ("extracted", "native", "noisy", "missing"):
        for size in (50, 100):
            evaluate(report, rows, view, size)
    print("\nAll saved frozen and explicit predictions reproduced.")
    print("Means initialize fresh scorer state. Running mean uses verified labels throughout.")
    print("Exploratory synthetic comparison. Percentages pool repeated test appearances.")


if __name__ == "__main__":
    main()
