"""Task metrics per prompt type."""
from __future__ import annotations

from collections import defaultdict

EXTRACT_FIELDS = ["channel", "reference", "original_reference", "amount", "currency", "value_date",
                  "beneficiary.bic", "beneficiary.account_masked", "missing_fields"]


def _get(d, path):
    for p in path.split("."):
        d = (d or {}).get(p) if isinstance(d, dict) else None
    return d


def _eq(a, b, field):
    if field == "amount":
        return (a is None and b is None) or (a is not None and b is not None and abs(float(a) - float(b)) < 0.01)
    if field == "missing_fields":
        return set(a or []) == set(b or [])
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().lower() == b.strip().lower()
    return str(a) == str(b) if a is not None and b is not None else a == b


def extraction_scores(pred: dict, gold: dict) -> dict:
    return {f: int(_eq(_get(pred, f), _get(gold, f), f)) for f in EXTRACT_FIELDS}


def macro_f1(pairs):
    """pairs: list of (gold, pred) labels."""
    labels = sorted({g for g, _ in pairs} | {p for _, p in pairs if p is not None})
    f1s = []
    for lab in labels:
        tp = sum(1 for g, p in pairs if g == lab and p == lab)
        fp = sum(1 for g, p in pairs if g != lab and p == lab)
        fn = sum(1 for g, p in pairs if g == lab and p != lab)
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
    return sum(f1s) / len(f1s) if f1s else 0.0


def classification_scores(pred: dict, gold: dict) -> dict:
    return {k: int((pred or {}).get(k) == gold.get(k))
            for k in ("case_type", "priority", "routing_team", "escalation_team", "compliance_flag")}


def validator_scores(pred: dict, gold: dict) -> dict:
    pr = {v["rule_id"] for v in (pred or {}).get("violations", [])}
    gr = {v["rule_id"] for v in gold.get("violations", [])}
    return {"decision": int((pred or {}).get("decision") == gold["decision"]),
            "sla_hours": int((pred or {}).get("sla_hours") == gold["sla_hours"]),
            "rules_exact": int(pr == gr),
            "missed_violations": len(gr - pr), "false_violations": len(pr - gr)}


def drafter_scores(pred: dict, case: dict) -> dict:
    body = (pred or {}).get("body", "")
    ref = case.get("reference")
    return {"quotes_reference": int(bool(ref) and ref.lower() in body.lower()) if ref else 1,
            "reference_flag_correct": int((pred or {}).get("mentions_reference") == (bool(ref) and ref.lower() in body.lower())),
            "has_signoff": int("payment investigations" in body.lower())}


def percentile(xs, q):
    xs = sorted(xs)
    if not xs:
        return 0.0
    k = (len(xs) - 1) * q
    f, c = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def aggregate(rows):
    agg = defaultdict(list)
    for r in rows:
        for k, v in r["scores"].items():
            agg[k].append(v)
    return {k: sum(v) / len(v) for k, v in agg.items()}
