"""Rebuild every number quoted in the report from eval/results/*.jsonl (no model calls).

Usage:  python tools/report_tables.py      -> writes eval/results/report_tables.json and prints tables
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval import metrics as M  # noqa: E402

RES = ROOT / "eval" / "results"
GOLD = {json.loads(l)["id"]: json.loads(l) for l in open(ROOT / "data" / "golden_set.jsonl", encoding="utf-8")}
SUBSET = "PI-001,PI-003,PI-005,PI-007,PI-009,PI-011,PI-013,PI-015,PI-018,PI-019,PI-020,PI-022".split(",")
MODELS = ["gpt-oss-20b", "qwen3-4b", "deepseek-r1-7b"]
PROMPTS = [("case_extractor", "1.0.0"), ("case_classifier", "1.1.0"), ("rule_validator", "1.0.0"),
           ("response_drafter", "1.0.0")]
HEAD = {"case_extractor": "field_accuracy_mean", "case_classifier": "case_type_macro_f1",
        "rule_validator": "decision", "response_drafter": "quotes_reference"}


def load(model, pid, ver):
    """All logs for one prompt version (base file + any --out-suffix parts), later runs win per case."""
    rows = {}
    for p in sorted((RES / model).glob(f"{pid}@{ver}*.jsonl")):
        for l in open(p, encoding="utf-8"):
            r = json.loads(l)
            rows[r["case_id"]] = r
    return [rows[k] for k in sorted(rows)]


def summarise(rows, pid):
    if not rows:
        return None
    m = M.aggregate(rows)
    if pid == "case_extractor":
        m["field_accuracy_mean"] = sum(m[f] for f in M.EXTRACT_FIELDS) / len(M.EXTRACT_FIELDS)
    if pid == "case_classifier":
        m["case_type_macro_f1"] = M.macro_f1([(GOLD[r["case_id"]]["expected"]["case_classifier"]["case_type"],
                                               (r["prediction"] or {}).get("case_type")) for r in rows])
    lat = [r["latency_s"] for r in rows if r["latency_s"]]
    return {"n": len(rows),
            "valid_first_pass": sum(r["valid_first_pass"] for r in rows) / len(rows),
            "valid_after_repair": sum(r["valid_after_repair"] for r in rows) / len(rows),
            "p50_latency_s": round(M.percentile(lat, 0.5), 1) if lat else None, "p95_latency_s": round(M.percentile(lat, 0.95), 1) if lat else None,
            "avg_tokens_in": round(sum(r["tokens_in"] for r in rows) / len(rows)),
            "avg_tokens_out": round(sum(r["tokens_out"] for r in rows) / len(rows)),
            "metrics": {k: round(v, 3) for k, v in m.items()}}


out = {"full": {}, "subset": {}, "full_qwen": {}, "versions": {}, "per_case": {}}
for model in MODELS:
    for pid, ver in PROMPTS:
        rows = load(model, pid, ver)
        out["full"][f"{model}|{pid}"] = summarise(rows, pid)
        out["subset"][f"{model}|{pid}"] = summarise([r for r in rows if r["case_id"] in SUBSET], pid)
        if model == "qwen3-4b":
            out["full_qwen"][pid] = summarise(rows, pid)
        for r in rows:
            if True:
                out["per_case"].setdefault(r["case_id"], {})[f"{model}|{pid}"] = {
                    k: v for k, v in r["scores"].items()} | {"valid": r["valid_after_repair"]}
for ver in ("1.0.0", "1.1.0"):
    rows = load("qwen3-4b", "case_classifier", ver)
    out["versions"][ver] = {"full": summarise(rows, "case_classifier"),
                            "edge": summarise([r for r in rows if GOLD[r["case_id"]]["difficulty"] == "hard"
                                               or r["case_id"] >= "PI-018"], "case_classifier")}
(RES / "report_tables.json").write_text(json.dumps(out, indent=1))
for k, v in out["full"].items():
    if v:
        pid = k.split("|")[1]
        print(f"{k:38s} n={v['n']:2d} valid1={v['valid_first_pass']:.2f} validR={v['valid_after_repair']:.2f} "
              f"{HEAD[pid]}={v['metrics'][HEAD[pid]]:.3f} p50={v['p50_latency_s']} p95={v['p95_latency_s']}")
print("versions", json.dumps({k: {s: (x["metrics"] if x else None) for s, x in v.items()}
                              for k, v in out["versions"].items()}, indent=0))
print("full qwen", json.dumps({k: (v["metrics"], v["valid_first_pass"], v["valid_after_repair"]) for k, v in out["full_qwen"].items()}))
