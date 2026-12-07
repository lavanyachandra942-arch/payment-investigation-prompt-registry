"""Minimal client for open-weight models (OpenAI-compatible hosts and Ollama), with
per-model variant handling: reasoning_effort, enable_thinking, think-tag stripping, JSON mode."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / "models" / "config.yaml").read_text())
THINK = re.compile(r"<think>.*?</think>", re.S)


class LLM:
    def __init__(self, model_key: str):
        self.key = model_key
        self.m = CFG["models"][model_key]

    def chat(self, prompt: str, params: dict) -> tuple[str, int, int, float]:
        """Returns (text, input_tokens, output_tokens, latency_s)."""
        msgs = [{"role": "user", "content": prompt}]
        t0 = time.time()
        if self.m["api"] == "ollama":
            body = {"model": self.m["model_name"], "messages": msgs, "stream": False,
                    "options": {"temperature": params.get("temperature", 0), "top_p": params.get("top_p", 1),
                                "num_predict": params.get("max_tokens", 800), "seed": CFG["seed"],
                                "num_ctx": 8192}}
            if params.get("response_format") == "json_object":
                body["format"] = "json"
            if params.get("reasoning_effort"):            # gpt-oss: think levels low/medium/high
                body["think"] = params["reasoning_effort"]
            elif params.get("enable_thinking") is False:   # qwen3: thinking off
                body["think"] = False
            if "think" in self.m:                           # model-level override (deepseek-r1 on CPU)
                body["think"] = self.m["think"]
            if self.m.get("max_tokens_cap"):
                body["options"]["num_predict"] = min(body["options"]["num_predict"], self.m["max_tokens_cap"])
            for attempt in range(5):
                try:
                    r = requests.post(f"{self.m['base_url']}/api/chat", json=body, timeout=CFG["timeout_s"])
                except requests.exceptions.RequestException:
                    time.sleep(30); continue
                if r.status_code == 400 and "think" in r.text and "think" in body:
                    body.pop("think"); continue
                if r.status_code >= 500:                    # model reload / memory pressure: wait and retry
                    print(f"    ollama {r.status_code}, retrying", flush=True)
                    time.sleep(30); continue
                break
            r.raise_for_status()
            d = r.json()
            text = d["message"]["content"]
            inp, out = d.get("prompt_eval_count", 0), d.get("eval_count", 0)
        else:
            body = {"model": self.m["model_name"], "messages": msgs,
                    "temperature": params.get("temperature", 0), "top_p": params.get("top_p", 1),
                    "max_tokens": params.get("max_tokens", 800), "seed": CFG["seed"]}
            if params.get("reasoning_effort"):
                body["reasoning_effort"] = params["reasoning_effort"]
            if params.get("response_format") == "json_object":
                body["response_format"] = {"type": "json_object"}
            if params.get("enable_thinking") is False and "qwen" in self.m["model_name"]:
                body["reasoning_effort"] = "none"
            headers = {"Authorization": f"Bearer {os.environ.get(self.m['api_key_env'], '')}"}
            for attempt in range(30):
                try:
                    r = requests.post(f"{self.m['base_url']}/chat/completions", json=body,
                                      headers=headers, timeout=CFG["timeout_s"])
                except requests.exceptions.RequestException:
                    time.sleep(60); continue
                if r.status_code == 429:
                    wait = float(r.headers.get("retry-after") or 20)
                    print(f"    rate limited, waiting {wait:.0f}s", flush=True)
                    time.sleep(min(wait, 300)); continue
                if r.status_code == 400 and "reasoning_effort" in r.text and "reasoning_effort" in body:
                    body.pop("reasoning_effort"); continue
                if r.status_code == 400 and "response_format" in body and "json" in r.text.lower():
                    body.pop("response_format"); continue
                r.raise_for_status()
                break
            d = r.json()
            text = d["choices"][0]["message"].get("content") or ""
            u = d.get("usage") or {}
            inp, out = u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
        latency = time.time() - t0
        if params.get("strip_think_tags", True):
            text = THINK.sub("", text).strip()
        return text, inp, out, latency


def extract_json(text: str):
    """First-pass parse: the whole reply, or the first {...} block (markdown fences allowed)."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except Exception:
        m = re.search(r"\{.*\}", t, re.S)
        if m:
            return json.loads(m.group(0))
        raise
