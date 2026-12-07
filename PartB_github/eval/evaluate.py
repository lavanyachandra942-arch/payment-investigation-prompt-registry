"""One-command, reproducible evaluation of the prompt registry on the golden set.

  python eval/evaluate.py --model qwen3-32b
  python eval/evaluate.py --model gpt-oss-20b --prompt-version case_classifier=1.0.0
  python eval/evaluate.py --model deepseek-r1-7b --prompts case_classifier,rule_validator

Each prompt is evaluated in isolation: its upstream inputs are the golden outputs of the
previous prompts, so an extractor error does not hide a classifier result.
First-pass schema validity and validity after one repair attempt are reported separately.
Per-case logs: eval/results/<model>/<prompt>@<version>.jsonl; summary: eval/results/summary.csv
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pydantic import ValidationError  # noqa: E402

from eval import metrics as M  # noqa: E402
from eval.llm_client import CFG, LLM, extract_json  # noqa: E402
from registry.registry import Registry  # noqa: E402

TODAY = "2026-11-29"
PROMPTS = ["case_extractor", "case_classifier", "rule_validator", "response_drafter"]


def variables(pid, case):
    exp, inp = case["expected"], case["input"]
    j = lambda x: json.dumps(x, ensure_ascii=False)
    if pid == "case_extractor":
        return dict(request_text=inp["request_text"], received_channel=inp["received_channel"])
    if pid == "case_classifier":
        return dict(case_json=j(exp["case_extractor"]), request_text=inp["request_text"])
    if pid == "rule_validator":
        return dict(case_json=j(exp["case_extractor"]), classification_json=j(exp["case_classifier"]),
                    today=TODAY)
    return dict(case_json=j(exp["case_extractor"]), classification_json=j(exp["case_classifier"]),
                validation_json=j(exp["rule_validator"]), client_name="Valued Client")


def score(pid, pred, case):
    exp = case["expected"]
    if pid == "case_extractor":
        return M.extraction_scores(pred, exp["case_extractor"])
    if pid == "case_classifier":
        return M.classification_scores(pred, exp["case_classifier"])
    if pid == "rule_validator":
        return M.validator_scores(pred, exp["rule_validator"])
    return M.drafter_scores(pred, exp["case_extractor"])


def run_one(llm, entry, case):
    prompt = entry.render(**variables(entry.id, case))
    try:
        text, tin, tout, lat = llm.chat(prompt, entry.params)
    except Exception as e:                       # host error: record as a failed case, keep going
        return {"case_id": case["id"], "category": case["category"], "difficulty": case["difficulty"],
                "tokens_in": 0, "tokens_out": 0, "latency_s": 0.0, "repair_used": False,
                "valid_first_pass": False, "valid_after_repair": False, "error": f"host error: {e}"[:600],
                "raw_output": "", "prediction": None, "scores": score(entry.id, {}, case)}
    rec = {"case_id": case["id"], "category": case["category"], "difficulty": case["difficulty"],
           "tokens_in": tin, "tokens_out": tout, "latency_s": round(lat, 3), "repair_used": False}
    pred, err = None, None
    try:
        pred = entry.OutputModel.model_validate(extract_json(text)).model_dump(mode="json")
        rec["valid_first_pass"] = True
    except (ValidationError, ValueError, json.JSONDecodeError) as e:
        rec["valid_first_pass"] = False
        err = str(e)[:600]
        # one repair attempt: send the error back and ask for corrected JSON
        repair = (prompt + f"\n\nYour previous answer was:\n{text[:3000]}\n\nIt failed validation with:\n{err}\n"
                  "Return ONLY the corrected JSON object.")
        try:
            text2, tin2, tout2, lat2 = llm.chat(repair, entry.params)
        except Exception as e:
            text2, tin2, tout2, lat2 = "", 0, 0, 0.0
        rec.update(repair_used=True, tokens_in=tin + tin2, tokens_out=tout + tout2,
                   latency_s=round(lat + lat2, 3))
        try:
            pred = entry.OutputModel.model_validate(extract_json(text2)).model_dump(mode="json")
        except (ValidationError, ValueError, json.JSONDecodeError) as e2:
            err = str(e2)[:600]
    rec["valid_after_repair"] = pred is not None
    rec["error"] = err if pred is None or not rec["valid_first_pass"] else None
    rec["raw_output"] = text[:3000]
    rec["prediction"] = pred
    rec["scores"] = score(entry.id, pred, case) if pred else score(entry.id, {}, case)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, choices=list(CFG["models"]))
    ap.add_argument("--prompts", default=",".join(PROMPTS))
    ap.add_argument("--prompt-version", action="append", default=[],
                    help="pin a version, e.g. case_classifier=1.0.0 (default: latest)")
    ap.add_argument("--out-suffix", default="", help="write <prompt>@<ver>.<suffix>.jsonl (keeps earlier logs)")
    ap.add_argument("--cases", default="", help="comma-separated case ids (stratified subset)")
    ap.add_argument("--limit", type=int, default=0, help="first N cases only (smoke test)")
    a = ap.parse_args()
    pins = dict(p.split("=") for p in a.prompt_version)
    reg = Registry()
    cases = [json.loads(l) for l in open(ROOT / "data" / "golden_set.jsonl", encoding="utf-8")]
    if a.cases:
        keep = set(a.cases.split(","))
        cases = [c for c in cases if c["id"] in keep]
    if a.limit:
        cases = cases[:a.limit]
    llm = LLM(a.model)
    out_dir = ROOT / "eval" / "results" / a.model
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_rows = []
    for pid in a.prompts.split(","):
        entry = reg.get(pid, pins.get(pid), model=a.model)
        rows = []
        print(f"== {a.model} {pid}@{entry.version} on {len(cases)} cases", flush=True)
        for c in cases:
            r = run_one(llm, entry, c)
            rows.append(r)
            print(f"  {c['id']} valid1={r['valid_first_pass']} valid={r['valid_after_repair']} "
                  f"{r['latency_s']}s", flush=True)
        with open(out_dir / f"{pid}@{entry.version}{'.' + a.out_suffix if a.out_suffix else ''}.jsonl", "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        lat = [r["latency_s"] for r in rows]
        m = CFG["models"][a.model]
        tin = sum(r["tokens_in"] for r in rows) / len(rows)
        tout = sum(r["tokens_out"] for r in rows) / len(rows)
        agg = M.aggregate(rows)
        extra = {}
        if pid == "case_classifier":
            extra["case_type_macro_f1"] = M.macro_f1([(c["expected"]["case_classifier"]["case_type"],
                                                        (r["prediction"] or {}).get("case_type"))
                                                       for c, r in zip(cases, rows)])
        if pid == "case_extractor":
            extra["field_accuracy_mean"] = sum(agg[f] for f in M.EXTRACT_FIELDS) / len(M.EXTRACT_FIELDS)
        summary_rows.append({
            "run_at": dt.datetime.now().isoformat(timespec="seconds"), "model": a.model,
            "provider": m["provider"], "quantisation": m["quantisation"], "prompt": pid,
            "version": entry.version, "n": len(rows),
            "valid_first_pass": round(sum(r["valid_first_pass"] for r in rows) / len(rows), 3),
            "valid_after_repair": round(sum(r["valid_after_repair"] for r in rows) / len(rows), 3),
            "p50_latency_s": round(M.percentile(lat, .5), 2), "p95_latency_s": round(M.percentile(lat, .95), 2),
            "avg_tokens_in": round(tin), "avg_tokens_out": round(tout),
            "est_cost_usd_per_case": round((tin * m["price_in"] + tout * m["price_out"]) / 1e6, 6),
            "metrics": json.dumps({k: round(v, 3) for k, v in {**agg, **extra}.items()})})
        print("  ->", summary_rows[-1]["metrics"], flush=True)
        path = ROOT / "eval" / "results" / "summary.csv"
        new = not path.exists()
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, list(summary_rows[-1]))
            if new:
                w.writeheader()
            w.writerow(summary_rows[-1])
        print(f"summary appended to {path}", flush=True)


if __name__ == "__main__":
    main()
