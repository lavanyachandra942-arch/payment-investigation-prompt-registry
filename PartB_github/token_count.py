"""Proves the registry holds >= 4,000 tokens and no prompt is below 500.
Counts the template plus the output JSON schema it embeds (both are real prompt content),
using the tokenizer of a target model (default: Qwen/Qwen3-32B from Hugging Face).

  python token_count.py [--tokenizer Qwen/Qwen3-32B]
"""
import argparse
import json

from transformers import AutoTokenizer

from registry.registry import Registry

ap = argparse.ArgumentParser()
ap.add_argument("--tokenizer", default="Qwen/Qwen3-32B")
a = ap.parse_args()
tok = AutoTokenizer.from_pretrained(a.tokenizer)
reg = Registry()
latest = {}
print(f"tokenizer: {a.tokenizer}\n")
print(f"{'prompt':<20}{'version':<10}{'template':>10}{'schema':>9}{'total':>8}")
for pid, ver in reg.list():
    e = reg.get(pid, ver)
    t = len(tok.encode(e.template, add_special_tokens=False))
    s = len(tok.encode(json.dumps(e.OutputModel.model_json_schema(), separators=(",", ":")),
                       add_special_tokens=False))
    print(f"{pid:<20}{ver:<10}{t:>10}{s:>9}{t + s:>8}")
    latest[pid] = (ver, t + s)
total = sum(v for _, v in latest.values())
print(f"\nlatest versions total: {total} tokens  (minimum per prompt: {min(v for _, v in latest.values())})")
assert total >= 4000, "registry is below 4,000 tokens"
assert all(v >= 500 for _, v in latest.values()), "a prompt is below 500 tokens"
print("OK: >= 4,000 tokens in total and every prompt >= 500 tokens")
